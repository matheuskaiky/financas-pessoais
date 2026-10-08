"""The payment-method filter of the entries list and the wording-based inference."""

import dataclasses
import datetime as dt

import pytest

from financas.application.queries.entries import (
    UNCATEGORIZED_TOKEN,
    DayTotals,
    day_totals,
    filter_by_method,
    filter_rows,
    matches_method,
    month_totals,
    parse_method_filter,
)
from financas.domain.models import (
    AccountKind,
    PaymentMethod,
    Transaction,
    TransactionKind,
    TransactionSplit,
)
from financas.domain.services.payment_methods import default_payment_method, infer_payment_method

PM = PaymentMethod


def entry(account: str, method: PaymentMethod | None, name: str = "x") -> Transaction:
    return Transaction(
        id=name,
        account_id=account,
        posted_on=dt.date(2026, 7, 1),
        kind=TransactionKind.EXPENSE,
        category_id="c",
        amount_cents=-100,
        description=name,
        description_search=name,
        payment_method=method,
    )


ROWS = [
    entry("bank", PM.PIX, "pix1"),
    entry("bank", PM.PIX, "pix2"),
    entry("bank2", PM.DEBIT, "deb"),
    entry("bank", PM.BOLETO, "bol"),
    entry("bank", None, "old"),  # not informed (an entry from before the column)
    entry("card", PM.CREDIT_CARD, "card1"),
    dataclasses.replace(entry("card", None, "card2")),  # a card entry always counts as a card
]


@pytest.mark.parametrize(
    ("method", "expected"),
    [
        ("", ["pix1", "pix2", "deb", "bol", "old", "card1", "card2"]),
        ("cartao_credito", ["card1", "card2"]),
        ("pix", ["pix1", "pix2"]),  # across every bank account
        ("debito", ["deb"]),
        ("boleto", ["bol"]),
        ("dinheiro", []),
    ],
)
def test_filter_by_method(method: str, expected: list[str]) -> None:
    assert [e.id for e in filter_by_method(ROWS, method, {"card"})] == expected


def test_a_blank_filter_matches_everything_and_a_bad_one_is_ignored() -> None:
    assert all(matches_method(e, "", {"card"}) for e in ROWS)
    assert parse_method_filter("") == "" and parse_method_filter("cheque") == ""
    assert parse_method_filter(" pix ") == "pix" and parse_method_filter("cartao_credito")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("PIX TRANSF JOAO S", PM.PIX),
        ("Pix enviado - Padaria", PM.PIX),
        ("PAGTO ELETRON COBRANCA CONDOMINIO", PM.BOLETO),
        ("Pagamento de boleto - Luz", PM.BOLETO),
        ("COMPRA DEBITO MERCADO CENTRAL", PM.DEBIT),
        ("Compra no débito - Padaria", PM.DEBIT),
        ("TED recebida", PM.TED),
        ("DOC enviado", PM.TRANSFER),
        ("Salário", None),
        ("Supermercado", None),
    ],
)
def test_the_description_points_to_a_method(text: str, expected: PaymentMethod | None) -> None:
    assert infer_payment_method(text) is expected


def test_the_default_depends_on_the_account_and_falls_back_to_pix() -> None:
    assert default_payment_method(AccountKind.CREDIT_CARD, "PIX qualquer") is PM.CREDIT_CARD
    assert default_payment_method(AccountKind.CHECKING, "COMPRA DEBITO X") is PM.DEBIT
    assert default_payment_method(AccountKind.CHECKING, "Salário") is PM.PIX  # the fallback
    assert default_payment_method(AccountKind.INVESTMENT, "Aporte") is None


# --- the day's totals and net balance ("Saldo do dia") ---

_DAY = dt.date(2026, 7, 10)


def _entry(kind: TransactionKind, cents: int, **kw: object) -> Transaction:
    return Transaction(
        id=f"t{abs(hash((kind, cents, tuple(kw.items()))))}{len(kw)}",
        account_id=str(kw.pop("account_id", "a1")),
        posted_on=dt.date.fromisoformat(str(kw.pop("day", _DAY))),
        kind=kind,
        category_id=kw.pop("category_id", "c"),  # type: ignore[arg-type]
        amount_cents=cents,
        description="x",
        description_search="x",
        **kw,  # type: ignore[arg-type]
    )


def test_a_day_with_only_expenses_has_no_income() -> None:
    totals = day_totals(
        [
            _entry(TransactionKind.EXPENSE, -12_000),
            _entry(TransactionKind.EXPENSE, -30_000, notes="b"),
        ]
    )
    assert totals[_DAY] == DayTotals(0, 42_000)


def test_income_and_spending_are_summed_apart() -> None:
    totals = day_totals(
        [_entry(TransactionKind.INCOME, 300_000), _entry(TransactionKind.EXPENSE, -120_000)]
    )
    assert totals[_DAY] == DayTotals(300_000, 120_000)


def test_refunds_reduce_the_spending_and_refunded_purchases_count_nowhere() -> None:
    day = day_totals(
        [
            _entry(TransactionKind.EXPENSE, -10_000),
            _entry(TransactionKind.REFUND, 2_500, notes="r"),
            _entry(TransactionKind.EXPENSE, -99_999, is_refunded=True),
        ]
    )[_DAY]
    assert day.expense_cents == 7_500


def test_transfers_are_neither_income_nor_spending() -> None:
    legs = [
        _entry(TransactionKind.EXPENSE, -10_000),
        _entry(TransactionKind.TRANSFER, -50_000, notes="out"),
        _entry(TransactionKind.TRANSFER, 20_000, notes="in"),
    ]
    assert day_totals(legs)[_DAY] == DayTotals(0, 10_000)


def test_a_neutral_category_is_left_out_of_the_days_spending_and_income() -> None:
    entries = [
        _entry(TransactionKind.EXPENSE, -50_000, category_id="third"),
        _entry(TransactionKind.INCOME, 25_000, category_id="third", notes="pai"),
        _entry(TransactionKind.EXPENSE, -1_000),
    ]
    assert day_totals(entries, {"third"})[_DAY] == DayTotals(0, 1_000)
    assert day_totals(entries)[_DAY] == DayTotals(25_000, 51_000)  # without the flag it counts


def test_a_day_with_only_neutral_money_spends_nothing() -> None:
    entries = [_entry(TransactionKind.EXPENSE, -25_000, category_id="third")]
    assert day_totals(entries, {"third"})[_DAY] == DayTotals(0, 0)


def test_an_itemized_expense_leaves_out_only_its_neutral_items() -> None:
    parent = _entry(TransactionKind.EXPENSE, -10_000, category_id=None)
    items = [
        TransactionSplit("s1", parent.id, "mercado", "food", 6_000),
        TransactionSplit("s2", parent.id, "conta do pai", "third", 4_000),
    ]
    assert day_totals([parent], {"third"}, {parent.id: items})[_DAY].expense_cents == 6_000


def test_every_day_is_summed_on_its_own_and_money_stays_an_int() -> None:
    totals = day_totals(
        [
            _entry(TransactionKind.INCOME, 100, day="2026-07-09"),
            _entry(TransactionKind.EXPENSE, -300, day="2026-07-10"),
        ]
    )
    assert {d.isoformat(): (t.income_cents, t.expense_cents) for d, t in totals.items()} == {
        "2026-07-09": (100, 0),
        "2026-07-10": (0, 300),
    }
    assert all(isinstance(t.expense_cents, int) for t in totals.values())


# --- several accounts and categories, and the year view ---


def _row(kind: TransactionKind, cents: int, account: str, category: str | None, n: int, **kw):
    description = kw.pop("description", "x")
    return Transaction(
        id=f"r{n}",
        account_id=account,
        posted_on=kw.pop("day", dt.date(2026, 7, 10)),
        kind=kind,
        category_id=category,
        amount_cents=cents,
        description=description,
        description_search=description,
        **kw,
    )


FILTER_ROWS = [
    _row(TransactionKind.EXPENSE, -1_000, "a1", "food", 1),
    _row(TransactionKind.EXPENSE, -2_000, "a2", "home", 2),
    _row(TransactionKind.EXPENSE, -3_000, "a3", "food", 3),
    _row(TransactionKind.INCOME, 9_000, "a1", "salary", 4),
    _row(TransactionKind.EXPENSE, -500, "a2", None, 5),
]


def test_two_accounts_return_both_and_exclude_the_others() -> None:
    kept = filter_rows(FILTER_ROWS, account_ids=["a1", "a2"])
    assert {t.id for t in kept} == {"r1", "r2", "r4", "r5"}


def test_two_categories_return_entries_of_either() -> None:
    assert {t.id for t in filter_rows(FILTER_ROWS, category_ids=["food", "salary"])} == {
        "r1",
        "r3",
        "r4",
    }


def test_accounts_and_categories_combine_with_and_across_and_or_within() -> None:
    kept = filter_rows(FILTER_ROWS, account_ids=["a1", "a3"], category_ids=["food", "home"])
    assert {t.id for t in kept} == {"r1", "r3"}  # a2/home is out: its account is not chosen


def test_the_kind_and_the_text_still_narrow_the_result() -> None:
    kept = filter_rows(
        FILTER_ROWS, account_ids=["a1", "a2"], kind="expense", category_ids=["food", "home"]
    )
    assert {t.id for t in kept} == {"r1", "r2"}
    named = [_row(TransactionKind.EXPENSE, -1, "a1", "food", 9, description="padaria")]
    assert filter_rows(named, text="pad") == named and filter_rows(named, text="zzz") == []


def test_the_uncategorized_token_finds_the_fallback_category_and_entries_with_none() -> None:
    rows = [*FILTER_ROWS, _row(TransactionKind.EXPENSE, -700, "a1", "fallback", 6)]
    kept = filter_rows(
        rows, category_ids=[UNCATEGORIZED_TOKEN], uncategorized_category_id="fallback"
    )
    assert {t.id for t in kept} == {"r5", "r6"}
    both = filter_rows(
        rows, category_ids=[UNCATEGORIZED_TOKEN, "home"], uncategorized_category_id="fallback"
    )
    assert {t.id for t in both} == {"r2", "r5", "r6"}


def test_an_itemized_entry_matches_the_category_of_any_item_and_a_plan_by_its_categories() -> None:
    parent = _row(TransactionKind.EXPENSE, -10_000, "a1", None, 7)
    items = {
        parent.id: [
            TransactionSplit("s1", parent.id, "a", "food", 6_000),
            TransactionSplit("s2", parent.id, "b", "home", 4_000),
        ]
    }
    assert filter_rows([parent], category_ids=["home"], splits=items) == [parent]
    assert filter_rows([parent], category_ids=[UNCATEGORIZED_TOKEN], splits=items) == []
    plan_row = _row(TransactionKind.EXPENSE, -9_000, "a1", "food", 8)
    assert filter_rows(
        [plan_row], category_ids=["home"], plan_category_ids={plan_row.id: ["home", "food"]}
    ) == [plan_row]


def test_the_year_view_totals_every_month_with_its_own_count_and_spending() -> None:
    rows = [
        _row(TransactionKind.EXPENSE, -1_000, "a1", "food", 10, day=dt.date(2026, 1, 5)),
        _row(TransactionKind.EXPENSE, -2_000, "a1", "food", 11, day=dt.date(2026, 3, 9)),
        _row(TransactionKind.EXPENSE, -3_000, "a1", "food", 12, day=dt.date(2026, 3, 20)),
        _row(TransactionKind.INCOME, 8_000, "a1", "salary", 13, day=dt.date(2026, 3, 1)),
        _row(TransactionKind.EXPENSE, -7_000, "a1", "third", 14, day=dt.date(2026, 3, 2)),
    ]
    stats = month_totals(rows, {"third"})  # a neutral category stays out of the money
    assert {str(m): (s.count, s.income_cents, s.expense_cents) for m, s in stats.items()} == {
        "2026-01": (1, 0, 1_000),
        "2026-03": (4, 8_000, 5_000),
    }
    assert sum(s.expense_cents for s in stats.values()) == 6_000  # the year's spending
