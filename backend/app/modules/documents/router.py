from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from pydantic import BaseModel

from app.api.deps import PrincipalDep, SessionDep
from app.core.config import get_settings
from app.core.errors import ErrorCode, Problem, ValidationFailed
from app.db.session import committed
from app.modules.documents.models import Document, DocumentKind
from app.modules.documents.service import DocumentService, Owner
from app.modules.leads.schemas import ORMModel

documents_router = APIRouter(prefix="/documents", tags=["documents"])

_ERRORS: dict[int | str, dict[str, object]] = {
    403: {"model": Problem},
    404: {"model": Problem},
    409: {"model": Problem},
    422: {"model": Problem},
}


class DocumentOut(ORMModel):
    id: uuid.UUID
    kind: DocumentKind
    filename: str
    mime_type: str
    size_bytes: int
    sha256: str
    title: str | None
    contact_id: uuid.UUID | None
    contract_id: uuid.UUID | None
    reservation_id: uuid.UUID | None
    unit_id: uuid.UUID | None
    plot_id: uuid.UUID | None
    created_at: datetime
    created_by_id: uuid.UUID | None


class OwnerQuery(BaseModel):
    contract_id: uuid.UUID | None = None
    reservation_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    unit_id: uuid.UUID | None = None
    plot_id: uuid.UUID | None = None

    def owner(self) -> Owner:
        given = [
            Owner(name, value)
            for name in ("contract", "reservation", "contact", "unit", "plot")
            if (value := getattr(self, f"{name}_id")) is not None
        ]
        if len(given) != 1:
            raise ValidationFailed(
                "Give exactly one of contract_id, reservation_id, contact_id, unit_id, plot_id",
                code=ErrorCode.VALIDATION_FAILED,
                extra={"field": "owner"},
            )
        return given[0]


def _documents(session: SessionDep) -> DocumentService:
    return DocumentService(session)


Documents = Annotated[DocumentService, Depends(_documents)]


@documents_router.get(
    "",
    response_model=list[DocumentOut],
    responses=_ERRORS,
    summary="Documents of one record",
    description="Give exactly one owner. Who may see them follows the owner record.",
)
async def list_documents(
    principal: PrincipalDep, service: Documents, owner: Annotated[OwnerQuery, Query()]
) -> list[Document]:
    return await service.list(principal, owner.owner())


@documents_router.post(
    "",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="Upload a document",
    description="A PDF or an image (JPEG, PNG, WebP), up to `MAX_UPLOAD_MB`. The type is read "
    "from the file's content. Give exactly one owner.",
)
async def upload_document(
    principal: PrincipalDep,
    service: Documents,
    file: Annotated[UploadFile, File()],
    kind: Annotated[DocumentKind, Form()],
    title: Annotated[str | None, Form(max_length=200)] = None,
    contract_id: Annotated[uuid.UUID | None, Form()] = None,
    reservation_id: Annotated[uuid.UUID | None, Form()] = None,
    contact_id: Annotated[uuid.UUID | None, Form()] = None,
    unit_id: Annotated[uuid.UUID | None, Form()] = None,
    plot_id: Annotated[uuid.UUID | None, Form()] = None,
) -> Document:
    owner = OwnerQuery(
        contract_id=contract_id,
        reservation_id=reservation_id,
        contact_id=contact_id,
        unit_id=unit_id,
        plot_id=plot_id,
    ).owner()
    # Read one byte past the limit so an oversized file is refused without reading it all.
    data = await file.read(get_settings().max_upload_mb * 1024 * 1024 + 1)
    document = await service.upload(
        principal, owner, kind, data, file.filename, (title or "").strip() or None
    )
    return await committed(service.session, document)


@documents_router.get(
    "/{document_id}/file",
    responses={**_ERRORS, 200: {"content": {"application/pdf": {}, "image/*": {}}}},
    response_class=Response,
    summary="Download a document",
)
async def download_document(
    document_id: uuid.UUID,
    principal: PrincipalDep,
    service: Documents,
    download: Annotated[bool, Query(description="Save instead of opening in the browser")] = False,
) -> Response:
    document, data = await service.content(principal, document_id)
    disposition = "attachment" if download else "inline"
    return Response(
        content=data,
        media_type=document.mime_type,
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(document.filename)}",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self'",
            "Cache-Control": "private, max-age=300",
        },
    )


@documents_router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_ERRORS,
    summary="Delete a document",
)
async def delete_document(
    document_id: uuid.UUID, principal: PrincipalDep, service: Documents
) -> Response:
    await service.delete(principal, document_id)
    await service.session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
