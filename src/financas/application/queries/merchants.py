"""Merchants: autocomplete suggestions and the "Principais Estabelecimentos" ranking.

Definitions (each one has a test):
- A merchant is what the user typed in the entry's ``merchant`` field. Spellings that differ only
  in case or accents are one merchant (the key is :func:`normalize_search`); the name shown is the
  spelling used most often.
- The ranking counts **expenses** only, by competence (a card purchase in its statement month),
  leaving out refunded purchases and transfers. Entries with no merchant fall in one
  "unidentified" bucket, shown apart.
- ``total_spent_cents`` is the sum of the entries' amounts; ``percentage_of_total`` is that over
  all the period's expenses (identified or not); ``average_ticket_cents`` is the total over the
  number of entries, rounded half up to the cent.
- The main category of a merchant is the one its entries (or the items of an itemized entry) fall
  in most often; ties go to the larger amount.
"""

import datetime as dt
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from financas.application.queries.summary import Period
from financas.domain.models import Category, Transaction, TransactionKind, TransactionSplit
from financas.domain.ports import Clock, UnitOfWork
from financas.domain.services.splits import allocations, split_ids
from financas.domain.services.text import normalize_search

DEFAULT_LIMIT = 10


@dataclass(frozen=True)
class MerchantRow:
    merchant: str | None  # ``None``: the entries that name no merchant
    total_spent_cents: int
    percentage_of_total: float  # of the period's expenses, 0 to 1
    transaction_count: int
    average_ticket_cents: int
    top_category_id: str | None
    top_category_name: str | None


@dataclass(frozen=True)
class MerchantsSummary:
    period: Period
    total_expenses_cents: int
    rows: list[MerchantRow]  # identified merchants, biggest first, at most ``limit``
    unidentified: MerchantRow | None
    merchant_count: int  # distinct identified merchants in the period, before the limit


def _is_neutral(categories: Mapping[str, Category], category_id: str) -> bool:
    return category_id in categories and categories[category_id].is_neutral


def _display_name(spellings: Counter[str]) -> str:
    """The most used spelling; ties go to the alphabetically first."""
    return sorted(spellings.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]


def _row(
    merchant: str | None,
    entries: Sequence[Transaction],
    total_expenses: int,
    categories: Mapping[str, Category],
    splits: Mapping[str, Sequence[TransactionSplit]],
) -> MerchantRow:
    total = sum(-t.amount_cents for t in entries)
    count = len(entries)
    per_category: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # id -> [entries, cents]
    for t in entries:
        for category_id, cents in allocations(t, splits):
            if _is_neutral(categories, category_id):
                continue  # pass-through money is nobody's category (9.14)
            per_category[category_id][0] += 1
            per_category[category_id][1] += -cents
    top = max(per_category.items(), key=lambda kv: (kv[1][0], kv[1][1], kv[0]), default=None)
    top_id = top[0] if top else None
    return MerchantRow(
        merchant=merchant,
        total_spent_cents=total,
        percentage_of_total=total / total_expenses if total_expenses else 0.0,
        transaction_count=count,
        average_ticket_cents=(2 * total + count) // (2 * count) if count else 0,
        top_category_id=top_id,
        top_category_name=categories[top_id].name
        if top_id is not None and top_id in categories
        else None,
    )


def rank_merchants(
    transactions: Iterable[Transaction],
    categories: Mapping[str, Category],
    splits: Mapping[str, Sequence[TransactionSplit]],
    period: Period,
    limit: int = DEFAULT_LIMIT,
) -> MerchantsSummary:
    expenses = [
        t
        for t in transactions
        if t.kind is TransactionKind.EXPENSE
        and not t.is_refunded
        and not (t.category_id is not None and _is_neutral(categories, t.category_id))
    ]
    total_expenses = sum(-t.amount_cents for t in expenses)
    groups: dict[str, list[Transaction]] = defaultdict(list)
    spellings: dict[str, Counter[str]] = defaultdict(Counter)
    anonymous: list[Transaction] = []
    for t in expenses:
        if t.merchant and t.merchant.strip():
            key = normalize_search(t.merchant)
            groups[key].append(t)
            spellings[key][t.merchant] += 1
        else:
            anonymous.append(t)
    rows = [
        _row(_display_name(spellings[key]), entries, total_expenses, categories, splits)
        for key, entries in groups.items()
    ]
    rows.sort(key=lambda r: (-r.total_spent_cents, normalize_search(r.merchant or "")))
    return MerchantsSummary(
        period=period,
        total_expenses_cents=total_expenses,
        rows=rows[: max(0, limit)],
        unidentified=(
            _row(None, anonymous, total_expenses, categories, splits) if anonymous else None
        ),
        merchant_count=len(rows),
    )


class GetTopMerchants:
    """``get_top_merchants_summary``: the ranking of one period (default: ten merchants)."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, period: Period, limit: int = DEFAULT_LIMIT) -> MerchantsSummary:
        with self._uow as uow:
            categories = {c.id: c for c in uow.categories.list_all()}
            transactions = uow.transactions.list_for_competence(period.start, period.end)
            splits = uow.transactions.splits_for(split_ids(transactions))
        return rank_merchants(transactions, categories, splits, period, limit)


class ListMerchants:
    """``get_distinct_merchants``: every merchant typed so far, once, sorted ignoring accents."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, account_id: str | None = None) -> list[str]:
        with self._uow as uow:
            counts = uow.transactions.merchant_counts(account_id)
        spellings: dict[str, Counter[str]] = defaultdict(Counter)
        for name, count in counts:
            cleaned = " ".join(name.split())
            if cleaned:
                spellings[normalize_search(cleaned)][cleaned] += count
        return [_display_name(spellings[key]) for key in sorted(spellings)]


# --- autocomplete of the merchant field: the user's whole catalogue, never a recent slice ---

MERCHANT_HALF_LIFE_DAYS = 180
MERCHANT_FLOOR = 0.1  # an old merchant ranks lower but never drops out of the list
MERCHANT_SUGGESTION_LIMIT = 8


@dataclass(frozen=True)
class MerchantSuggestion:
    name: str  # the most used spelling
    count: int
    last_on: dt.date
    score: float


class ListMerchantSuggestions:
    """Every merchant the user ever typed, on any account, ranked by use and recency.

    Spellings that differ only in case or accents are one merchant (the most used spelling is
    shown). ``score = count * (floor + (1 - floor) * 0.5 ** (age / half_life))``: frequent and
    recent first, but a merchant last seen two years ago is still offered. ``q`` matches anywhere in
    the name, ignoring case and accents. ``limit=None`` returns the whole catalogue (the page
    embeds it so typing needs no request).
    """

    def __init__(self, uow: UnitOfWork, clock: Clock) -> None:
        self._uow = uow
        self._clock = clock

    def execute(
        self, q: str = "", limit: int | None = MERCHANT_SUGGESTION_LIMIT
    ) -> list[MerchantSuggestion]:
        today = self._clock.today()
        wanted = normalize_search(q)
        with self._uow as uow:
            usage = uow.transactions.merchant_usage(None)
        spellings: dict[str, Counter[str]] = defaultdict(Counter)
        totals: dict[str, int] = defaultdict(int)
        latest: dict[str, dt.date] = {}
        for name, count, last in usage:
            cleaned = " ".join(name.split())
            if not cleaned:
                continue
            key = normalize_search(cleaned)
            spellings[key][cleaned] += count
            totals[key] += count
            latest[key] = max(latest.get(key, last), last)
        rows: list[MerchantSuggestion] = []
        for key, names in spellings.items():
            if wanted and wanted not in key:
                continue
            age = max((today - latest[key]).days, 0)
            decay = MERCHANT_FLOOR + (1 - MERCHANT_FLOOR) * 0.5 ** (age / MERCHANT_HALF_LIFE_DAYS)
            rows.append(
                MerchantSuggestion(
                    _display_name(names), totals[key], latest[key], round(totals[key] * decay, 6)
                )
            )
        rows.sort(key=lambda r: (-r.score, -r.last_on.toordinal(), normalize_search(r.name)))
        return rows if limit is None else rows[: max(1, limit)]
