"""Uploading and serving documents (PLAN.md §2.4).

What a file is comes from its first bytes, not from the name or the browser's content type, and
only PDFs and images are accepted. Access follows the record the document belongs to: whoever
may see the contract may see its signed scan, and whoever may change it may upload.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Principal
from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.editing import soft_delete
from app.core.errors import Conflict, ErrorCode, NotFound, PermissionDenied, ValidationFailed
from app.core.permissions import Permission
from app.modules.contacts.service import ContactService
from app.modules.documents.models import Document, DocumentKind
from app.modules.documents.storage import get_storage
from app.modules.inventory.models import PlotPartnership
from app.modules.inventory.service import PlotService, UnitService
from app.modules.sales.models import Contract
from app.modules.sales.service import SalesService

OwnerType = Literal["contract", "reservation", "contact", "unit", "plot"]

# (permission to see, permission to upload or delete) per owner type
OWNER_PERMISSIONS: dict[str, tuple[Permission, Permission]] = {
    "contract": (Permission.CONTRACTS_READ, Permission.CONTRACTS_MANAGE),
    "reservation": (Permission.LEADS_READ, Permission.RESERVATIONS_MANAGE),
    "contact": (Permission.CONTACTS_READ, Permission.CONTACTS_MANAGE),
    "unit": (Permission.PROJECTS_READ, Permission.PROJECTS_MANAGE),
    # Partnership terms are for the people who manage them (as in the plots API).
    "plot": (Permission.OWNER_SHARE_MANAGE, Permission.OWNER_SHARE_MANAGE),
}

# (magic bytes at offset 0, mime type, extension)
_SIGNATURES: tuple[tuple[bytes, str, str], ...] = (
    (b"%PDF-", "application/pdf", "pdf"),
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
)


@dataclass(frozen=True, slots=True)
class Owner:
    type: OwnerType
    id: uuid.UUID

    @property
    def column(self) -> str:
        return f"{self.type}_id"


def sniff(data: bytes) -> tuple[str, str] | None:
    """(mime type, extension) for the formats we accept, from the content itself."""
    for magic, mime, ext in _SIGNATURES:
        if data.startswith(magic):
            return mime, ext
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


_UNSAFE = re.compile(r"[\x00-\x1f\x7f/\\:*?\"<>|]+")


def clean_filename(name: str | None, ext: str) -> str:
    """Keep the user's name for display only: no path, no control characters, our extension."""
    base = unicodedata.normalize("NFC", (name or "").replace("\\", "/").rsplit("/", 1)[-1])
    base = _UNSAFE.sub("_", base).strip(" ._") or "document"
    stem = base.rsplit(".", 1)[0] if "." in base else base
    return f"{stem[:200]}.{ext}"


class DocumentService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _check_owner(self, principal: Principal, owner: Owner, *, write: bool) -> None:
        read_perm, write_perm = OWNER_PERMISSIONS[owner.type]
        needed = write_perm if write else read_perm
        if not principal.can(needed):
            raise PermissionDenied("You don't have permission for this")
        sales = SalesService(self.session)
        if owner.type == "contract":
            await sales.visible_contract(principal, owner.id)
        elif owner.type == "reservation":
            await sales.visible_reservation(principal, owner.id)
        elif owner.type == "contact":
            await ContactService(self.session).visible(principal, owner.id)
        elif owner.type == "unit":
            await UnitService(self.session).get(owner.id)
        else:
            await PlotService(self.session).get(owner.id)

    async def upload(
        self,
        principal: Principal,
        owner: Owner,
        kind: DocumentKind,
        data: bytes,
        filename: str | None,
        title: str | None,
    ) -> Document:
        await self._check_owner(principal, owner, write=True)
        limit = get_settings().max_upload_mb * 1024 * 1024
        if len(data) > limit:
            raise ValidationFailed(
                f"The file is larger than {get_settings().max_upload_mb} MB",
                code=ErrorCode.DOCUMENT_TOO_LARGE,
                extra={"field": "file", "max_bytes": limit},
            )
        if not data:
            raise ValidationFailed(
                "The file is empty", code=ErrorCode.DOCUMENT_TYPE_INVALID, extra={"field": "file"}
            )
        sniffed = sniff(data)
        if sniffed is None:
            raise ValidationFailed(
                "Upload a PDF or an image (JPEG, PNG, WebP)",
                code=ErrorCode.DOCUMENT_TYPE_INVALID,
                extra={"field": "file"},
            )
        mime, ext = sniffed
        now = utcnow()
        document_id = uuid.uuid4()
        key = f"{now:%Y}/{now:%m}/{document_id}.{ext}"
        await get_storage().save(key, data)
        document = Document(
            id=document_id,
            kind=kind,
            storage_key=key,
            filename=clean_filename(filename, ext),
            mime_type=mime,
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            title=title,
        )
        setattr(document, owner.column, owner.id)
        self.session.add(document)
        await self.session.flush()
        return document

    async def list(self, principal: Principal, owner: Owner) -> list[Document]:
        await self._check_owner(principal, owner, write=False)
        rows = await self.session.scalars(
            select(Document)
            .where(getattr(Document, owner.column) == owner.id)
            .order_by(Document.created_at.desc())
        )
        return list(rows.all())

    @staticmethod
    def owner_of(document: Document) -> Owner:
        for name in ("contract", "reservation", "contact", "unit", "plot"):
            value = getattr(document, f"{name}_id")
            if value is not None:
                return Owner(name, value)
        msg = "document without an owner"
        raise AssertionError(msg)

    async def get(self, principal: Principal, document_id: uuid.UUID, *, write: bool) -> Document:
        document = await self.session.scalar(select(Document).where(Document.id == document_id))
        if document is None:
            raise NotFound("Document not found", code=ErrorCode.DOCUMENT_NOT_FOUND)
        try:
            await self._check_owner(principal, self.owner_of(document), write=write)
        except NotFound as exc:
            raise NotFound("Document not found", code=ErrorCode.DOCUMENT_NOT_FOUND) from exc
        return document

    async def content(self, principal: Principal, document_id: uuid.UUID) -> tuple[Document, bytes]:
        document = await self.get(principal, document_id, write=False)
        return document, await get_storage().read(document.storage_key)

    async def delete(self, principal: Principal, document_id: uuid.UUID) -> None:
        document = await self.get(principal, document_id, write=True)
        in_use = await self.session.scalar(
            select(Contract.id).where(Contract.signed_document_id == document.id).limit(1)
        ) or await self.session.scalar(
            select(PlotPartnership.id)
            .where(PlotPartnership.agreement_document_id == document.id)
            .limit(1)
        )
        if in_use is not None:
            raise Conflict(
                "This document is attached as a signed contract or an agreement. Detach it first.",
                code=ErrorCode.DOCUMENT_IN_USE,
            )
        # The bytes stay in storage: a soft-deleted document can still be restored.
        soft_delete(document, principal.id)
        await self.session.flush()
