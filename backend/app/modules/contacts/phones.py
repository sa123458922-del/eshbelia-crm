"""The phone number registry: locking numbers, finding who uses them, the shared flag.

Every write that attaches a number to a contact first *locks* its ``phone_numbers`` row
(inserting it if new). Two requests adding the same number therefore run one after the
other, and the second one sees the first one's contact instead of failing on the unique
index.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.db.audit import record
from app.modules.audit.models import AuditAction
from app.modules.contacts.models import Contact, ContactPhone, PhoneNumber


async def lock_numbers(session: AsyncSession, numbers: Iterable[str]) -> dict[str, PhoneNumber]:
    """Create missing registry rows and lock all of them (sorted: no deadlocks)."""
    wanted = sorted(set(numbers))
    if not wanted:
        return {}
    await session.execute(
        insert(PhoneNumber)
        .values([{"phone_e164": number} for number in wanted])
        .on_conflict_do_nothing()
    )
    rows = await session.scalars(
        select(PhoneNumber)
        .where(PhoneNumber.phone_e164.in_(wanted))
        .order_by(PhoneNumber.phone_e164)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return {row.phone_e164: row for row in rows}


async def phone_users(
    session: AsyncSession,
    numbers: Iterable[str],
    *,
    exclude_contact_id: uuid.UUID | None = None,
) -> list[ContactPhone]:
    """Live contact phones using any of ``numbers`` (on live contacts)."""
    wanted = list(set(numbers))
    if not wanted:
        return []
    stmt = (
        select(ContactPhone)
        .join(Contact, Contact.id == ContactPhone.contact_id)
        .where(ContactPhone.phone_e164.in_(wanted))
        .order_by(ContactPhone.created_at)
        .execution_options(populate_existing=True)
    )
    if exclude_contact_id is not None:
        stmt = stmt.where(ContactPhone.contact_id != exclude_contact_id)
    return list(await session.scalars(stmt))


async def contact_count(session: AsyncSession, number: str) -> int:
    count = await session.scalar(
        select(func.count(func.distinct(ContactPhone.contact_id)))
        .join(Contact, Contact.id == ContactPhone.contact_id)
        .where(ContactPhone.phone_e164 == number)
    )
    return int(count or 0)


def mark_shared(
    session: AsyncSession, number: PhoneNumber, reason: str, actor_id: uuid.UUID | None
) -> None:
    """Flag a number as shared. ON UPDATE CASCADE copies the flag onto contact_phones;
    flush before inserting rows that reference ``(number, true)``."""
    if number.is_shared:
        return
    number.is_shared = True
    number.shared_reason = reason
    number.shared_at = utcnow()
    number.shared_marked_by_id = actor_id
    record(
        session,
        AuditAction.STATE_CHANGE,
        "phone_numbers",
        None,
        before={"phone_e164": number.phone_e164, "is_shared": False},
        after={"phone_e164": number.phone_e164, "is_shared": True},
        reason=reason,
    )


def mark_unshared(session: AsyncSession, number: PhoneNumber) -> None:
    if not number.is_shared:
        return
    reason = number.shared_reason
    number.is_shared = False
    number.shared_reason = None
    number.shared_at = None
    number.shared_marked_by_id = None
    record(
        session,
        AuditAction.STATE_CHANGE,
        "phone_numbers",
        None,
        before={"phone_e164": number.phone_e164, "is_shared": True, "reason": reason},
        after={"phone_e164": number.phone_e164, "is_shared": False},
    )
