from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import Principal, SessionDep, require
from app.core.errors import Problem
from app.core.pagination import Page, PageParams, page_params
from app.core.permissions import Permission
from app.db.session import committed
from app.modules.contacts.schemas import (
    ContactCreate,
    ContactDetail,
    ContactListItem,
    ContactOut,
    ContactUpdate,
    MergeRequest,
    MergeResult,
    PhoneAdd,
    PhoneCheck,
    PhoneNumberOut,
    PhoneOut,
    PhoneShare,
    PhoneUnshare,
    PhoneUpdate,
)
from app.modules.contacts.service import ContactService

router = APIRouter(tags=["contacts"])

_ERRORS: dict[int | str, dict[str, object]] = {
    403: {"model": Problem},
    404: {"model": Problem},
    409: {"model": Problem, "description": "CONTACT_PHONE_EXISTS carries `matches`"},
}

CanRead = Annotated[Principal, Depends(require(Permission.CONTACTS_READ))]
CanManage = Annotated[Principal, Depends(require(Permission.CONTACTS_MANAGE))]
CanMerge = Annotated[
    Principal, Depends(require(Permission.CONTACTS_MANAGE, Permission.CONTACTS_MERGE))
]
CanShare = Annotated[Principal, Depends(require(Permission.CONTACTS_SHARE_PHONE))]
Pagination = Annotated[PageParams, Depends(page_params)]


def _service(session: SessionDep) -> ContactService:
    return ContactService(session)


Contacts = Annotated[ContactService, Depends(_service)]


@router.get("/contacts", response_model=Page[ContactListItem], responses=_ERRORS)
async def list_contacts(
    principal: CanRead,
    service: Contacts,
    pagination: Pagination,
    sort: Annotated[str | None, Query(description="e.g. -created_at, full_name_ar")] = None,
    q: Annotated[
        str | None, Query(max_length=100, description="Name, email or part of a phone number")
    ] = None,
    needs_review: bool | None = None,
) -> Page[ContactListItem]:
    return await service.list(principal, pagination, sort, q=q, needs_review=needs_review)


@router.get(
    "/contacts/phone-check",
    response_model=PhoneCheck,
    responses=_ERRORS,
    summary="Who already uses a phone number (for live duplicate warnings)",
)
async def check_phone(
    principal: CanRead,
    service: Contacts,
    phone: Annotated[str, Query(min_length=3, max_length=40)],
) -> PhoneCheck:
    return await service.check_phone(principal, phone)


@router.post("/contacts", response_model=ContactOut, status_code=201, responses=_ERRORS)
async def create_contact(
    body: ContactCreate, principal: CanManage, service: Contacts
) -> ContactOut:
    return await committed(
        service.session, await service.out(await service.create(principal, body))
    )


@router.get("/contacts/{contact_id}", response_model=ContactDetail, responses=_ERRORS)
async def get_contact(
    contact_id: uuid.UUID, principal: CanRead, service: Contacts
) -> ContactDetail:
    return await service.detail(principal, contact_id)


@router.patch("/contacts/{contact_id}", response_model=ContactOut, responses=_ERRORS)
async def update_contact(
    contact_id: uuid.UUID, body: ContactUpdate, principal: CanManage, service: Contacts
) -> ContactOut:
    return await committed(
        service.session, await service.out(await service.update(principal, contact_id, body))
    )


@router.delete(
    "/contacts/{contact_id}",
    responses=_ERRORS,
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_contact(contact_id: uuid.UUID, principal: CanManage, service: Contacts) -> None:
    await service.delete(principal, contact_id)
    await committed(service.session, None)


@router.post(
    "/contacts/{contact_id}/merge",
    response_model=MergeResult,
    responses=_ERRORS,
    summary="Merge another contact into this one",
    description="Phones, leads and referrals move here; empty fields are filled from the "
    "other contact, which is then removed. Recorded in contact_merges and the audit log.",
)
async def merge_contacts(
    contact_id: uuid.UUID, body: MergeRequest, principal: CanMerge, service: Contacts
) -> MergeResult:
    return await committed(service.session, await service.merge(principal, contact_id, body))


@router.post(
    "/contacts/{contact_id}/phones", response_model=PhoneOut, status_code=201, responses=_ERRORS
)
async def add_phone(
    contact_id: uuid.UUID, body: PhoneAdd, principal: CanManage, service: Contacts
) -> PhoneOut:
    phone = PhoneOut.model_validate(await service.add_phone(principal, contact_id, body))
    return await committed(service.session, phone)


@router.patch(
    "/contacts/{contact_id}/phones/{phone_id}", response_model=PhoneOut, responses=_ERRORS
)
async def update_phone(
    contact_id: uuid.UUID,
    phone_id: uuid.UUID,
    body: PhoneUpdate,
    principal: CanManage,
    service: Contacts,
) -> PhoneOut:
    phone = await service.update_phone(principal, contact_id, phone_id, body)
    return await committed(service.session, PhoneOut.model_validate(phone))


@router.delete(
    "/contacts/{contact_id}/phones/{phone_id}",
    responses=_ERRORS,
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def remove_phone(
    contact_id: uuid.UUID, phone_id: uuid.UUID, principal: CanManage, service: Contacts
) -> None:
    await service.remove_phone(principal, contact_id, phone_id)
    await committed(service.session, None)


@router.post(
    "/phone-numbers/share",
    response_model=PhoneNumberOut,
    responses=_ERRORS,
    summary="Flag a number as shared (family landline, office switchboard…)",
)
async def share_phone(body: PhoneShare, principal: CanShare, service: Contacts) -> PhoneNumberOut:
    return await committed(service.session, await service.share(principal, body.phone, body.reason))


@router.post(
    "/phone-numbers/unshare",
    response_model=PhoneNumberOut,
    responses=_ERRORS,
    summary="Remove the shared flag (only while one contact uses the number)",
)
async def unshare_phone(
    body: PhoneUnshare, principal: CanShare, service: Contacts
) -> PhoneNumberOut:
    return await committed(service.session, await service.unshare(principal, body.phone))
