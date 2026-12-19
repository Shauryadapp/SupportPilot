import re
import uuid
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)

from app.core.config import settings
from app.core.security import TokenData
from app.models import Role
from app.modules.auth.dependencies import ActiveMember, require_roles
from app.modules.documents import service
from app.modules.documents.extract import PDF, UnsupportedFileError, detect_type
from app.modules.documents.schemas import DocumentList, DocumentOut

router = APIRouter(prefix="/documents", tags=["documents"])

_NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
Manager = Annotated[TokenData, Depends(require_roles(Role.owner, Role.admin))]


def _safe_filename(name: str) -> str:
    """Keep only the final path component, so 'C:\\x\\..\\faq.txt' becomes 'faq.txt'."""
    return re.split(r"[\\/]", name.strip())[-1][:255]


@router.post("", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    file: UploadFile, background_tasks: BackgroundTasks, member: Manager
) -> DocumentOut:
    """Upload a .txt, .md or .pdf file. Processing continues in the background.

    Poll GET /documents/{id} until its status is `ready` or `failed`.
    """
    filename = _safe_filename(file.filename or "")
    try:
        content_type = detect_type(filename)
    except UnsupportedFileError as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from None

    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(
            413,
            f"Files are limited to {settings.max_upload_bytes // 1_000_000} MB",
        )
    if not data:
        raise HTTPException(422, "The file is empty")
    if content_type == PDF and not data.startswith(b"%PDF-"):
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "The file is not a valid PDF"
        )

    try:
        document = await service.create_document(
            member.tenant_id,
            filename=filename,
            content_type=content_type,
            size_bytes=len(data),
        )
    except service.DocumentLimitError:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Your workspace is limited to {settings.max_documents_per_tenant} documents",
        ) from None

    background_tasks.add_task(
        service.ingest_document, member.tenant_id, document.id, data, content_type
    )
    return DocumentOut.model_validate(document)


@router.get("", response_model=DocumentList)
async def list_documents(
    member: ActiveMember,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentList:
    items, total = await service.list_documents(
        member.tenant_id, limit=limit, offset=offset
    )
    return DocumentList(
        items=[DocumentOut.model_validate(d) for d in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{document_id}", response_model=DocumentOut)
async def get_document(document_id: uuid.UUID, member: ActiveMember) -> DocumentOut:
    try:
        document = await service.get_document(member.tenant_id, document_id)
    except service.DocumentNotFoundError:
        raise _NOT_FOUND from None
    return DocumentOut.model_validate(document)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(document_id: uuid.UUID, member: Manager) -> Response:
    try:
        await service.delete_document(member.tenant_id, document_id)
    except service.DocumentNotFoundError:
        raise _NOT_FOUND from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
