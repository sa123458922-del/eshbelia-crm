"""Public lead capture: website forms, ad integrations, the WhatsApp bot (PLAN.md §2.3).

There is no person to ask, so the rules decide:
- the same ``(source, external_ref)`` again → nothing changes ("duplicate")
- the phone matches one contact → the lead goes on that contact; blank fields are filled
- the phone is a shared number used by several contacts → a new contact, flagged for review
- that contact already has an open lead for the same project → a *re-inquiry* on it: the
  count and score go up and its owner is told ("reinquiry")

Every submission is kept as an ``inquiry`` activity on the lead (message, UTM, form meta),
so it shows on the lead's timeline next to calls and visits.
- otherwise a new lead, routed and handed out like any other ("created")

The phone number's registry row is locked first, so two submissions from the same person
arriving together are handled one after the other.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.notify import Notice, get_notifier
from app.core.phone import is_egyptian_mobile, normalize_phone
from app.modules.activities.models import Activity, ActivityType, Direction
from app.modules.contacts.models import Contact, PhoneKind
from app.modules.contacts.phones import lock_numbers, phone_users
from app.modules.contacts.schemas import ContactFields
from app.modules.contacts.service import NewPhone
from app.modules.integrations.models import ApiClient
from app.modules.inventory.models import Project
from app.modules.leads.models import Lead, LeadSource, LeadStage
from app.modules.leads.schemas import CaptureResult, LeadCapture
from app.modules.leads.service import LeadService
from app.modules.pipeline.stages import record_creation

_ARABIC = re.compile("[؀-ۿ]")


def _inquiry(data: LeadCapture, source: LeadSource, project: Project | None) -> Activity:
    meta: dict[str, Any] = {"source": source.value}
    if data.utm:
        meta["utm"] = data.utm.model_dump(exclude_none=True)
    if data.meta:
        meta["meta"] = data.meta
    if data.project_code and project is None:
        meta["unknown_project_code"] = data.project_code
    return Activity(
        type=ActivityType.INQUIRY,
        direction=Direction.INBOUND,
        body=data.message,
        occurred_at=utcnow(),
        meta=meta,
    )


class CaptureService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.leads = LeadService(session)

    async def _project(self, code: str | None) -> Project | None:
        if not code:
            return None
        project: Project | None = await self.session.scalar(
            select(Project).where(Project.code == code.strip().upper())
        )
        return project

    async def _contact(self, data: LeadCapture, number: str, source: LeadSource) -> Contact:
        users = await phone_users(self.session, [number])
        contact_ids = list(dict.fromkeys(row.contact_id for row in users))
        if len(contact_ids) == 1:
            contact = await self.session.scalar(
                select(Contact).where(Contact.id == contact_ids[0]).with_for_update()
            )
            if contact is not None:
                self._fill_blanks(contact, data)
                return contact
        is_arabic = _ARABIC.search(data.name) is not None
        fields = ContactFields(
            full_name_ar=data.name if is_arabic else None,
            full_name_en=None if is_arabic else data.name,
            email=data.email,
            preferred_language=data.preferred_language or ("ar" if is_arabic else "en"),
        )
        # Egyptian landlines can't use WhatsApp; foreign numbers we can't tell, so "mobile".
        if number.startswith("+20") and not is_egyptian_mobile(number):
            kind = PhoneKind.LANDLINE
        else:
            kind = PhoneKind.WHATSAPP if source is LeadSource.WHATSAPP else PhoneKind.MOBILE
        return await self.leads.contacts.insert(
            fields,
            [NewPhone(number, data.phone, kind, True)],
            needs_review=len(contact_ids) > 1,
        )

    @staticmethod
    def _fill_blanks(contact: Contact, data: LeadCapture) -> None:
        if contact.email is None and data.email:
            contact.email = data.email
        if _ARABIC.search(data.name):
            contact.full_name_ar = contact.full_name_ar or data.name
        else:
            contact.full_name_en = contact.full_name_en or data.name

    async def capture(self, client: ApiClient, data: LeadCapture) -> CaptureResult:
        source = data.source or client.default_source
        number = normalize_phone(data.phone)
        await lock_numbers(self.session, [number])

        if data.external_ref:
            seen = await self.session.scalar(
                select(Lead.id).where(Lead.source == source, Lead.external_ref == data.external_ref)
            )
            if seen is not None:
                return CaptureResult(reference=seen, status="duplicate")

        project = await self._project(data.project_code)
        contact = await self._contact(data, number, source)
        inquiry = _inquiry(data, source, project)
        inquiry.contact_id = contact.id

        open_lead = await self.leads.open_lead(
            contact.id, project.id if project else None, lock=True
        )
        if open_lead is not None:
            return await self._reinquiry(open_lead, data, inquiry)

        team_id, assignee_id = await self.leads.route(project.id if project else None)
        now = utcnow()
        lead = Lead(
            contact_id=contact.id,
            source=source,
            source_meta={},
            external_ref=data.external_ref,
            api_client_id=client.id,
            team_id=team_id,
            assigned_to_id=assignee_id,
            assigned_at=now if assignee_id else None,
            stage=LeadStage.NEW,
            stage_changed_at=now,
            last_inquiry_at=now,
            inquiry_count=1,
            interest_project_id=project.id if project else None,
            interest_unit_types=list(dict.fromkeys(data.unit_types)),
            bedrooms_min=data.bedrooms_min,
            budget_min=data.budget_min,
            budget_max=data.budget_max,
            payment_method=data.payment_method,
            notes=data.message,
        )
        await self.leads.rescore(lead)  # before the INSERT: one audit row, not two
        self.session.add(lead)
        await self.session.flush()
        record_creation(self.session, lead, None)
        inquiry.lead_id = lead.id
        self.session.add(inquiry)
        await self.session.flush()
        return CaptureResult(reference=lead.id, status="created")

    async def _reinquiry(self, lead: Lead, data: LeadCapture, inquiry: Activity) -> CaptureResult:
        inquiry.lead_id = lead.id
        self.session.add(inquiry)
        lead.inquiry_count += 1
        lead.last_inquiry_at = utcnow()
        # New details fill gaps but never overwrite what an agent already recorded.
        if (
            lead.budget_max is None
            and data.budget_max is not None
            and (lead.budget_min is None or data.budget_max >= lead.budget_min)
        ):
            lead.budget_max = data.budget_max
        if lead.payment_method is None and data.payment_method is not None:
            lead.payment_method = data.payment_method
        if not lead.interest_unit_types and data.unit_types:
            lead.interest_unit_types = list(dict.fromkeys(data.unit_types))
        await self.leads.rescore(lead)
        await self.session.flush()
        await get_notifier().send(
            Notice(
                "lead.reinquiry",
                lead.assigned_to_id,
                {"lead_id": str(lead.id), "inquiry_count": lead.inquiry_count},
            )
        )
        return CaptureResult(reference=lead.id, status="reinquiry")
