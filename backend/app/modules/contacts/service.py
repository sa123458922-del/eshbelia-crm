"""Contacts: create with duplicate detection, edit, phones, shared numbers, merge, search.

Duplicate phones are a soft stop (PLAN.md §2.3, change 7): creating a contact or adding a
number that another live contact uses returns 409 ``CONTACT_PHONE_EXISTS`` with the
matches, and the caller chooses to attach to the existing contact, merge, or flag the
number as shared (``share_reason``, needs ``contacts:share_phone``).
"""

from __future__ import annotations

import builtins
import re
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import Select, exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import Principal
from app.core.arabic import ar_normalize, like_pattern, normalize_digits
from app.core.clock import utcnow
from app.core.crypto import encrypt
from app.core.editing import apply_fields, check_version, soft_delete, updated_fields
from app.core.errors import Conflict, ErrorCode, NotFound, PermissionDenied, ValidationFailed
from app.core.pagination import Page, PageParams, Sorter, make_page, paginate_rows
from app.core.permissions import Permission
from app.core.phone import InvalidPhone, normalize_phone
from app.db.audit import record
from app.modules.activities.models import Activity
from app.modules.audit.models import AuditAction
from app.modules.contacts.models import Contact, ContactMerge, ContactPhone, PhoneKind
from app.modules.contacts.phones import (
    contact_count,
    lock_numbers,
    mark_shared,
    mark_unshared,
    phone_users,
)
from app.modules.contacts.schemas import (
    ContactCreate,
    ContactDetail,
    ContactFields,
    ContactLead,
    ContactListItem,
    ContactOut,
    ContactUpdate,
    DuplicateMatch,
    MatchLead,
    MergeRequest,
    MergeResult,
    PhoneAdd,
    PhoneCheck,
    PhoneNumberOut,
    PhoneOut,
    PhoneUpdate,
)
from app.modules.inventory.models import Project
from app.modules.leads.models import CLOSED_STAGES, Lead
from app.modules.leads.scope import contact_clause, lead_clause, scoped
from app.modules.users.models import User

NATIONAL_ID_PURPOSE = "contacts.national_id"
MAX_PHONES = 5
# Fields copied from a merged-away contact when the survivor has none.
MERGE_FILL_FIELDS = (
    "full_name_ar",
    "full_name_en",
    "email",
    "national_id_enc",
    "national_id_last4",
    "city",
    "occupation",
    "notes",
)
SNAPSHOT_FIELDS = (*MERGE_FILL_FIELDS, "nationality", "preferred_language", "created_at")

CONTACT_SORTER = Sorter(
    {
        "created_at": Contact.created_at,
        "full_name_ar": Contact.full_name_ar,
        "full_name_en": Contact.full_name_en,
        "city": Contact.city,
    },
    default="-created_at",
    tiebreaker=Contact.id,
)

_DIGITS = re.compile(r"\d")


@dataclass(frozen=True, slots=True)
class NewPhone:
    e164: str
    raw: str | None
    kind: PhoneKind
    is_primary: bool


def _phone_exists(matches: builtins.list[DuplicateMatch]) -> Conflict:
    return Conflict(
        "This phone number already belongs to another contact",
        code=ErrorCode.CONTACT_PHONE_EXISTS,
        extra={"matches": [m.model_dump(mode="json") for m in matches]},
    )


def _not_found() -> NotFound:
    return NotFound("Contact not found", code=ErrorCode.CONTACT_NOT_FOUND)


def _primary_phone() -> Any:
    """Correlated subquery: the contact's primary (else oldest) live number."""
    return (
        select(ContactPhone.phone_e164)
        .where(ContactPhone.contact_id == Contact.id, ContactPhone.deleted_at.is_(None))
        .order_by(ContactPhone.is_primary.desc(), ContactPhone.created_at)
        .limit(1)
        .correlate(Contact)
        .scalar_subquery()
    )


def phone_search_digits(term: str) -> str | None:
    """Digits to look for in E.164 numbers, or None if ``term`` isn't a phone fragment.

    ``01012345678`` / ``+20 10…`` → the national significant number ``1012345678``;
    a fragment like ``2345 678`` → ``2345678``.
    """
    digits = "".join(_DIGITS.findall(normalize_digits(term)))
    if len(digits) < 4 or len(digits) < len(term.replace(" ", "").replace("-", "")) - 1:
        return None
    try:
        return normalize_phone(term)[3:]  # drop "+20"
    except InvalidPhone:
        return digits.lstrip("0") or digits


def contact_search(stmt: Select[Any], q: str | None) -> Select[Any]:
    """Arabic-aware name/email search, or a phone fragment search."""
    if not q or not q.strip():
        return stmt
    digits = phone_search_digits(q)
    if digits is not None:
        return stmt.where(
            exists(
                select(ContactPhone.id).where(
                    ContactPhone.contact_id == Contact.id,
                    ContactPhone.deleted_at.is_(None),
                    ContactPhone.phone_e164.like(like_pattern(digits), "\\"),
                )
            )
        )
    for word in ar_normalize(q).split():
        stmt = stmt.where(Contact.search_text.like(like_pattern(word), "\\"))
    return stmt


class ContactService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ---------------- reading ----------------

    async def _get(self, contact_id: uuid.UUID, *, lock: bool = False) -> Contact:
        stmt = select(Contact).where(Contact.id == contact_id)
        if lock:
            stmt = stmt.with_for_update()
        contact = await self.session.scalar(stmt.execution_options(populate_existing=lock))
        if contact is None:
            raise _not_found()
        return contact

    async def visible(
        self, principal: Principal, contact_id: uuid.UUID, *, lock: bool = False
    ) -> Contact:
        """The contact if it exists and the caller may see it (404 otherwise)."""
        clause = contact_clause(principal)
        if clause is not None:
            allowed = await self.session.scalar(
                select(Contact.id).where(Contact.id == contact_id, clause)
            )
            if allowed is None:
                raise _not_found()
        return await self._get(contact_id, lock=lock)

    async def _phones(self, contact_id: uuid.UUID) -> builtins.list[ContactPhone]:
        rows = await self.session.scalars(
            select(ContactPhone)
            .where(ContactPhone.contact_id == contact_id)
            .order_by(ContactPhone.is_primary.desc(), ContactPhone.created_at)
            .execution_options(populate_existing=True)
        )
        return list(rows)

    async def out(self, contact: Contact) -> ContactOut:
        phones = await self._phones(contact.id)
        data = {
            name: getattr(contact, name) for name in ContactOut.model_fields if name != "phones"
        }
        return ContactOut.model_validate(
            {**data, "phones": [PhoneOut.model_validate(p) for p in phones]}
        )

    async def detail(self, principal: Principal, contact_id: uuid.UUID) -> ContactDetail:
        contact = await self.visible(principal, contact_id)
        base = await self.out(contact)
        assignee = aliased(User)
        stmt = (
            select(Lead, Project.name_ar, Project.name_en, assignee.full_name_ar)
            .outerjoin(Project, Project.id == Lead.interest_project_id)
            .outerjoin(assignee, assignee.id == Lead.assigned_to_id)
            .where(Lead.contact_id == contact.id)
            .order_by(Lead.created_at.desc())
        )
        all_count = await self.session.scalar(
            select(func.count(Lead.id)).where(Lead.contact_id == contact.id)
        )
        rows = (await self.session.execute(scoped(stmt, lead_clause(principal)))).all()
        leads = [
            ContactLead(
                id=lead.id,
                source=lead.source,
                stage=lead.stage,
                temperature=lead.temperature,
                score=lead.score,
                project_name_ar=name_ar,
                project_name_en=name_en,
                assigned_to_name=assignee_name,
                budget_max=lead.budget_max,
                created_at=lead.created_at,
            )
            for lead, name_ar, name_en, assignee_name in rows
        ]
        creator = (
            await self.session.scalar(
                select(User.full_name_ar).where(User.id == contact.created_by_id)
            )
            if contact.created_by_id
            else None
        )
        return ContactDetail(
            **base.model_dump(),
            created_by_name=creator,
            leads=leads,
            hidden_lead_count=int(all_count or 0) - len(leads),
        )

    async def list(
        self,
        principal: Principal,
        params: PageParams,
        sort: str | None,
        *,
        q: str | None = None,
        needs_review: bool | None = None,
    ) -> Page[ContactListItem]:
        leads_scope = lead_clause(principal)
        lead_filter = [Lead.contact_id == Contact.id, Lead.deleted_at.is_(None)]
        if leads_scope is not None:
            lead_filter.append(leads_scope)
        lead_count = (
            select(func.count(Lead.id)).where(*lead_filter).correlate(Contact).scalar_subquery()
        )
        open_count = (
            select(func.count(Lead.id))
            .where(*lead_filter, Lead.stage.not_in(CLOSED_STAGES))
            .correlate(Contact)
            .scalar_subquery()
        )
        stmt = cast(
            Select[Any],
            select(Contact, _primary_phone().label("primary_phone"), lead_count, open_count),
        )
        stmt = scoped(stmt, contact_clause(principal))
        stmt = contact_search(stmt, q)
        if needs_review is not None:
            stmt = stmt.where(Contact.needs_review.is_(needs_review))
        rows, total = await paginate_rows(self.session, stmt, params, CONTACT_SORTER.parse(sort))
        items = [
            ContactListItem(
                id=c.id,
                full_name_ar=c.full_name_ar,
                full_name_en=c.full_name_en,
                email=c.email,
                city=c.city,
                primary_phone=phone,
                lead_count=leads or 0,
                open_lead_count=open_ or 0,
                needs_review=c.needs_review,
                created_at=c.created_at,
            )
            for c, phone, leads, open_ in rows
        ]
        return make_page(items, total, params)

    # ---------------- duplicates ----------------

    async def describe(
        self, principal: Principal, rows: Sequence[ContactPhone]
    ) -> builtins.list[DuplicateMatch]:
        """Explain who uses these numbers, hiding contacts outside the caller's scope."""
        ids = {row.contact_id for row in rows}
        if not ids:
            return []
        clause = contact_clause(principal)
        visible_stmt = select(Contact.id).where(Contact.id.in_(ids))
        visible = set(await self.session.scalars(scoped(visible_stmt, clause)))
        contacts = {
            c.id: c for c in await self.session.scalars(select(Contact).where(Contact.id.in_(ids)))
        }

        # Whose client is it: the agent on the newest open lead, else whoever created it.
        owner: dict[uuid.UUID, str] = {}
        owner_rows = await self.session.execute(
            select(Lead.contact_id, User.full_name_ar)
            .join(User, User.id == Lead.assigned_to_id)
            .where(Lead.contact_id.in_(ids), Lead.stage.not_in(CLOSED_STAGES))
            .order_by(Lead.created_at.desc())
        )
        for contact_id, name in owner_rows:
            owner.setdefault(contact_id, name)
        creators = await self.session.execute(
            select(Contact.id, User.full_name_ar)
            .join(User, User.id == Contact.created_by_id)
            .where(Contact.id.in_(ids))
        )
        for contact_id, name in creators:
            owner.setdefault(contact_id, name)

        open_leads: dict[uuid.UUID, list[MatchLead]] = defaultdict(list)
        if visible:
            lead_stmt = (
                select(Lead.id, Lead.contact_id, Lead.stage, Project.name_ar)
                .outerjoin(Project, Project.id == Lead.interest_project_id)
                .where(Lead.contact_id.in_(visible), Lead.stage.not_in(CLOSED_STAGES))
                .order_by(Lead.created_at.desc())
            )
            for lead_id, contact_id, stage, project in await self.session.execute(
                scoped(lead_stmt, lead_clause(principal))
            ):
                open_leads[contact_id].append(
                    MatchLead(id=lead_id, stage=stage, project_name=project)
                )

        matches = []
        for row in rows:
            contact = contacts.get(row.contact_id)
            if contact is None:
                continue
            seen = row.contact_id in visible
            matches.append(
                DuplicateMatch(
                    phone_e164=row.phone_e164,
                    is_shared=row.is_shared,
                    visible=seen,
                    contact_id=contact.id if seen else None,
                    full_name_ar=contact.full_name_ar if seen else None,
                    full_name_en=contact.full_name_en if seen else None,
                    owner_name=owner.get(contact.id),
                    open_leads=open_leads.get(contact.id, []),
                )
            )
        return matches

    async def check_phone(self, principal: Principal, raw: str) -> PhoneCheck:
        try:
            number = normalize_phone(raw)
        except InvalidPhone as exc:
            raise ValidationFailed(
                "Invalid phone number", code=ErrorCode.PHONE_INVALID, extra={"field": "phone"}
            ) from exc
        rows = await phone_users(self.session, [number])
        return PhoneCheck(phone_e164=number, matches=await self.describe(principal, rows))

    # ---------------- creating ----------------

    def _set_national_id(self, contact: Contact, national_id: str | None) -> None:
        contact.national_id_enc = (
            encrypt(national_id, purpose=NATIONAL_ID_PURPOSE) if national_id else None
        )
        contact.national_id_last4 = national_id[-4:] if national_id else None

    async def insert(
        self,
        fields: ContactFields,
        phones: Sequence[NewPhone],
        *,
        needs_review: bool = False,
    ) -> Contact:
        """Insert a contact and its numbers. The caller has locked the numbers and decided
        that every one of them may be used (free, or flagged shared and flushed)."""
        registry = await lock_numbers(self.session, [p.e164 for p in phones])
        contact = Contact(
            **fields.model_dump(include=set(ContactFields.model_fields) - {"national_id"}),
            needs_review=needs_review,
        )
        self._set_national_id(contact, fields.national_id)
        self.session.add(contact)
        await self.session.flush()
        has_primary = any(p.is_primary for p in phones)
        for index, phone in enumerate(phones):
            self.session.add(
                ContactPhone(
                    contact_id=contact.id,
                    phone_e164=phone.e164,
                    is_shared=registry[phone.e164].is_shared,
                    raw_input=phone.raw,
                    kind=phone.kind,
                    is_primary=phone.is_primary or (not has_primary and index == 0),
                )
            )
        await self.session.flush()
        return contact

    async def _share_or_refuse(
        self,
        principal: Principal,
        users: builtins.list[ContactPhone],
        share_reason: str | None,
    ) -> None:
        """Numbers already in use: flag them shared if asked (and allowed), else 409."""
        if not users:
            return
        unshared = [row for row in users if not row.is_shared]
        if not unshared:
            return  # every match is already a shared number
        if share_reason is None:
            raise _phone_exists(await self.describe(principal, users))
        if not principal.can(Permission.CONTACTS_SHARE_PHONE):
            raise PermissionDenied(
                "Only a sales manager can mark a number as shared",
                extra={"required": [Permission.CONTACTS_SHARE_PHONE.value]},
            )
        registry = await lock_numbers(self.session, [row.phone_e164 for row in unshared])
        for number in registry.values():
            mark_shared(self.session, number, share_reason, principal.id)
        await self.session.flush()

    async def create(self, principal: Principal, data: ContactCreate) -> Contact:
        numbers = [p.e164 for p in data.phones]
        await lock_numbers(self.session, numbers)
        users = await phone_users(self.session, numbers)
        await self._share_or_refuse(principal, users, data.share_reason)
        return await self.insert(
            data,
            [NewPhone(p.e164, p.phone, p.kind, p.is_primary) for p in data.phones],
        )

    # ---------------- editing ----------------

    async def update(
        self, principal: Principal, contact_id: uuid.UUID, data: ContactUpdate
    ) -> Contact:
        contact = await self.visible(principal, contact_id, lock=True)
        check_version(contact.version, data.version)
        fields = updated_fields(
            data, required=("nationality", "preferred_language", "needs_review")
        )
        if "national_id" in fields:
            self._set_national_id(contact, data.national_id)
        apply_fields(contact, data, fields - {"national_id"})
        if not (contact.full_name_ar or contact.full_name_en):
            raise ValidationFailed(
                "Give the contact's name in Arabic or English", extra={"field": "full_name_ar"}
            )
        await self.session.flush()
        return contact

    async def delete(self, principal: Principal, contact_id: uuid.UUID) -> None:
        contact = await self.visible(principal, contact_id, lock=True)
        leads = await self.session.scalar(
            select(func.count(Lead.id)).where(Lead.contact_id == contact.id)
        )
        if leads:
            raise Conflict(
                "This contact has leads; merge it into another contact instead",
                code=ErrorCode.CONTACT_HAS_LEADS,
                extra={"lead_count": leads},
            )
        for phone in await self._phones(contact.id):
            soft_delete(phone, principal.id)
        soft_delete(contact, principal.id)
        await self.session.flush()

    # ---------------- phones ----------------

    async def _phone(self, contact: Contact, phone_id: uuid.UUID) -> ContactPhone:
        for phone in await self._phones(contact.id):
            if phone.id == phone_id:
                return phone
        raise NotFound("Phone number not found", code=ErrorCode.PHONE_NOT_FOUND)

    async def _clear_primary(self, contact_id: uuid.UUID) -> None:
        await self.session.execute(
            update(ContactPhone)
            .where(
                ContactPhone.contact_id == contact_id,
                ContactPhone.is_primary.is_(True),
                ContactPhone.deleted_at.is_(None),
            )
            .values(is_primary=False)
            .execution_options(synchronize_session="fetch")
        )

    async def add_phone(
        self, principal: Principal, contact_id: uuid.UUID, data: PhoneAdd
    ) -> ContactPhone:
        contact = await self.visible(principal, contact_id, lock=True)
        number = data.e164
        current = await self._phones(contact.id)
        if any(p.phone_e164 == number for p in current):
            raise Conflict("This contact already has this number", code=ErrorCode.PHONE_DUPLICATED)
        if len(current) >= MAX_PHONES:
            raise ValidationFailed(
                f"A contact can have at most {MAX_PHONES} numbers", extra={"field": "phone"}
            )
        await lock_numbers(self.session, [number])
        users = await phone_users(self.session, [number], exclude_contact_id=contact.id)
        await self._share_or_refuse(principal, users, data.share_reason)
        registry = await lock_numbers(self.session, [number])
        make_primary = data.is_primary or not current
        if make_primary:
            await self._clear_primary(contact.id)
        phone = ContactPhone(
            contact_id=contact.id,
            phone_e164=number,
            is_shared=registry[number].is_shared,
            raw_input=data.phone,
            kind=data.kind,
            is_primary=make_primary,
        )
        self.session.add(phone)
        await self.session.flush()
        return phone

    async def update_phone(
        self,
        principal: Principal,
        contact_id: uuid.UUID,
        phone_id: uuid.UUID,
        data: PhoneUpdate,
    ) -> ContactPhone:
        contact = await self.visible(principal, contact_id, lock=True)
        phone = await self._phone(contact, phone_id)
        if data.kind is not None:
            phone.kind = data.kind
        if data.is_primary and not phone.is_primary:
            await self._clear_primary(contact.id)
            phone.is_primary = True
        await self.session.flush()
        return phone

    async def remove_phone(
        self, principal: Principal, contact_id: uuid.UUID, phone_id: uuid.UUID
    ) -> None:
        contact = await self.visible(principal, contact_id, lock=True)
        phones = await self._phones(contact.id)
        phone = await self._phone(contact, phone_id)
        if len(phones) == 1:
            raise Conflict("A contact needs at least one number", code=ErrorCode.LAST_PHONE)
        was_primary = phone.is_primary
        phone.is_primary = False
        soft_delete(phone, principal.id)
        await self.session.flush()
        if was_primary:
            remaining = [p for p in phones if p.id != phone.id]
            remaining[0].is_primary = True
            await self.session.flush()

    # ---------------- shared numbers ----------------

    async def _number_out(self, number: str) -> PhoneNumberOut:
        registry = await lock_numbers(self.session, [number])
        row = registry[number]
        return PhoneNumberOut(
            phone_e164=row.phone_e164,
            is_shared=row.is_shared,
            shared_reason=row.shared_reason,
            shared_at=row.shared_at,
            contact_count=await contact_count(self.session, number),
        )

    async def share(self, principal: Principal, raw: str, reason: str) -> PhoneNumberOut:
        number = normalize_phone(raw)
        registry = await lock_numbers(self.session, [number])
        mark_shared(self.session, registry[number], reason, principal.id)
        await self.session.flush()
        return await self._number_out(number)

    async def unshare(self, principal: Principal, raw: str) -> PhoneNumberOut:
        number = normalize_phone(raw)
        registry = await lock_numbers(self.session, [number])
        users = await contact_count(self.session, number)
        if users > 1:
            raise Conflict(
                "Several contacts still use this number; merge them or remove it first",
                code=ErrorCode.PHONE_SHARED_IN_USE,
                extra={"contact_count": users},
            )
        mark_unshared(self.session, registry[number])
        await self.session.flush()
        return await self._number_out(number)

    # ---------------- merge ----------------

    async def merge(
        self, principal: Principal, target_id: uuid.UUID, data: MergeRequest
    ) -> MergeResult:
        if data.source_contact_id == target_id:
            raise ValidationFailed(
                "Choose two different contacts", code=ErrorCode.CONTACT_MERGE_SELF
            )
        # Lock in id order so two opposite merges can't deadlock.
        first, second = sorted([target_id, data.source_contact_id])
        locked = {
            first: await self.visible(principal, first, lock=True),
            second: await self.visible(principal, second, lock=True),
        }
        target, source = locked[target_id], locked[data.source_contact_id]
        check_version(target.version, data.target_version)
        check_version(source.version, data.source_version)

        snapshot = {name: getattr(source, name) for name in SNAPSHOT_FIELDS}
        snapshot["created_at"] = source.created_at.isoformat()
        source_phones = await self._phones(source.id)
        snapshot["phones"] = [p.phone_e164 for p in source_phones]

        moved: dict[str, int] = {"phones": 0}
        target_numbers = {p.phone_e164 for p in await self._phones(target.id)}
        for phone in source_phones:
            if phone.phone_e164 in target_numbers:
                soft_delete(phone, principal.id)
            else:
                phone.contact_id = target.id
                phone.is_primary = False
                moved["phones"] += 1
        filled = [
            name
            for name in MERGE_FILL_FIELDS
            if getattr(target, name) is None and getattr(source, name) is not None
        ]
        for name in filled:
            setattr(target, name, getattr(source, name))
        # Merging a "needs review" duplicate into the right person *is* the review, so its
        # flag is not carried over; the target keeps its own.
        await self.session.flush()

        moved_leads = await self.session.scalars(
            update(Lead)
            .where(Lead.contact_id == source.id)
            .values(contact_id=target.id)
            .returning(Lead.id)
            .execution_options(synchronize_session="fetch")
        )
        moved["leads"] = len(list(moved_leads))
        referrals = await self.session.execute(
            update(Lead)
            .where(Lead.referred_by_contact_id == source.id)
            .values(referred_by_contact_id=target.id)
            .execution_options(synchronize_session="fetch")
        )
        moved["referrals"] = int(getattr(referrals, "rowcount", 0) or 0)
        activities = await self.session.execute(
            update(Activity)
            .where(Activity.contact_id == source.id)
            .values(contact_id=target.id)
            .execution_options(synchronize_session="fetch")
        )
        moved["activities"] = int(getattr(activities, "rowcount", 0) or 0)

        source.merged_into_id = target.id
        soft_delete(source, principal.id)
        self.session.add(
            ContactMerge(
                source_contact_id=source.id,
                target_contact_id=target.id,
                source_snapshot={k: v for k, v in snapshot.items() if k != "national_id_enc"},
                moved_counts=moved,
                merged_by_id=principal.id,
                merged_at=utcnow(),
            )
        )
        record(
            self.session,
            AuditAction.STATE_CHANGE,
            "contacts",
            target.id,
            after={"merged_from": str(source.id), "moved": moved, "filled": filled},
        )
        await self.session.flush()
        return MergeResult(contact=await self.out(target), moved=moved)
