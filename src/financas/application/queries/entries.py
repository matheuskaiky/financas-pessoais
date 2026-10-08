"""Filters of the entries list that need no database round trip.

The payment-method filter ("Forma de pagamento"): ``cartao_credito`` is every entry of every
credit card (an account fact, so purchases entered before the column existed still match); the
others match the stored ``payment_method`` on any bank account.
"""

import datetime as dt
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from financas.domain.models import PaymentMethod, Transaction, TransactionKind, TransactionSplit
from financas.domain.money import YearMonth
from financas.domain.services.text import normalize_search


def parse_method_filter(text: str) -> str:
    """``""`` (every entry) or a valid method code; anything else is lenient: no filter."""
    try:
        return PaymentMethod(text.strip()).value if text.strip() else ""
    except ValueError:
        return ""


def matches_method(entry: Transaction, method: str, card_ids: Collection[str]) -> bool:
    if not method:
        return True
    if method == PaymentMethod.CREDIT_CARD.value:
        return entry.account_id in card_ids
    return entry.payment_method is not None and entry.payment_method.value == method


def filter_by_method(
    entries: Sequence[Transaction], method: str, card_ids: Collection[str]
) -> list[Transaction]:
    return [e for e in entries if matches_method(e, method, card_ids)]


@dataclass(frozen=True)
class DayTotals:
    """What one day of the list adds up to (integer cents, never a float).

    ``expense_cents`` is "Gastos do dia": expenses minus refunds, in categories that are the user's
    own (a refunded purchase counts nowhere, and a pass-through item of a neutral category is the
    money of someone else: 9.14). ``income_cents`` follows the same rule. Transfers are neither.
    The account balance at the end of the day is a different thing (``GetDayBalances``).
    """

    income_cents: int
    expense_cents: int


def day_totals(
    entries: Sequence[Transaction],
    neutral_category_ids: Collection[str] = (),
    splits: Mapping[str, Sequence[TransactionSplit]] | None = None,
) -> dict[dt.date, DayTotals]:
    """Income and spending of every day present in ``entries`` (neutral categories left out)."""
    neutral = set(neutral_category_ids)
    income: dict[dt.date, int] = defaultdict(int)
    spent: dict[dt.date, int] = defaultdict(int)
    days: set[dt.date] = set()
    for e in entries:
        days.add(e.posted_on)
        if e.is_refunded:
            continue
        if e.kind is TransactionKind.INCOME:
            if e.category_id not in neutral:
                income[e.posted_on] += e.amount_cents
        elif e.kind is TransactionKind.REFUND:
            spent[e.posted_on] -= e.amount_cents  # a refund is positive and reduces the spending
        elif e.kind is TransactionKind.EXPENSE:
            items = (splits or {}).get(e.id)
            if items:  # an itemized expense counts each item by its own category
                spent[e.posted_on] += sum(
                    i.amount_cents for i in items if i.category_id not in neutral
                )
            elif e.category_id not in neutral:
                spent[e.posted_on] -= e.amount_cents
    return {d: DayTotals(income[d], spent[d]) for d in days}


@dataclass(frozen=True)
class MonthTotals:
    """One month of a year-long list: how many rows it has and what it spent and earned."""

    count: int
    income_cents: int
    expense_cents: int


def month_totals(
    entries: Sequence[Transaction],
    neutral_category_ids: Collection[str] = (),
    splits: Mapping[str, Sequence[TransactionSplit]] | None = None,
) -> dict[YearMonth, MonthTotals]:
    """Per month of ``entries``: the row count and the spending and income (the same rules as the
    day header: neutral categories, refunded purchases and transfers are left out of the money)."""
    counts: dict[YearMonth, int] = defaultdict(int)
    for e in entries:
        counts[YearMonth.from_date(e.posted_on)] += 1
    income: dict[YearMonth, int] = defaultdict(int)
    spent: dict[YearMonth, int] = defaultdict(int)
    for day, totals in day_totals(entries, neutral_category_ids, splits).items():
        month = YearMonth.from_date(day)
        income[month] += totals.income_cents
        spent[month] += totals.expense_cents
    return {m: MonthTotals(n, income[m], spent[m]) for m, n in counts.items()}


UNCATEGORIZED_TOKEN = "__uncategorized__"  # in a category filter: "Não categorizado"


def filter_rows(
    entries: Sequence[Transaction],
    *,
    account_ids: Collection[str] = (),
    category_ids: Collection[str] = (),
    kind: str = "",
    text: str = "",
    splits: Mapping[str, Sequence[TransactionSplit]] | None = None,
    plan_category_ids: Mapping[str, Collection[str]] | None = None,
    uncategorized_category_id: str | None = None,
) -> list[Transaction]:
    """The rows of the entries list that pass every active filter.

    Several accounts (or categories) are additive: an entry passes the dimension when it belongs
    to ANY of them; the dimensions combine with AND (account, category, kind, text). A category
    matches the entry's own category or the category of any of its items; an installment purchase
    row (``plan_category_ids``: its anchor entry id to the categories of the whole plan) by the
    plan's categories. ``UNCATEGORIZED_TOKEN`` means "Não categorizado": the fallback category
    (``uncategorized_category_id``) or an entry with no category and no items. ``text`` is already
    normalized (see ``normalize_search``) and matches the description or the merchant.
    """
    by_entry = splits or {}
    plans = plan_category_ids or {}
    chosen = {c for c in category_ids if c != UNCATEGORIZED_TOKEN}
    wants_uncategorized = UNCATEGORIZED_TOKEN in category_ids
    if wants_uncategorized and uncategorized_category_id:
        chosen.add(uncategorized_category_id)
    accounts = set(account_ids)

    def category_ok(t: Transaction) -> bool:
        if t.id in plans:
            return bool(chosen & set(plans[t.id]))
        own = {item.category_id for item in by_entry.get(t.id, ())}
        if t.category_id:
            own.add(t.category_id)
        if chosen & own:
            return True
        return wants_uncategorized and t.category_id is None and not by_entry.get(t.id)

    return [
        t
        for t in entries
        if (not accounts or t.account_id in accounts)
        and (not kind or t.kind.value == kind)
        and (not category_ids or category_ok(t))
        and (not text or text in t.description_search or text in normalize_search(t.merchant or ""))
    ]
