"""Find the document chunks most similar to a piece of text."""

import uuid
from dataclasses import dataclass

from sqlalchemy import select

from app.db.session import tenant_session
from app.models import Document, DocumentChunk, DocumentStatus
from app.modules.documents.embeddings import get_embedding_provider


@dataclass(frozen=True)
class Hit:
    document_id: uuid.UUID
    filename: str
    chunk_index: int
    content: str
    score: float  # cosine similarity: 1.0 is identical, 0.0 is unrelated


async def search_chunks(tenant_id: uuid.UUID, query: str, limit: int) -> list[Hit]:
    """Return the closest chunks in one workspace, best match first.

    The tenant filter is explicit, and Row-Level Security enforces it again in the
    database (ADR 0001), so another workspace's text can never be returned.
    """
    vector = await get_embedding_provider().embed_query(query)
    distance = DocumentChunk.embedding.cosine_distance(vector).label("distance")

    async with tenant_session(tenant_id) as session:
        rows = await session.execute(
            select(
                DocumentChunk.document_id,
                Document.filename,
                DocumentChunk.chunk_index,
                DocumentChunk.content,
                distance,
            )
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(
                DocumentChunk.tenant_id == tenant_id,
                Document.status == DocumentStatus.ready,
            )
            .order_by(distance)
            .limit(limit)
        )
        return [
            Hit(
                document_id=row.document_id,
                filename=row.filename,
                chunk_index=row.chunk_index,
                content=row.content,
                score=max(0.0, min(1.0, 1.0 - float(row.distance))),
            )
            for row in rows
        ]
