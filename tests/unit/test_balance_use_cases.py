import datetime as dt

import pytest

from fakes import MemoryUnitOfWork
from financas.application.queries.balances import ListAccountBalances
from financas.application.use_cases.balances import RecordBalance, RecordBalanceCommand
from financas.application.use_cases.transactions import (
    RegisterTransaction,
    RegisterTransactionCommand,
    RegisterTransfer,
    RegisterTransferCommand,
)
from financas.domain.errors import DomainError
from financas.domain.models import Account, TransactionKind

D = dt.date


def spend(uow: MemoryUnitOfWork, account: Account, day: dt.date, cents: int) -> None:
    RegisterTransaction(uow).execute(
        RegisterTransactionCommand(account.id, day, TransactionKind.EXPENSE, cents, "gasto")
    )


def test_first_balance_has_nothing_to_compare(uow: MemoryUnitOfWork, checking: Account) -> None:
    result = RecordBalance(uow).execute(RecordBalanceCommand(checking.id, D(2026, 7, 1), 100_000))
    assert result.computed_cents is None and result.difference_cents is None
    assert uow.anchors.list_for_account(checking.id)[0].balance_cents == 100_000


def test_difference_points_to_missing_entries(uow: MemoryUnitOfWork, checking: Account) -> None:
    use_case = RecordBalance(uow)
    use_case.execute(RecordBalanceCommand(checking.id, D(2026, 7, 1), 100_000))
    spend(uow, checking, D(2026, 7, 5), 30_000)
    result = use_case.execute(RecordBalanceCommand(checking.id, D(2026, 7, 10), 65_000, "app"))
    assert result.computed_cents == 70_000
    assert result.difference_cents == -5_000  # 50 reais of spending were never entered
    assert result.anchor.note == "app"


def test_same_day_replaces_the_anchor_and_ignores_itself(
    uow: MemoryUnitOfWork, checking: Account
) -> None:
    use_case = RecordBalance(uow)
    use_case.execute(RecordBalanceCommand(checking.id, D(2026, 7, 1), 100_000))
    use_case.execute(RecordBalanceCommand(checking.id, D(2026, 7, 10), 90_000))
    again = use_case.execute(RecordBalanceCommand(checking.id, D(2026, 7, 10), 95_000))
    assert again.computed_cents == 100_000
    anchors = uow.anchors.list_for_account(checking.id)
    assert [a.balance_cents for a in anchors] == [100_000, 95_000]


def test_negative_balance_is_valid(uow: MemoryUnitOfWork, checking: Account) -> None:
    result = RecordBalance(uow).execute(RecordBalanceCommand(checking.id, D(2026, 7, 1), -2_500))
    assert result.anchor.balance_cents == -2_500


def test_investment_valuation_shows_yield_as_the_difference(
    uow: MemoryUnitOfWork, checking: Account, savings: Account
) -> None:
    use_case = RecordBalance(uow)
    use_case.execute(RecordBalanceCommand(savings.id, D(2026, 7, 1), 1_000_000))
    RegisterTransfer(uow).execute(
        RegisterTransferCommand(checking.id, savings.id, D(2026, 7, 10), 100_000)
    )
    result = use_case.execute(RecordBalanceCommand(savings.id, D(2026, 7, 31), 1_112_000))
    assert result.computed_cents == 1_100_000
    assert result.difference_cents == 12_000


def test_list_balances_marks_missing_anchor_as_unavailable(
    uow: MemoryUnitOfWork, checking: Account, savings: Account
) -> None:
    RecordBalance(uow).execute(RecordBalanceCommand(checking.id, D(2026, 7, 1), 100_000))
    spend(uow, checking, D(2026, 7, 5), 25_000)
    rows = {r.account_id: r for r in ListAccountBalances(uow).execute(D(2026, 7, 20))}
    assert rows[checking.id].balance_cents == 75_000
    assert rows[checking.id].last_anchor_date == D(2026, 7, 1)
    assert rows[savings.id].balance_cents is None
    assert rows[savings.id].last_anchor_date is None


# --- calibrating the opening balance from one trusted balance ---


def _calibration_setup(uow, checking):
    from financas.application.use_cases.balances import RecordBalance, RecordBalanceCommand
    from financas.application.use_cases.transactions import (
        RegisterTransaction,
        RegisterTransactionCommand,
    )
    from financas.domain.models import TransactionKind

    D = dt.date
    RecordBalance(uow).execute(RecordBalanceCommand(checking.id, D(2026, 1, 1), 0))
    RecordBalance(uow).execute(RecordBalanceCommand(checking.id, D(2026, 5, 1), 0))  # the conflict
    for day, kind, cents in (
        (D(2026, 1, 1), TransactionKind.INCOME, 777),  # on the opening date: inside the opening
        (D(2026, 3, 10), TransactionKind.INCOME, 300_000),
        (D(2026, 7, 23), TransactionKind.EXPENSE, 120_000),
        (D(2026, 10, 8), TransactionKind.EXPENSE, 5_000),  # on the target date: counts
        (D(2026, 10, 9), TransactionKind.EXPENSE, 9_999),  # after: never counts
    ):
        RegisterTransaction(uow).execute(
            RegisterTransactionCommand(checking.id, day, kind, cents, "x")
        )


def test_the_opening_balance_makes_the_records_land_on_the_trusted_balance(uow, checking) -> None:
    from financas.application.use_cases.balances import (
        CalibrateOpeningBalances,
        CalibrationTarget,
    )
    from financas.domain.services.balances import AnchorPoint, balance_on

    D = dt.date
    _calibration_setup(uow, checking)
    (row,) = CalibrateOpeningBalances(uow).execute(
        [CalibrationTarget(checking.id, 4_486)], D(2026, 1, 1), D(2026, 10, 8), apply=True
    )
    # movements after 01/01 up to 10/08: +300.000 - 120.000 - 5.000 = 175.000
    assert (row.movements_cents, row.opening_cents) == (175_000, 4_486 - 175_000)
    assert row.conflicting_dates == (D(2026, 5, 1),) and row.previous_opening_cents == 0
    anchors = {a.on_date: a.balance_cents for a in uow.anchors.list_for_account(checking.id)}
    assert anchors == {
        D(2026, 1, 1): 4_486 - 175_000,
        D(2026, 10, 8): 4_486,
    }  # the 05/01 zero is gone
    points = [AnchorPoint(d, b) for d, b in anchors.items()]
    movements = uow.transactions.movements(checking.id)
    assert balance_on(points, movements, D(2026, 10, 8)) == 4_486  # exactly the real balance
    assert balance_on(points, movements, D(2026, 7, 23)) == 4_486 - 175_000 + 300_000 - 120_000


def test_a_dry_run_changes_nothing(uow, checking) -> None:
    from financas.application.use_cases.balances import (
        CalibrateOpeningBalances,
        CalibrationTarget,
    )

    D = dt.date
    _calibration_setup(uow, checking)
    before = [(a.on_date, a.balance_cents) for a in uow.anchors.list_for_account(checking.id)]
    (row,) = CalibrateOpeningBalances(uow).execute(
        [CalibrationTarget(checking.id, 4_486)], D(2026, 1, 1), D(2026, 10, 8)
    )
    assert row.conflicting_dates == (D(2026, 5, 1),)
    assert [
        (a.on_date, a.balance_cents) for a in uow.anchors.list_for_account(checking.id)
    ] == before


def test_calibration_refuses_cards_holdings_accounts_and_bad_dates(uow, card, checking) -> None:
    from financas.application.use_cases.balances import (
        CalibrateOpeningBalances,
        CalibrationTarget,
    )

    D = dt.date
    with pytest.raises(DomainError) as exc:
        CalibrateOpeningBalances(uow).execute(
            [CalibrationTarget(card.id, 1)], D(2026, 1, 1), D(2026, 10, 8)
        )
    assert exc.value.code == "BALANCE_NOT_FOR_CARDS"
    with pytest.raises(DomainError) as exc:
        CalibrateOpeningBalances(uow).execute(
            [CalibrationTarget(checking.id, 1)], D(2026, 10, 8), D(2026, 1, 1)
        )
    assert exc.value.code == "CALIBRATION_DATES_INVALID"
