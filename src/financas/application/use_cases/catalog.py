"""Institutions, accounts, categories and their appearance (9.9)."""

import datetime as dt
from dataclasses import dataclass, replace
from enum import StrEnum

from financas.application.use_cases._common import found, new_id
from financas.domain.errors import DomainError
from financas.domain.models import (
    Account,
    AccountKind,
    AssetClass,
    BalanceAnchor,
    Category,
    CategoryGroup,
    CategoryKind,
    HoldingStatus,
    Institution,
    InvestmentTracking,
    TransactionKind,
)
from financas.domain.ports import ImageStore, UnitOfWork, Work
from financas.domain.rules import (
    category_accepts,
    normalize_color,
    validate_card_settings,
    validate_group_kind,
)
from financas.domain.services.text import clean_text, normalize_search, slugify


def _name(text: str) -> str:
    name = clean_text(text)
    if not name:
        raise DomainError("EMPTY_NAME")
    return name


def _slug(explicit: str | None, name: str) -> str:
    slug = slugify(explicit if explicit else name)
    if not slug:
        raise DomainError("INVALID_SLUG")
    return slug


@dataclass(frozen=True)
class CreateInstitutionCommand:
    name: str
    slug: str | None = None
    group_slug: str | None = None
    color: str | None = None


class CreateInstitution:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, cmd: CreateInstitutionCommand) -> Institution:
        name = _name(cmd.name)
        institution = Institution(
            id=new_id(),
            slug=_slug(cmd.slug, name),
            name=name,
            group_slug=slugify(cmd.group_slug) if cmd.group_slug else None,
            color=normalize_color(cmd.color),
        )
        with self._uow as uow:
            if uow.institutions.get_by_slug(institution.slug) is not None:
                raise DomainError("DUPLICATE_SLUG", slug=institution.slug)
            uow.institutions.add(institution)
            uow.commit()
        return institution


@dataclass(frozen=True)
class CreateAccountCommand:
    kind: AccountKind
    institution_id: str
    nickname: str
    color: str | None = None
    closing_days_before_due: int | None = None  # credit cards only
    due_day: int | None = None
    credit_limit_cents: int | None = None
    asset_class: AssetClass | None = None  # investment accounts only (default: other)
    is_emergency_fund: bool = False
    opening_balance_cents: int | None = None  # the account's first informed balance (not cards)
    opening_balance_on: dt.date | None = None


class CreateAccount:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, cmd: CreateAccountCommand) -> Account:
        if cmd.kind is AccountKind.CREDIT_CARD:
            validate_card_settings(cmd.closing_days_before_due, cmd.due_day, cmd.credit_limit_cents)
        elif (cmd.closing_days_before_due, cmd.due_day, cmd.credit_limit_cents) != (
            None,
            None,
            None,
        ):
            raise DomainError("CARD_FIELDS_ONLY_FOR_CARDS")
        investment = cmd.kind is AccountKind.INVESTMENT
        if not investment and (cmd.asset_class is not None or cmd.is_emergency_fund):
            raise DomainError("INVESTMENT_FIELDS_ONLY_FOR_INVESTMENTS")
        if (cmd.opening_balance_cents is None) != (cmd.opening_balance_on is None):
            raise DomainError("OPENING_BALANCE_INCOMPLETE")
        if cmd.opening_balance_cents is not None and cmd.kind is AccountKind.CREDIT_CARD:
            raise DomainError("BALANCE_NOT_FOR_CARDS")
        account = Account(
            id=new_id(),
            kind=cmd.kind,
            institution_id=cmd.institution_id,
            nickname=_name(cmd.nickname),
            color=normalize_color(cmd.color),
            closing_days_before_due=cmd.closing_days_before_due,
            due_day=cmd.due_day,
            credit_limit_cents=cmd.credit_limit_cents,
            tracking=InvestmentTracking.ACCOUNT if investment else None,
            asset_class=(cmd.asset_class or AssetClass.OTHER) if investment else None,
            is_emergency_fund=cmd.is_emergency_fund,
        )
        with self._uow as uow:
            found(uow.institutions.get(cmd.institution_id), "institution")
            uow.accounts.add(account)
            if cmd.opening_balance_cents is not None and cmd.opening_balance_on is not None:
                uow.anchors.upsert(
                    BalanceAnchor(
                        id=new_id(),
                        account_id=account.id,
                        on_date=cmd.opening_balance_on,
                        balance_cents=cmd.opening_balance_cents,
                    )
                )
            uow.commit()
        return account


class SetInvestmentSettings:
    """Asset class and emergency-fund flag of an investment account (9.6)."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(
        self,
        account_id: str,
        asset_class: AssetClass,
        is_emergency_fund: bool,
        tracking: InvestmentTracking | None = None,
        force_cleanup: bool = False,
    ) -> Account:
        """``tracking`` switches the level (9.6).

        Going to whole-account control while notes are active is refused (``TRACKING_HAS_HOLDINGS``)
        unless ``force_cleanup``: the notes are then archived (status redeemed, nothing deleted, no
        movement created). Going to notes while whole-account valuations exist is refused
        (``TRACKING_HAS_VALUATIONS``) unless ``force_cleanup``: they stay as history and stop
        counting. Transfers never block a switch: they are capital flows at either level.
        """
        with self._uow as uow:
            account = found(uow.accounts.get(account_id), "account")
            if account.kind is not AccountKind.INVESTMENT:
                raise DomainError("INVESTMENT_REQUIRED")
            new_tracking = tracking or account.tracking
            if new_tracking is not account.tracking:
                if account.tracking is InvestmentTracking.HOLDINGS:
                    active = [
                        h
                        for h in uow.holdings.list_for_account(account.id)
                        if h.status is HoldingStatus.ACTIVE
                    ]
                    if active and not force_cleanup:
                        raise DomainError("TRACKING_HAS_HOLDINGS", count=len(active))
                    for holding in active:
                        uow.holdings.update(replace(holding, status=HoldingStatus.REDEEMED))
                else:
                    valuations = uow.anchors.list_for_account(account.id)
                    if valuations and not force_cleanup:
                        raise DomainError("TRACKING_HAS_VALUATIONS", count=len(valuations))
            account = replace(
                account,
                asset_class=asset_class,
                is_emergency_fund=is_emergency_fund,
                tracking=new_tracking,
            )
            uow.accounts.update(account)
            uow.commit()
        return account


class SetAccountActive:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, account_id: str, is_active: bool) -> Account:
        with self._uow as uow:
            account = replace(found(uow.accounts.get(account_id), "account"), is_active=is_active)
            uow.accounts.update(account)
            uow.commit()
        return account


@dataclass(frozen=True)
class CreateCategoryCommand:
    name: str
    group: CategoryGroup
    kind: CategoryKind
    slug: str | None = None
    monthly_budget_cents: int | None = None
    color: str | None = None
    is_neutral: bool = False  # pass-through (reimbursements, third parties): see 9.14


class CreateCategory:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, cmd: CreateCategoryCommand) -> Category:
        validate_group_kind(cmd.group, cmd.kind)
        if cmd.monthly_budget_cents is not None and cmd.monthly_budget_cents <= 0:
            raise DomainError("AMOUNT_NOT_POSITIVE")
        name = _name(cmd.name)
        category = Category(
            id=new_id(),
            slug=_slug(cmd.slug, name),
            name=name,
            group=cmd.group,
            kind=cmd.kind,
            monthly_budget_cents=cmd.monthly_budget_cents,
            color=normalize_color(cmd.color),
            is_neutral=cmd.is_neutral,
        )
        if category.is_neutral and category.kind is CategoryKind.NEUTRAL:
            raise DomainError("NEUTRAL_NEEDS_EXPENSE_OR_INCOME")  # movement categories already are
        with self._uow as uow:
            if uow.categories.get_by_slug(category.slug) is not None:
                raise DomainError("DUPLICATE_SLUG", slug=category.slug)
            uow.categories.add(category)
            uow.commit()
        return category


class RenameInstitution:
    """Change an institution's display name; its slug (the stable key, rule 7) never changes.

    The name is trimmed and cannot be empty (``INSTITUTION_NAME_REQUIRED``) or repeat another
    institution's, ignoring case and accents (``DUPLICATE_INSTITUTION_NAME``). Accounts and holdings
    point at the institution by id, so every screen shows the new name at once.
    """

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, institution_id: str, new_name: str) -> Institution:
        name = clean_text(new_name)
        if not name:
            raise DomainError("INSTITUTION_NAME_REQUIRED")
        key = normalize_search(name)
        with self._uow as uow:
            institution = found(uow.institutions.get(institution_id), "institution")
            if any(
                i.id != institution.id and normalize_search(i.name) == key
                for i in uow.institutions.list_all()
            ):
                raise DomainError("DUPLICATE_INSTITUTION_NAME")
            updated = replace(institution, name=name)
            uow.institutions.update(updated)
            uow.commit()
        return updated


class RenameAccount:
    """Change an account's name, whatever its kind (checking, investment or card).

    Trimmed, never empty (``ACCOUNT_NAME_REQUIRED``) and unique among accounts ignoring case and
    accents (``DUPLICATE_ACCOUNT_NAME``). Nothing else about the account moves: entries, balances,
    valuations and holdings reference it by id.
    """

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, account_id: str, new_name: str) -> Account:
        name = clean_text(new_name)
        if not name:
            raise DomainError("ACCOUNT_NAME_REQUIRED")
        key = normalize_search(name)
        with self._uow as uow:
            account = found(uow.accounts.get(account_id), "account")
            if any(
                a.id != account.id and normalize_search(a.nickname) == key
                for a in uow.accounts.list_all()
            ):
                raise DomainError("DUPLICATE_ACCOUNT_NAME")
            updated = replace(account, nickname=name)
            uow.accounts.update(updated)
            uow.commit()
        return updated


class SetCategoryGroup:
    """Move a category to another group (essential, non essential, charges, review, income...).

    The group must agree with the category's kind (``validate_group_kind``: an expense category
    takes an expense group, an income one the income group): the rule the database also enforces.
    Entries, budgets and the slug are untouched; only the group totals follow.
    """

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, category_id: str, group: CategoryGroup) -> Category:
        with self._uow as uow:
            category = found(uow.categories.get(category_id), "category")
            validate_group_kind(group, category.kind)
            updated = replace(category, group=group)
            uow.categories.update(updated)
            uow.commit()
        return updated


class SetCategoryNeutral:
    """Mark a category as pass-through (or take the mark off). Entries keep their category and the
    bank balances never change; only the spending, income and budget totals do (9.14)."""

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, category_id: str, is_neutral: bool) -> Category:
        with self._uow as uow:
            category = found(uow.categories.get(category_id), "category")
            if is_neutral and category.kind is CategoryKind.NEUTRAL:
                raise DomainError("NEUTRAL_NEEDS_EXPENSE_OR_INCOME")
            updated = replace(category, is_neutral=is_neutral)
            uow.categories.update(updated)
            uow.commit()
        return updated


# categories the code itself files entries under (fallbacks, transfers, refunds, distributions)
PROTECTED_CATEGORY_SLUGS = frozenset(
    {"transfer", "refund", "uncategorized", "other_income", "investment_income"}
)
_FALLBACK_SLUG = {
    TransactionKind.EXPENSE: "uncategorized",
    TransactionKind.INCOME: "other_income",
    TransactionKind.REFUND: "refund",
    TransactionKind.TRANSFER: "transfer",
}


@dataclass(frozen=True)
class CategoryUsage:
    """What still points at a category: entries, items of itemized expenses and plans."""

    entries: int
    items: int
    plans: int

    @property
    def total(self) -> int:
        return self.entries + self.items + self.plans


class GetCategoryUsage:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, category_id: str) -> CategoryUsage:
        with self._uow as uow:
            found(uow.categories.get(category_id), "category")
            return _usage(uow, category_id)


def _usage(uow: Work, category_id: str) -> CategoryUsage:
    return CategoryUsage(
        len(uow.transactions.list_by_category(category_id)),
        len(uow.transactions.splits_by_category(category_id)),
        sum(1 for p in uow.plans.list_all() if p.category_id == category_id),
    )


class DeleteCategory:
    """Delete a category without leaving anything pointing at it (all in one unit of work).

    Without a replacement, an unused category is simply removed; one in use is first "unassigned":
    every entry moves to the fallback of its kind (expense to "Não categorizado", income to "Outras
    receitas"), as do the items and installment plans (a category is never left NULL: an expense
    without one and without items would break the spending reports). With a replacement, everything
    moves there; it must accept every kind of entry it receives (``category_accepts``) and be an
    expense category for items and plans. The categories the code relies on cannot be deleted.
    Changing a category is metadata: entries on paid statements move too (amounts, dates and
    accounts never change). The category's own budget goal goes with it.
    """

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, category_id: str, replacement_category_id: str | None = None) -> int:
        """Returns how many entries, items and plans were moved."""
        if replacement_category_id is not None and replacement_category_id == category_id:
            raise DomainError("CATEGORY_REPLACEMENT_SAME")
        with self._uow as uow:
            category = found(uow.categories.get(category_id), "category")
            if category.slug in PROTECTED_CATEGORY_SLUGS:
                raise DomainError("CATEGORY_PROTECTED")
            replacement = (
                found(uow.categories.get(replacement_category_id), "category")
                if replacement_category_id
                else None
            )
            entries = uow.transactions.list_by_category(category_id)
            items = uow.transactions.splits_by_category(category_id)
            plans = [p for p in uow.plans.list_all() if p.category_id == category_id]
            fallback = {
                kind: found(uow.categories.get_by_slug(slug), "category").id
                for kind, slug in _FALLBACK_SLUG.items()
            }
            if replacement is not None and (
                any(
                    not category_accepts(t.kind, replacement.kind, replacement.is_neutral)
                    for t in entries
                )
                or ((items or plans) and replacement.kind is not CategoryKind.EXPENSE)
            ):
                raise DomainError("REPLACEMENT_KIND_MISMATCH")
            for t in entries:
                target = replacement.id if replacement else fallback[t.kind]
                uow.transactions.update(replace(t, category_id=target))
            item_target = replacement.id if replacement else fallback[TransactionKind.EXPENSE]
            for parent_id in {s.transaction_id for s in items}:
                kept = uow.transactions.splits_for([parent_id])[parent_id]
                uow.transactions.set_splits(
                    parent_id,
                    [
                        replace(s, category_id=item_target) if s.category_id == category_id else s
                        for s in kept
                    ],
                )
            for plan in plans:
                uow.plans.update(replace(plan, category_id=item_target))
            uow.categories.delete(category_id)
            uow.commit()
        return len(entries) + len(items) + len(plans)


class RenameCategory:
    """Change a category's display name; the slug (its stable key) never changes (rule 7).

    Names are unique across all categories, ignoring case and accents.
    """

    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def execute(self, category_id: str, new_name: str) -> Category:
        name = _name(new_name)
        key = normalize_search(name)
        with self._uow as uow:
            category = found(uow.categories.get(category_id), "category")
            if any(
                other.id != category.id and normalize_search(other.name) == key
                for other in uow.categories.list_all()
            ):
                raise DomainError("DUPLICATE_NAME")
            renamed = replace(category, name=name)
            uow.categories.update(renamed)
            uow.commit()
        return renamed


class AppearanceTarget(StrEnum):
    INSTITUTION = "institution"
    ACCOUNT = "account"
    CATEGORY = "category"


@dataclass(frozen=True)
class SetAppearanceCommand:
    """The full desired look: ``color=None`` clears the color; ``image`` replaces the image."""

    target: AppearanceTarget
    entity_id: str
    color: str | None = None
    image: bytes | None = None
    remove_image: bool = False


class SetAppearance:
    def __init__(self, uow: UnitOfWork, images: ImageStore) -> None:
        self._uow = uow
        self._images = images

    def execute(self, cmd: SetAppearanceCommand) -> None:
        color = normalize_color(cmd.color)
        if cmd.target is AppearanceTarget.CATEGORY and (cmd.image or cmd.remove_image):
            raise DomainError("IMAGE_NOT_SUPPORTED", target=cmd.target.value)
        with self._uow as uow:
            old_image_id, new_image_id = self._load_and_update(uow, cmd, color)
            uow.commit()
        if old_image_id and old_image_id != new_image_id:
            self._images.delete(old_image_id)

    def _load_and_update(
        self, uow: Work, cmd: SetAppearanceCommand, color: str | None
    ) -> tuple[str | None, str | None]:
        match cmd.target:
            case AppearanceTarget.CATEGORY:
                category = found(uow.categories.get(cmd.entity_id), "category")
                uow.categories.update(replace(category, color=color))
                return None, None
            case AppearanceTarget.INSTITUTION:
                institution = found(uow.institutions.get(cmd.entity_id), "institution")
                image_id = self._next_image_id(institution.image_id, cmd)
                uow.institutions.update(replace(institution, color=color, image_id=image_id))
                return institution.image_id, image_id
            case AppearanceTarget.ACCOUNT:
                account = found(uow.accounts.get(cmd.entity_id), "account")
                image_id = self._next_image_id(account.image_id, cmd)
                uow.accounts.update(replace(account, color=color, image_id=image_id))
                return account.image_id, image_id

    def _next_image_id(self, current: str | None, cmd: SetAppearanceCommand) -> str | None:
        if cmd.image is not None:
            return self._images.save(cmd.image)
        return None if cmd.remove_image else current
