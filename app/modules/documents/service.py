"""Document storage and the ingestion pipeline (extract, chunk, embed, store).

Ingestion runs in a FastAPI background task for now. In Phase 5 the same function
moves behind a message queue and a worker.
"""

import asyncio
import logging
import uuid

from sqlalchemy import func, select

from app.core.config import settings
from app.db.session import tenant_session
from app.models import Document, DocumentChunk, DocumentStatus
from app.modules.documents.chunking import chunk_text
from app.modules.documents.embeddings import EmbeddingError, get_embedding_provider
from app.modules.documents.extract import (
    EmptyDocumentError,
    UnsupportedFileError,
    extract_text,
)

logger = logging.getLogger(__name__)


class DocumentNotFoundError(Exception):
    pass


class DocumentLimitError(Exception):
    pass


async def create_document(
    tenant_id: uuid.UUID, *, filename: str, content_type: str, size_bytes: int
) -> Document:
    async with tenant_session(tenant_id) as session:
        count = await session.scalar(
            select(func.count())
            .select_from(Document)
            .where(Document.tenant_id == tenant_id)
        )
        if (count or 0) >= settings.max_documents_per_tenant:
            raise DocumentLimitError
        document = Document(
            tenant_id=tenant_id,
            filename=filename,
            content_type=content_type,
            size_bytes=size_bytes,
            status=DocumentStatus.pending,
            chunk_count=0,
        )
        session.add(document)
        await session.flush()
        await session.refresh(document)
    return document


async def _set_status(
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    status: DocumentStatus,
    error: str | None = None,
) -> None:
    async with tenant_session(tenant_id) as session:
        document = await session.scalar(
            select(Document).where(
                Document.id == document_id, Document.tenant_id == tenant_id
            )
        )
        if document is None:  # deleted while we were working
            return
        document.status = status
        document.error = error


async def ingest_document(
    tenant_id: uuid.UUID, document_id: uuid.UUID, data: bytes, content_type: str
) -> None:
    """Turn an uploaded file into stored, searchable chunks. Never raises."""
    try:
        await _set_status(tenant_id, document_id, DocumentStatus.processing)

        # PDF parsing can be slow, so keep it off the event loop.
        text = await asyncio.to_thread(extract_text, data, content_type)
        chunks = chunk_text(text)
        if len(chunks) > settings.max_chunks_per_document:
            raise UnsupportedFileError(
                f"The document is too long (limit: {settings.max_chunks_per_document} chunks)"
            )

        # No database transaction is held open while we wait for the embedding API.
        vectors = await get_embedding_provider().embed_documents(chunks)
        if len(vectors) != len(chunks):
            raise EmbeddingError("The embedding service returned an unexpected result")

        async with tenant_session(tenant_id) as session:
            document = await session.scalar(
                select(Document).where(
                    Document.id == document_id, Document.tenant_id == tenant_id
                )
            )
            if document is None:  # deleted while we were working
                return
            session.add_all(
                DocumentChunk(
                    tenant_id=tenant_id,
                    document_id=document_id,
                    chunk_index=index,
                    content=content,
                    embedding=vector,
                )
                for index, (content, vector) in enumerate(
                    zip(chunks, vectors, strict=True)
                )
            )
            document.status = DocumentStatus.ready
            document.chunk_count = len(chunks)
            document.error = None
    except (UnsupportedFileError, EmptyDocumentError, EmbeddingError) as exc:
        await _set_status(tenant_id, document_id, DocumentStatus.failed, str(exc))
    except Exception:
        # Details go to the log, never to the user.
        logger.exception("Ingestion failed for document %s", document_id)
        await _set_status(
            tenant_id,
            document_id,
            DocumentStatus.failed,
            "Processing failed unexpectedly",
        )


async def list_documents(
    tenant_id: uuid.UUID, *, limit: int, offset: int
) -> tuple[list[Document], int]:
    async with tenant_session(tenant_id) as session:
        total = await session.scalar(
            select(func.count())
            .select_from(Document)
            .where(Document.tenant_id == tenant_id)
        )
        rows = await session.scalars(
            select(Document)
            .where(Document.tenant_id == tenant_id)
            .order_by(Document.created_at.desc(), Document.id)
            .limit(limit)
            .offset(offset)
        )
        return list(rows), total or 0


async def get_document(tenant_id: uuid.UUID, document_id: uuid.UUID) -> Document:
    async with tenant_session(tenant_id) as session:
        document = await session.scalar(
            select(Document).where(
                Document.id == document_id, Document.tenant_id == tenant_id
            )
        )
    if document is None:
        raise DocumentNotFoundError
    return document


async def delete_document(tenant_id: uuid.UUID, document_id: uuid.UUID) -> None:
    async with tenant_session(tenant_id) as session:
        document = await session.scalar(
            select(Document).where(
                Document.id == document_id, Document.tenant_id == tenant_id
            )
        )
        if document is None:
            raise DocumentNotFoundError
        await session.delete(document)  # chunks are removed by ON DELETE CASCADE
