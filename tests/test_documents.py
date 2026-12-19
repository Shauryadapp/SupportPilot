import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.config import settings
from app.db.session import tenant_session
from app.main import app
from app.models import DocumentChunk, Role
from app.modules.documents import service
from app.modules.documents.embeddings import EmbeddingError
from tests.helpers import add_member, bearer, make_pdf, signup_account

DOCS = "/api/v1/documents"

FAQ = (
    "Refunds are issued within five business days.\n\n"
    "Shipping is free for orders above fifty dollars.\n\n"
    "Our support team is available on weekdays from nine to five."
)

FAQ_BYTES = FAQ.encode()


@pytest.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


def _auth(account) -> dict:
    return bearer(account["access_token"])


async def _upload(
    client, headers, name="faq.txt", content=FAQ_BYTES, mime="text/plain"
):
    return await client.post(
        DOCS, files={"file": (name, content, mime)}, headers=headers
    )


async def _chunk_count(tenant_id: str, document_id: str) -> int:
    async with tenant_session(uuid.UUID(tenant_id)) as session:
        return await session.scalar(
            select(func.count())
            .select_from(DocumentChunk)
            .where(DocumentChunk.document_id == uuid.UUID(document_id))
        )


# --- upload and ingestion ----------------------------------------------------


async def test_upload_is_accepted_and_becomes_ready(client):
    account = await signup_account(client)

    response = await _upload(client, _auth(account))

    assert response.status_code == 202
    accepted = response.json()
    assert accepted["filename"] == "faq.txt"
    assert accepted["status"] == "pending"

    # In tests the background task has finished by the time the request returns.
    fetched = (
        await client.get(f"{DOCS}/{accepted['id']}", headers=_auth(account))
    ).json()
    assert fetched["status"] == "ready"
    assert fetched["error"] is None
    assert fetched["chunk_count"] >= 1
    assert (
        await _chunk_count(account["tenant_id"], accepted["id"])
        == fetched["chunk_count"]
    )


async def test_long_text_is_split_into_several_chunks(client):
    account = await signup_account(client)
    long_text = "\n\n".join(
        f"Section {i}. " + "Helpful detail. " * 40 for i in range(8)
    )

    accepted = (
        await _upload(client, _auth(account), content=long_text.encode())
    ).json()
    fetched = (
        await client.get(f"{DOCS}/{accepted['id']}", headers=_auth(account))
    ).json()

    assert fetched["status"] == "ready"
    assert fetched["chunk_count"] > 1


async def test_pdf_upload_is_ingested(client):
    account = await signup_account(client)

    response = await _upload(
        client,
        _auth(account),
        name="manual.pdf",
        content=make_pdf("Warranty lasts two years"),
        mime="application/pdf",
    )
    fetched = (
        await client.get(f"{DOCS}/{response.json()['id']}", headers=_auth(account))
    ).json()

    assert response.status_code == 202
    assert fetched["status"] == "ready"
    assert fetched["content_type"] == "application/pdf"


async def test_unreadable_pdf_is_marked_failed_with_a_clear_reason(client):
    account = await signup_account(client)

    accepted = (
        await _upload(client, _auth(account), name="scan.pdf", content=make_pdf(""))
    ).json()
    fetched = (
        await client.get(f"{DOCS}/{accepted['id']}", headers=_auth(account))
    ).json()

    assert fetched["status"] == "failed"
    assert "No text found" in fetched["error"]
    assert await _chunk_count(account["tenant_id"], accepted["id"]) == 0


async def test_embedding_failure_marks_the_document_failed(client, monkeypatch):
    class Broken:
        async def embed_documents(self, texts):
            raise EmbeddingError(
                "The embedding service is unavailable or rate limited."
            )

    monkeypatch.setattr(service, "get_embedding_provider", lambda: Broken())
    account = await signup_account(client)

    accepted = (await _upload(client, _auth(account))).json()
    fetched = (
        await client.get(f"{DOCS}/{accepted['id']}", headers=_auth(account))
    ).json()

    assert fetched["status"] == "failed"
    assert "rate limited" in fetched["error"]
    assert await _chunk_count(account["tenant_id"], accepted["id"]) == 0


async def test_unexpected_errors_do_not_leak_details(client, monkeypatch):
    class Exploding:
        async def embed_documents(self, texts):
            raise RuntimeError("internal secret detail: password=hunter2")

    monkeypatch.setattr(service, "get_embedding_provider", lambda: Exploding())
    account = await signup_account(client)

    accepted = (await _upload(client, _auth(account))).json()
    fetched = (
        await client.get(f"{DOCS}/{accepted['id']}", headers=_auth(account))
    ).json()

    assert fetched["status"] == "failed"
    assert fetched["error"] == "Processing failed unexpectedly"
    assert "hunter2" not in str(fetched)


# --- upload validation -------------------------------------------------------


async def test_unsupported_file_type_is_rejected(client):
    account = await signup_account(client)
    response = await _upload(
        client, _auth(account), name="malware.exe", content=b"MZ..."
    )
    assert response.status_code == 415


async def test_fake_pdf_is_rejected_at_upload(client):
    account = await signup_account(client)
    response = await _upload(
        client, _auth(account), name="x.pdf", content=b"not really a pdf"
    )
    assert response.status_code == 415


async def test_empty_file_is_rejected(client):
    account = await signup_account(client)
    response = await _upload(client, _auth(account), content=b"")
    assert response.status_code == 422


async def test_oversized_file_is_rejected(client, monkeypatch):
    monkeypatch.setattr(settings, "max_upload_bytes", 50)
    account = await signup_account(client)
    response = await _upload(client, _auth(account), content=b"x" * 51)
    assert response.status_code == 413


async def test_missing_file_is_rejected(client):
    account = await signup_account(client)
    response = await client.post(DOCS, headers=_auth(account))
    assert response.status_code == 422


async def test_path_in_filename_is_stripped(client):
    account = await signup_account(client)
    response = await _upload(client, _auth(account), name="..\\..\\secret\\notes.txt")
    assert response.json()["filename"] == "notes.txt"


async def test_workspace_document_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "max_documents_per_tenant", 1)
    alice = await signup_account(client)
    bob = await signup_account(client)

    assert (await _upload(client, _auth(alice))).status_code == 202
    assert (await _upload(client, _auth(alice))).status_code == 409
    # The limit is per workspace.
    assert (await _upload(client, _auth(bob))).status_code == 202


# --- roles and authentication ------------------------------------------------


async def test_endpoints_require_authentication(client):
    assert (await client.get(DOCS)).status_code == 401
    assert (await client.get(f"{DOCS}/{uuid.uuid4()}")).status_code == 401
    unauthenticated = await client.post(
        DOCS, files={"file": ("a.txt", b"hi", "text/plain")}
    )
    assert unauthenticated.status_code == 401


async def test_agents_can_read_but_not_upload_or_delete(client):
    account = await signup_account(client)
    agent = bearer((await add_member(account["tenant_id"], Role.agent))["token"])
    document = (await _upload(client, _auth(account))).json()
    url = f"{DOCS}/{document['id']}"

    assert (await _upload(client, agent)).status_code == 403
    assert (await client.delete(url, headers=agent)).status_code == 403
    assert (await client.get(url, headers=agent)).status_code == 200
    assert (await client.get(DOCS, headers=agent)).json()["total"] == 1


# --- listing, isolation, deletion --------------------------------------------


async def test_list_is_paginated_newest_first(client):
    account = await signup_account(client)
    for name in ("one.txt", "two.txt", "three.txt"):
        await _upload(client, _auth(account), name=name)

    page1 = (await client.get(f"{DOCS}?limit=2", headers=_auth(account))).json()
    page2 = (
        await client.get(f"{DOCS}?limit=2&offset=2", headers=_auth(account))
    ).json()

    assert page1["total"] == 3
    assert [d["filename"] for d in page1["items"]] == ["three.txt", "two.txt"]
    assert [d["filename"] for d in page2["items"]] == ["one.txt"]


async def test_other_workspace_cannot_see_or_delete_documents(client):
    alice = await signup_account(client)
    bob = await signup_account(client)
    document = (await _upload(client, _auth(alice))).json()
    url = f"{DOCS}/{document['id']}"

    assert (await client.get(DOCS, headers=_auth(bob))).json()["total"] == 0
    assert (await client.get(url, headers=_auth(bob))).status_code == 404
    assert (await client.delete(url, headers=_auth(bob))).status_code == 404

    assert (await client.get(url, headers=_auth(alice))).status_code == 200
    assert await _chunk_count(alice["tenant_id"], document["id"]) >= 1


async def test_deleting_a_document_removes_its_chunks(client):
    account = await signup_account(client)
    document = (await _upload(client, _auth(account))).json()
    url = f"{DOCS}/{document['id']}"
    assert await _chunk_count(account["tenant_id"], document["id"]) >= 1

    assert (await client.delete(url, headers=_auth(account))).status_code == 204

    assert (await client.get(url, headers=_auth(account))).status_code == 404
    assert await _chunk_count(account["tenant_id"], document["id"]) == 0
