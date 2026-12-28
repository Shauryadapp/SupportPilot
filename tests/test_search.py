import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models import Role
from app.modules.documents.embeddings import EmbeddingError
from app.modules.knowledge import retrieval
from tests.helpers import add_member, bearer, signup_account, upload_document

SEARCH = "/api/v1/search"


@pytest.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _search(client, account, query, **extra):
    return await client.post(
        SEARCH, json={"query": query, **extra}, headers=bearer(account["access_token"])
    )


async def _knowledge_base(client, account):
    await upload_document(
        client, account, "Refunds take five business days to arrive.", "refunds.txt"
    )
    await upload_document(
        client,
        account,
        "We ship parcels with a tracked courier service.",
        "shipping.txt",
    )
    await upload_document(
        client, account, "Support is open on weekdays from nine to five.", "hours.txt"
    )


async def test_search_ranks_the_relevant_document_first(client):
    account = await signup_account(client)
    await _knowledge_base(client, account)

    response = await _search(client, account, "how long do refunds take")

    assert response.status_code == 200
    hits = response.json()["hits"]
    assert hits[0]["filename"] == "refunds.txt"
    assert "Refunds take five" in hits[0]["content"]
    scores = [h["score"] for h in hits]
    assert scores == sorted(scores, reverse=True)
    assert all(0.0 <= score <= 1.0 for score in scores)


async def test_search_respects_the_limit(client):
    account = await signup_account(client)
    await _knowledge_base(client, account)

    hits = (await _search(client, account, "courier", limit=2)).json()["hits"]

    assert len(hits) == 2
    assert hits[0]["filename"] == "shipping.txt"


async def test_search_with_no_documents_returns_nothing(client):
    account = await signup_account(client)
    response = await _search(client, account, "anything")
    assert response.status_code == 200
    assert response.json() == {"hits": []}


async def test_search_never_returns_another_workspaces_text(client):
    alice = await signup_account(client)
    bob = await signup_account(client)
    await upload_document(
        client,
        alice,
        "Alice private pricing: the secret discount code is ALICE50.",
        "alice.txt",
    )
    await upload_document(
        client, bob, "Bob sells garden furniture and cushions.", "bob.txt"
    )

    # Bob searches for exactly what Alice wrote.
    hits = (await _search(client, bob, "secret discount code ALICE50 pricing")).json()[
        "hits"
    ]

    assert [h["filename"] for h in hits] == ["bob.txt"]
    assert "ALICE50" not in str(hits)


async def test_deleted_documents_are_no_longer_found(client):
    account = await signup_account(client)
    document = await upload_document(
        client, account, "Temporary policy about parrots.", "parrots.txt"
    )
    assert (await _search(client, account, "parrots")).json()["hits"]

    delete = await client.delete(
        f"/api/v1/documents/{document['id']}", headers=bearer(account["access_token"])
    )
    assert delete.status_code == 204

    assert (await _search(client, account, "parrots")).json()["hits"] == []


async def test_agents_can_search(client):
    account = await signup_account(client)
    await _knowledge_base(client, account)
    agent = await add_member(account["tenant_id"], Role.agent)

    response = await client.post(
        SEARCH, json={"query": "refunds"}, headers=bearer(agent["token"])
    )

    assert response.status_code == 200
    assert response.json()["hits"]


async def test_search_requires_authentication(client):
    response = await client.post(SEARCH, json={"query": "refunds"})
    assert response.status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"query": ""},
        {"query": "   "},
        {"query": "x" * 1001},
        {"query": "ok", "limit": 0},
        {"query": "ok", "limit": 21},
        {},
    ],
)
async def test_invalid_search_requests_are_rejected(client, payload):
    account = await signup_account(client)
    response = await client.post(
        SEARCH, json=payload, headers=bearer(account["access_token"])
    )
    assert response.status_code == 422


async def test_embedding_outage_gives_a_clear_503(client, monkeypatch):
    class Down:
        async def embed_query(self, text):
            raise EmbeddingError(
                "The embedding service is unavailable or rate limited."
            )

    monkeypatch.setattr(retrieval, "get_embedding_provider", lambda: Down())
    account = await signup_account(client)

    response = await _search(client, account, "refunds")

    assert response.status_code == 503
    assert "unavailable" in response.json()["detail"]
