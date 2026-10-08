"""Balance at a date from informed anchors and movements (section 9.7)."""

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class AnchorPoint:
    on_date: dt.date
    balance_cents: int


def balance_on(
    anchors: Iterable[AnchorPoint],
    movements: Iterable[tuple[dt.date, int]],
    day: dt.date,
) -> int | None:
    """The balance at the end of ``day``, rolled forward from the latest anchor on or before it.

    An anchor is the balance at the end of its date: movements dated on it are already inside, and
    only movements after it (up to ``day``) are added. An anchor dated AFTER ``day`` never
    reaches back: a balance informed in October must not rewrite July. Only when ``day`` is before
    the very first anchor is that first anchor walked backwards (the best the system can know).
    ``None`` without any anchor.
    """
    points = sorted(anchors, key=lambda a: a.on_date)
    if not points:
        return None
    moves = list(movements)
    before = [a for a in points if a.on_date <= day]
    if before:
        base = before[-1]
        return base.balance_cents + sum(c for d, c in moves if base.on_date < d <= day)
    first = points[0]
    return first.balance_cents - sum(c for d, c in moves if day < d <= first.on_date)
