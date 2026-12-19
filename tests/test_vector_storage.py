import uuid

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import DBAPIError

from app.db.session import SessionLocal, tenant_session
from app.models import EMBEDDING_DIMENSIONS, Document, DocumentChunk, DocumentStatus
from tests.helpers import make_tenant


def _vec(axis: int) -> list[float]:
    """A unit vector pointing along one axis, so similarity is easy to predict."""
    return [1.0 if i == axis else 0.0 for i in range(EMBEDDING_DIMENSIONS)]


async def _add_document(tenant_id: uuid.UUID, texts: list[str]) -> uuid.UUID:
    """Store a document whose chunk number i has an embedding along axis i."""
    async with tenant_session(tenant_id) as session:
        document = Document(
            tenant_id=tenant_id,
            filename="faq.txt",
            content_type="text/plain",
            size_bytes=100,
            status=DocumentStatus.ready,
            chunk_count=len(texts),
        )
        session.add(document)
        await session.flush()
        for index, text in enumerate(texts):
            session.add(
                DocumentChunk(
                    tenant_id=tenant_id,
                    document_id=document.id,
                    chunk_index=index,
                    content=text,
                    embedding=_vec(index),
                )
            )
    return document.id


async def _nearest(tenant_id: uuid.UUID, axis: int, limit: int = 1) -> list[str]:
    async with tenant_session(tenant_id) as session:
        rows = await session.scalars(
            select(DocumentChunk.content)
            .where(DocumentChunk.tenant_id == tenant_id)
            .order_by(DocumentChunk.embedding.cosine_distance(_vec(axis)))
            .limit(limit)
        )
        return list(rows)


async def test_similarity_search_returns_the_closest_chunk():
    tenant = await make_tenant("a")
    await _add_document(tenant, ["refund policy", "shipping times", "opening hours"])

    assert await _nearest(tenant, axis=0) == ["refund policy"]
    assert await _nearest(tenant, axis=2) == ["opening hours"]


async def test_embeddings_round_trip_with_the_right_size():
    tenant = await make_tenant("a")
    await _add_document(tenant, ["only chunk"])

    async with tenant_session(tenant) as session:
        chunk = await session.scalar(select(DocumentChunk))

    assert len(chunk.embedding) == EMBEDDING_DIMENSIONS
    assert chunk.embedding[0] == pytest.approx(1.0)


async def test_other_tenant_cannot_see_documents_or_chunks():
    alice = await make_tenant("alice")
    bob = await make_tenant("bob")
    await _add_document(alice, ["alice secret"])

    async with tenant_session(bob) as session:
        documents = (await session.scalars(select(Document))).all()
        chunks = (await session.scalars(select(DocumentChunk))).all()

    assert documents == []
    assert chunks == []


async def test_similarity_search_never_crosses_tenants():
    alice = await make_tenant("alice")
    bob = await make_tenant("bob")
    await _add_document(alice, ["alice secret"])
    await _add_document(bob, ["bob unrelated"])

    # Alice's chunk is a perfect match for this query, but Bob must not get it,
    # even if he were to forget the tenant filter (Row-Level Security still applies).
    async with tenant_session(bob) as session:
        unfiltered = await session.scalars(
            select(DocumentChunk.content).order_by(
                DocumentChunk.embedding.cosine_distance(_vec(0))
            )
        )
        assert list(unfiltered) == ["bob unrelated"]


async def test_no_tenant_context_sees_no_chunks():
    tenant = await make_tenant("a")
    await _add_document(tenant, ["hidden without context"])

    async with SessionLocal() as session:
        assert (await session.scalars(select(DocumentChunk))).all() == []
        assert (await session.scalars(select(Document))).all() == []


async def test_cannot_write_a_chunk_for_another_tenant():
    alice = await make_tenant("alice")
    bob = await make_tenant("bob")
    document_id = await _add_document(alice, ["alice text"])

    with pytest.raises(DBAPIError):
        async with tenant_session(bob) as session:
            session.add(
                DocumentChunk(
                    tenant_id=alice,
                    document_id=document_id,
                    chunk_index=5,
                    content="planted by bob",
                    embedding=_vec(5),
                )
            )
            await session.flush()


async def test_deleting_a_document_deletes_its_chunks():
    tenant = await make_tenant("a")
    document_id = await _add_document(tenant, ["one", "two"])

    async with tenant_session(tenant) as session:
        await session.execute(delete(Document).where(Document.id == document_id))

    async with tenant_session(tenant) as session:
        assert (await session.scalars(select(DocumentChunk))).all() == []
