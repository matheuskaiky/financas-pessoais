"""Informed balances (anchors). For investment accounts the same record is a valuation."""

import datetime as dt
from dataclasses import dataclass

from financas.application.use_cases._common import found, new_id
from financas.domain.errors import DomainError
from financas.domain.models import AccountKind, BalanceAnchor, InvestmentTracking
from financas.domain.ports import UnitOfWork
from financas.domain.rules import validate_gross_balance
from financas.domain.services.balances import AnchorPoint, balance_on
from financas.domain.services.investments import current_value
from financas.domain.services.text import clean_text


@dataclass(frozen=True)
class RecordBalanceCommand:
    account_id: str
    on_date: dt.date
    balance_cents: int  # signed: an overdrawn account is negative; net for an investment
    note: str | None = None
    gross_balance_cents: int | None = None  # investment accounts only


@dataclass(frozen=True)
class RecordBalanceResult:
    anchor: BalanceAnchor
    computed_cents: int | None  # what the system expected for that date, before this anchor
    difference_cents: int | None  # informed - computed (missing entries, or yield)


class RecordBalance:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, cmd: RecordBalanceCommand) -> RecordBalanceResult:
        with self._uow as uow:
            account = found(uow.accounts.get(cmd.account_id), "account")
            if account.kind is AccountKind.CREDIT_CARD:
                raise DomainError("BALANCE_NOT_FOR_CARDS")
            if account.tracking is InvestmentTracking.HOLDINGS:
                raise DomainError("ACCOUNT_TRACKS_HOLDINGS")
            if cmd.gross_balance_cents is not None:
                if account.kind is not AccountKind.INVESTMENT:
                    raise DomainError("GROSS_ONLY_FOR_INVESTMENTS")
                validate_gross_balance(cmd.balance_cents, cmd.gross_balance_cents)
            others = [
                AnchorPoint(a.on_date, a.balance_cents)
                for a in uow.anchors.list_for_account(cmd.account_id)
                if a.on_date != cmd.on_date
            ]
            movements = uow.transactions.movements(cmd.account_id)
            if account.kind is AccountKind.INVESTMENT:
                # the yield since the LAST valuation (9.7), not since the nearest anchor
                before = [a for a in others if a.on_date < cmd.on_date]
                computed = current_value(before, movements, cmd.on_date)
            else:
                computed = balance_on(others, movements, cmd.on_date)
            anchor = BalanceAnchor(
                id=new_id(),
                account_id=cmd.account_id,
                on_date=cmd.on_date,
                balance_cents=cmd.balance_cents,
                note=clean_text(cmd.note) if cmd.note else None,
                gross_balance_cents=cmd.gross_balance_cents,
            )
            uow.anchors.upsert(anchor)
            uow.commit()
        difference = None if computed is None else cmd.balance_cents - computed
        return RecordBalanceResult(anchor, computed, difference)


@dataclass(frozen=True)
class CalibrationTarget:
    account_id: str
    target_cents: int  # the balance the account really had at the end of the target date


@dataclass(frozen=True)
class CalibrationRow:
    account_id: str
    target_cents: int
    movements_cents: int  # what the entries move after the opening date, up to the target date
    opening_cents: int  # target - movements: the balance that makes the records add up
    previous_opening_cents: int | None  # the anchor that was on the opening date, if any
    conflicting_dates: tuple[dt.date, ...]  # informed balances in between, removed on apply


class CalibrateOpeningBalances:
    """Back-calculate each account's balance on an opening date from one trusted balance later on.

    ``opening = target - sum(entries after the opening date, up to and including the target date)``:
    with the opening anchor in place, rolling the entries forward lands exactly on the target.
    Informed balances strictly between the two dates conflict with that (they were typed against
    records that did not add up) and are removed; the target date gets an anchor with the trusted
    balance, and balances after it stay. Only accounts tracked as a whole (checking, or an
    investment account tracked by account) have anchors. All accounts change in one unit of work,
    and nothing is written unless ``apply``.
    """

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(
        self,
        targets: list[CalibrationTarget],
        opening_on: dt.date,
        target_on: dt.date,
        apply: bool = False,
    ) -> list[CalibrationRow]:
        if opening_on >= target_on:
            raise DomainError("CALIBRATION_DATES_INVALID")
        rows: list[CalibrationRow] = []
        with self._uow as uow:
            for target in targets:
                account = found(uow.accounts.get(target.account_id), "account")
                if account.kind is AccountKind.CREDIT_CARD:
                    raise DomainError("BALANCE_NOT_FOR_CARDS")
                if account.tracking is InvestmentTracking.HOLDINGS:
                    raise DomainError("ACCOUNT_TRACKS_HOLDINGS")
                moved = sum(
                    c
                    for d, c in uow.transactions.movements(account.id)
                    if opening_on < d <= target_on
                )
                anchors = uow.anchors.list_for_account(account.id)
                previous = next((a for a in anchors if a.on_date == opening_on), None)
                conflicting = [a for a in anchors if opening_on < a.on_date < target_on]
                rows.append(
                    CalibrationRow(
                        account.id,
                        target.target_cents,
                        moved,
                        target.target_cents - moved,
                        previous.balance_cents if previous else None,
                        tuple(a.on_date for a in conflicting),
                    )
                )
                if not apply:
                    continue
                for anchor in conflicting:
                    uow.anchors.delete(anchor.id)
                for day, cents in (
                    (opening_on, target.target_cents - moved),
                    (target_on, target.target_cents),
                ):
                    uow.anchors.upsert(
                        BalanceAnchor(
                            id=new_id(),
                            account_id=account.id,
                            on_date=day,
                            balance_cents=cents,
                            note=None,
                        )
                    )
            if apply:
                uow.commit()
        return rows
