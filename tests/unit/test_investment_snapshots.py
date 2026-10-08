"""Dated snapshots, profit since the beginning and checking <-> investment transfers (9.6)."""

import datetime as dt

import pytest

from fakes import FixedClock, MemoryUnitOfWork
from financas.application.queries.investments import (
    GetCapitalOverview,
    GetInvestmentProfit,
    ListHoldings,
)
from financas.application.use_cases.balances import RecordBalance, RecordBalanceCommand
from financas.application.use_cases.catalog import (
    CreateAccount,
    CreateAccountCommand,
    SetInvestmentSettings,
)
from financas.application.use_cases.holdings import (
    DeleteHoldingSnapshot,
    RecordHoldingSnapshot,
    RecordHoldingSnapshotCommand,
    RedeemHolding,
    RedeemHoldingCommand,
    RegisterHolding,
    RegisterHoldingCommand,
)
from financas.application.use_cases.transactions import RegisterTransfer, RegisterTransferCommand
from financas.domain.errors import DomainError
from financas.domain.models import (
    Account,
    AccountKind,
    AssetClass,
    Indexer,
    Institution,
    InstrumentType,
    InvestmentHolding,
    InvestmentTracking,
    Liquidity,
    RateMode,
    TransactionKind,
)
from financas.domain.services.balances import AnchorPoint
from financas.domain.services.investments import HoldingCapital, capital_position, profit_timeline

D = dt.date
TODAY = D(2026, 6, 30)


def points(*pairs: tuple[dt.date, int]) -> list[AnchorPoint]:
    return [AnchorPoint(d, c) for d, c in pairs]


# --- the pure math ---


def test_profit_is_the_balance_minus_what_was_contributed_up_to_the_day() -> None:
    flows = [(D(2026, 1, 10), 100_000)]
    (first, second) = profit_timeline(
        points((D(2026, 1, 31), 101_000), (D(2026, 2, 28), 102_500)), flows
    )
    assert (first.net_contributions_cents, first.profit_cents) == (100_000, 1_000)
    assert first.return_rate == pytest.approx(0.01)
    assert (second.profit_cents, second.return_rate) == (2_500, pytest.approx(0.025))
    assert first.period_profit_cents is None and first.change_rate is None


def test_the_period_profit_removes_the_contributions_of_the_period() -> None:
    flows = [(D(2026, 1, 10), 100_000), (D(2026, 2, 10), 50_000)]
    _, second = profit_timeline(points((D(2026, 1, 31), 101_000), (D(2026, 2, 28), 153_000)), flows)
    assert second.period_contributions_cents == 50_000
    assert second.balance_change_cents == 52_000
    assert second.period_profit_cents == 2_000  # 52_000 - 50_000
    assert second.change_rate == pytest.approx(52_000 / 101_000)


def test_a_withdrawal_lowers_the_cost_and_keeps_the_profit_consistent() -> None:
    flows = [(D(2026, 1, 10), 100_000), (D(2026, 2, 15), -40_000)]
    first, second = profit_timeline(
        points((D(2026, 1, 31), 105_000), (D(2026, 2, 28), 66_000)), flows
    )
    assert first.profit_cents == 5_000
    assert second.net_contributions_cents == 60_000
    assert second.profit_cents == 6_000  # 66_000 - 60_000
    assert second.period_profit_cents == 1_000  # (66_000 - 105_000) - (-40_000)
    assert second.return_rate == pytest.approx(0.1)


def test_no_yield_and_a_loss_are_plain_numbers() -> None:
    flows = [(D(2026, 1, 10), 100_000)]
    flat, loss = profit_timeline(points((D(2026, 1, 31), 100_000), (D(2026, 2, 28), 97_000)), flows)
    assert (flat.profit_cents, flat.return_rate, flat.period_profit_cents) == (0, 0.0, None)
    assert (loss.profit_cents, loss.period_profit_cents) == (-3_000, -3_000)
    assert loss.return_rate == pytest.approx(-0.03)


def test_nothing_invested_has_no_percentage() -> None:
    (only,) = profit_timeline(points((D(2026, 1, 31), 500)), [])
    assert only.profit_cents == 500 and only.return_rate is None


def test_a_holding_starts_from_its_cost_basis_and_ignores_flows_inside_it() -> None:
    flows = [(D(2026, 1, 1), 100_000), (D(2026, 2, 10), 20_000)]  # the first IS the principal
    first, second = profit_timeline(
        points((D(2026, 1, 31), 101_000), (D(2026, 2, 28), 122_000)),
        flows,
        base_cents=100_000,
        base_date=D(2026, 1, 1),
    )
    assert (first.net_contributions_cents, first.profit_cents) == (100_000, 1_000)
    assert (second.net_contributions_cents, second.profit_cents) == (120_000, 2_000)


# --- over the ledger ---


@pytest.fixture
def broker(uow: MemoryUnitOfWork, institution: Institution) -> Account:
    account = CreateAccount(uow).execute(
        CreateAccountCommand(AccountKind.INVESTMENT, institution.id, "Corretora")
    )
    return SetInvestmentSettings(uow).execute(
        account.id, AssetClass.FIXED_INCOME, False, tracking=InvestmentTracking.HOLDINGS
    )


@pytest.fixture
def cdb(uow: MemoryUnitOfWork, broker: Account, institution: Institution) -> InvestmentHolding:
    return RegisterHolding(uow).execute(
        RegisterHoldingCommand(
            account_id=broker.id,
            name="CDB Inter 100% CDI",
            instrument_type=InstrumentType.CDB,
            issuer_id=institution.id,
            applied_on=D(2026, 1, 15),
            principal_cents=100_000,
            liquidity=Liquidity.DAILY,
            indexer=Indexer.CDI,
            rate_mode=RateMode.PERCENT_OF_INDEX,
            rate_bps=10_000,
        )
    )


def snap(uow: MemoryUnitOfWork, holding: InvestmentHolding, day: dt.date, cents: int):
    return RecordHoldingSnapshot(uow).execute(RecordHoldingSnapshotCommand(holding.id, day, cents))


def series_of(uow: MemoryUnitOfWork, holding: InvestmentHolding):
    profit = GetInvestmentProfit(uow, FixedClock(TODAY)).execute()
    return next(s for s in profit.series if s.holding and s.holding.id == holding.id)


def test_snapshots_track_the_cumulative_profit_and_the_period_delta(
    uow: MemoryUnitOfWork, cdb: InvestmentHolding
) -> None:
    snap(uow, cdb, D(2026, 1, 15), 100_000)  # the cost basis
    snap(uow, cdb, D(2026, 2, 15), 101_050)
    snap(uow, cdb, D(2026, 3, 15), 102_200)
    series = series_of(uow, cdb)
    assert [r.point.profit_cents for r in series.rows] == [0, 1_050, 2_200]
    assert [r.point.period_profit_cents for r in series.rows] == [None, 1_050, 1_150]
    assert series.rows[-1].point.return_rate == pytest.approx(0.022)
    assert (series.current_value_cents, series.cost_cents, series.profit_cents) == (
        102_200, 100_000, 2_200
    )  # fmt: skip


def test_the_same_day_replaces_the_snapshot_in_place(
    uow: MemoryUnitOfWork, cdb: InvestmentHolding
) -> None:
    snap(uow, cdb, D(2026, 3, 15), 101_000)
    snap(uow, cdb, D(2026, 3, 15), 105_000)
    (row,) = series_of(uow, cdb).rows
    assert row.point.balance_cents == 105_000
    assert len(uow.anchors.list_for_holding(cdb.id)) == 1


def test_the_current_value_follows_the_latest_snapshot_even_when_one_is_added_in_the_past(
    uow: MemoryUnitOfWork, cdb: InvestmentHolding, broker: Account
) -> None:
    snap(uow, cdb, D(2026, 5, 31), 110_000)
    snap(uow, cdb, D(2026, 2, 28), 101_000)  # an older one filled in later
    (view,) = ListHoldings(uow, FixedClock(TODAY), 35).execute()
    assert view.current_value_cents == 110_000


def test_deleting_a_snapshot_removes_only_that_point(
    uow: MemoryUnitOfWork, cdb: InvestmentHolding
) -> None:
    snap(uow, cdb, D(2026, 2, 28), 101_000)
    snap(uow, cdb, D(2026, 3, 31), 102_000)
    wrong = series_of(uow, cdb).rows[0].anchor_id
    DeleteHoldingSnapshot(uow).execute(cdb.id, wrong)
    assert [r.point.on_date for r in series_of(uow, cdb).rows] == [D(2026, 3, 31)]
    with pytest.raises(DomainError) as exc:
        DeleteHoldingSnapshot(uow).execute(cdb.id, wrong)
    assert exc.value.code == "NOT_FOUND"


def test_a_negative_snapshot_is_refused(uow: MemoryUnitOfWork, cdb: InvestmentHolding) -> None:
    with pytest.raises(DomainError):
        snap(uow, cdb, D(2026, 3, 1), -1)


def test_an_account_tracked_as_a_whole_has_its_own_timeline_and_the_totals_add_up(
    uow: MemoryUnitOfWork, institution: Institution, checking: Account, savings: Account
) -> None:
    RegisterTransfer(uow).execute(
        RegisterTransferCommand(checking.id, savings.id, D(2026, 1, 10), 100_000)
    )
    RecordBalance(uow).execute(
        RecordBalanceCommand(savings.id, D(2026, 1, 31), 100_500, gross_balance_cents=101_000)
    )
    profit = GetInvestmentProfit(uow, FixedClock(TODAY)).execute()
    (series,) = profit.series
    assert series.rows[0].point.balance_cents == 101_000  # the gross position wins
    assert (profit.value_cents, profit.cost_cents, profit.profit_cents) == (101_000, 100_000, 1_000)
    assert profit.return_rate == pytest.approx(0.01) and profit.pending == 0


def test_an_account_without_a_snapshot_is_pending_and_out_of_the_totals(
    uow: MemoryUnitOfWork, savings: Account
) -> None:
    profit = GetInvestmentProfit(uow, FixedClock(TODAY)).execute()
    assert profit.pending == 1 and profit.value_cents == 0 and profit.return_rate is None


# --- checking <-> investment transfers ---


def test_a_contribution_by_transfer_is_capital_not_income_or_expense(
    uow: MemoryUnitOfWork, checking: Account, savings: Account
) -> None:
    out, inc = RegisterTransfer(uow).execute(
        RegisterTransferCommand(checking.id, savings.id, D(2026, 1, 10), 100_000)
    )
    assert out.kind is inc.kind is TransactionKind.TRANSFER  # never income or expense
    RecordBalance(uow).execute(RecordBalanceCommand(savings.id, D(2026, 1, 31), 101_000))
    (series,) = GetInvestmentProfit(uow, FixedClock(TODAY)).execute().series
    assert series.cost_cents == 100_000 and series.profit_cents == 1_000


def test_a_redemption_by_transfer_lowers_the_cost_without_breaking_the_yield(
    uow: MemoryUnitOfWork, checking: Account, savings: Account
) -> None:
    RegisterTransfer(uow).execute(
        RegisterTransferCommand(checking.id, savings.id, D(2026, 1, 10), 100_000)
    )
    RecordBalance(uow).execute(RecordBalanceCommand(savings.id, D(2026, 1, 31), 105_000))
    RegisterTransfer(uow).execute(
        RegisterTransferCommand(savings.id, checking.id, D(2026, 2, 10), 40_000)
    )
    RecordBalance(uow).execute(RecordBalanceCommand(savings.id, D(2026, 2, 28), 66_000))
    (series,) = GetInvestmentProfit(uow, FixedClock(TODAY)).execute().series
    assert series.cost_cents == 60_000 and series.profit_cents == 6_000
    assert series.return_rate == pytest.approx(0.1)


def test_a_transfer_into_a_note_links_the_leg_and_raises_its_cost_basis(
    uow: MemoryUnitOfWork, checking: Account, broker: Account, cdb: InvestmentHolding
) -> None:
    out, inc = RegisterTransfer(uow).execute(
        RegisterTransferCommand(checking.id, broker.id, D(2026, 3, 1), 50_000, holding_id=cdb.id)
    )
    assert inc.holding_id == cdb.id and out.holding_id is None  # the investment leg carries it
    assert out.kind is TransactionKind.TRANSFER
    snap(uow, cdb, D(2026, 3, 31), 152_000)
    series = series_of(uow, cdb)
    assert series.cost_cents == 150_000  # principal + the top-up
    assert series.profit_cents == 2_000


def test_a_note_must_sit_on_one_side_of_the_transfer(
    uow: MemoryUnitOfWork, checking: Account, savings: Account, cdb: InvestmentHolding
) -> None:
    with pytest.raises(DomainError) as exc:
        RegisterTransfer(uow).execute(
            RegisterTransferCommand(
                checking.id, savings.id, D(2026, 3, 1), 50_000, holding_id=cdb.id
            )
        )
    assert exc.value.code == "HOLDING_NOT_IN_ACCOUNT"
    assert not uow.transactions.list_by_account(checking.id)  # nothing was written


# --- capital: free cash, applied value and the control-level switch ---


def test_capital_position_splits_free_cash_from_applied_value() -> None:
    position = capital_position(
        [200_000, -50_000],  # a contribution and a redemption
        [HoldingCapital(100_000, 104_000, True)],
    )
    assert (position.inflows_cents, position.outflows_cents) == (200_000, 50_000)
    assert position.net_inflow_cents == 150_000
    assert position.free_cash_cents == 50_000  # 150_000 - 100_000 applied
    assert position.applied_value_cents == 104_000
    assert position.total_cents == 154_000 and position.profit_cents == 4_000
    assert position.return_rate == pytest.approx(4_000 / 150_000)
    assert not position.partial and position.unfunded_cents == 0


def test_a_redeemed_note_keeps_its_realized_gain_and_never_moves_the_free_cash() -> None:
    # 1_000 in, 1_050 out: the withdrawal is the negative cost of the note, the gain is the profit
    position = capital_position([100_000, -105_000], [HoldingCapital(-5_000, None, False)])
    assert position.free_cash_cents == 0 and position.applied_value_cents == 0
    assert position.net_inflow_cents == -5_000 and position.profit_cents == 5_000


def test_a_note_without_a_valuation_makes_the_position_partial() -> None:
    position = capital_position([100_000], [HoldingCapital(100_000, None, True)])
    assert position.partial and position.applied_value_cents == 0


def test_an_allocation_without_a_recorded_transfer_is_reported_as_unfunded() -> None:
    position = capital_position([], [HoldingCapital(100_000, 100_000, True)])
    assert position.free_cash_cents == -100_000 and position.unfunded_cents == 100_000


def capital_of(uow: MemoryUnitOfWork, account: Account):
    rows = GetCapitalOverview(uow, FixedClock(TODAY), 35).execute()
    return next(r for r in rows if r.account.id == account.id)


def test_an_incoming_transfer_is_free_cash_until_it_is_allocated(
    uow: MemoryUnitOfWork, checking: Account, broker: Account, cdb: InvestmentHolding
) -> None:
    # the fixture note was registered without a contribution: its cost is not funded yet
    assert capital_of(uow, broker).position.unfunded_cents == 100_000  # type: ignore[union-attr]
    RegisterTransfer(uow).execute(
        RegisterTransferCommand(checking.id, broker.id, D(2026, 2, 1), 300_000)
    )
    snap(uow, cdb, D(2026, 2, 28), 102_000)
    cap = capital_of(uow, broker)
    position = cap.position
    assert position is not None
    assert (position.net_inflow_cents, cap.net_inflow_cents) == (300_000, 300_000)
    assert position.free_cash_cents == 200_000  # 300_000 - the 100_000 note
    assert position.allocated_cost_cents == 100_000
    assert position.total_cents == 302_000 and position.profit_cents == 2_000
    assert [m.amount_cents for m in cap.movements] == [300_000]


def test_allocating_a_transfer_to_a_note_keeps_the_total_and_lowers_the_free_cash(
    uow: MemoryUnitOfWork, checking: Account, broker: Account, cdb: InvestmentHolding
) -> None:
    RegisterTransfer(uow).execute(
        RegisterTransferCommand(checking.id, broker.id, D(2026, 2, 1), 300_000)
    )
    snap(uow, cdb, D(2026, 2, 28), 100_000)
    before = capital_of(uow, broker).position
    assert before is not None
    # 150_000 more goes straight into the note (a tagged transfer): cost and net inflow both rise
    RegisterTransfer(uow).execute(
        RegisterTransferCommand(checking.id, broker.id, D(2026, 3, 1), 150_000, holding_id=cdb.id)
    )
    snap(uow, cdb, D(2026, 3, 31), 250_000)
    after = capital_of(uow, broker).position
    assert after is not None
    assert after.allocated_cost_cents == 250_000 and after.applied_value_cents == 250_000
    assert after.free_cash_cents == before.free_cash_cents  # new money went straight to the note
    assert after.profit_cents == before.profit_cents == 0


def test_redeeming_a_note_leaves_the_free_cash_alone_and_books_the_gain(
    uow: MemoryUnitOfWork, checking: Account, broker: Account, cdb: InvestmentHolding
) -> None:
    RegisterTransfer(uow).execute(
        RegisterTransferCommand(checking.id, broker.id, D(2026, 1, 15), 100_000, holding_id=cdb.id)
    )  # funds the note's principal (dated on the day it was applied)
    snap(uow, cdb, D(2026, 2, 28), 105_000)
    free_before = capital_of(uow, broker).position.free_cash_cents  # type: ignore[union-attr]
    RedeemHolding(uow).execute(RedeemHoldingCommand(cdb.id, D(2026, 3, 1), 105_000, checking.id))
    position = capital_of(uow, broker).position
    assert position is not None
    assert position.free_cash_cents == free_before == 0
    assert position.applied_value_cents == 0
    assert position.profit_cents == 5_000  # the realized gain stays in the result


def test_forcing_the_switch_to_global_archives_the_notes_without_deleting_them(
    uow: MemoryUnitOfWork, broker: Account, cdb: InvestmentHolding
) -> None:
    from financas.domain.models import HoldingStatus

    with pytest.raises(DomainError) as exc:
        SetInvestmentSettings(uow).execute(
            broker.id, AssetClass.FIXED_INCOME, False, tracking=InvestmentTracking.ACCOUNT
        )
    assert exc.value.code == "TRACKING_HAS_HOLDINGS"
    switched = SetInvestmentSettings(uow).execute(
        broker.id,
        AssetClass.FIXED_INCOME,
        False,
        tracking=InvestmentTracking.ACCOUNT,
        force_cleanup=True,
    )
    assert switched.tracking is InvestmentTracking.ACCOUNT
    kept = uow.holdings.get(cdb.id)
    assert kept and kept.status is HoldingStatus.REDEEMED  # archived, still there


def test_forcing_the_switch_to_notes_keeps_the_account_valuations_as_history(
    uow: MemoryUnitOfWork, savings: Account
) -> None:
    RecordBalance(uow).execute(RecordBalanceCommand(savings.id, D(2026, 1, 31), 100_000))
    with pytest.raises(DomainError) as exc:
        SetInvestmentSettings(uow).execute(
            savings.id, AssetClass.OTHER, False, tracking=InvestmentTracking.HOLDINGS
        )
    assert exc.value.code == "TRACKING_HAS_VALUATIONS"
    SetInvestmentSettings(uow).execute(
        savings.id,
        AssetClass.OTHER,
        False,
        tracking=InvestmentTracking.HOLDINGS,
        force_cleanup=True,
    )
    assert len(uow.anchors.list_for_account(savings.id)) == 1  # nothing was deleted


# --- a redemption whose cash is smaller than what left the note (tax, fees) ---


def test_split_redemption_derives_the_difference() -> None:
    from financas.domain.services.investments import split_redemption

    split = split_redemption(10_500, 10_000)
    assert (split.gross_cents, split.net_cents, split.tax_cents) == (10_500, 10_000, 500)
    assert split_redemption(10_000, 10_000).tax_cents == 0
    for gross, net, code in ((10_000, 10_001, "NET_ABOVE_GROSS"), (0, 0, "AMOUNT_NOT_POSITIVE")):
        with pytest.raises(DomainError) as exc:
            split_redemption(gross, net)
        assert exc.value.code == code


def redeem_with_tax(uow, broker, checking, cdb, gross, net, **kw):
    from financas.application.use_cases.investments import (
        FlowDirection,
        RegisterInvestmentFlow,
        RegisterInvestmentFlowCommand,
    )

    return RegisterInvestmentFlow(uow).execute(
        RegisterInvestmentFlowCommand(
            broker.id,
            FlowDirection.WITHDRAWAL,
            D(2026, 4, 1),
            gross,
            checking.id,
            holding_id=cdb.id,
            net_amount_cents=net,
            tax_description="Imposto",
            **kw,
        )
    )


def test_a_taxed_redemption_credits_the_net_and_takes_the_gross_out_of_the_note(
    uow: MemoryUnitOfWork, checking: Account, broker: Account, cdb: InvestmentHolding
) -> None:
    legs = redeem_with_tax(uow, broker, checking, cdb, 10_500, 10_000)
    assert sorted(leg.amount_cents for leg in legs) == [-10_500 + 500, -500, 10_000]
    cash = next(leg for leg in legs if leg.account_id == checking.id)
    assert cash.amount_cents == 10_000  # the checking account gets the net, nothing else
    left_the_note = sum(leg.amount_cents for leg in legs if leg.account_id == broker.id)
    assert left_the_note == -10_500  # the whole gross left it
    tax = next(leg for leg in legs if leg.transfer_id != cash.transfer_id)
    assert tax.amount_cents == -500 and tax.holding_id == cdb.id and tax.description == "Imposto"
    assert all(leg.kind is TransactionKind.TRANSFER for leg in legs)  # never income or expense
    assert (
        sum(leg.amount_cents for leg in legs if leg.account_id in (broker.id, checking.id))
        == -500  # the only cents that left the tracked accounts are the tax
    )


def test_a_taxed_redemption_lowers_the_cost_of_the_note_by_the_gross(
    uow: MemoryUnitOfWork, checking: Account, broker: Account, cdb: InvestmentHolding
) -> None:
    RegisterTransfer(uow).execute(
        RegisterTransferCommand(checking.id, broker.id, D(2026, 3, 1), 50_000, holding_id=cdb.id)
    )
    before = series_of(uow, cdb)
    snap(uow, cdb, D(2026, 3, 31), 160_000)
    redeem_with_tax(uow, broker, checking, cdb, 10_500, 10_000)
    snap(uow, cdb, D(2026, 4, 2), 149_500)
    after = series_of(uow, cdb)
    assert before.cost_cents is None or after.cost_cents == 150_000 - 10_500
    assert after.profit_cents == 149_500 - (150_000 - 10_500)


def test_the_net_cannot_exceed_the_gross_nor_apply_to_a_contribution(
    uow: MemoryUnitOfWork, checking: Account, broker: Account, cdb: InvestmentHolding
) -> None:
    from financas.application.use_cases.investments import (
        FlowDirection,
        RegisterInvestmentFlow,
        RegisterInvestmentFlowCommand,
    )

    with pytest.raises(DomainError) as exc:
        redeem_with_tax(uow, broker, checking, cdb, 10_000, 10_500)
    assert exc.value.code == "NET_ABOVE_GROSS"
    with pytest.raises(DomainError) as exc:
        RegisterInvestmentFlow(uow).execute(
            RegisterInvestmentFlowCommand(
                broker.id,
                FlowDirection.CONTRIBUTION,
                D(2026, 4, 1),
                10_000,
                checking.id,
                holding_id=cdb.id,
                net_amount_cents=9_000,
            )
        )
    assert exc.value.code == "NET_ONLY_FOR_REDEMPTIONS"
    assert not uow.transactions.list_by_account(broker.id)  # nothing was written


def test_without_a_difference_there_is_no_tax_leg(
    uow: MemoryUnitOfWork, checking: Account, broker: Account, cdb: InvestmentHolding
) -> None:
    legs = redeem_with_tax(uow, broker, checking, cdb, 10_000, 10_000)
    assert len(legs) == 2 and {leg.transfer_id for leg in legs} == {legs[0].transfer_id}
