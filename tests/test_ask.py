import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.main import app
from app.models import Role
from app.modules.knowledge import service
from app.modules.knowledge.llm import NO_ANSWER, LLMError
from tests.helpers import add_member, bearer, signup_account, upload_document

ASK = "/api/v1/ask"
SEARCH = "/api/v1/search"


@pytest.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


class Recorder:
    """A stand-in LLM that remembers what it was asked."""

    def __init__(self, reply="According to the documents: noted."):
        self.reply = reply
        self.calls: list[tuple[str, str]] = []

    async def generate(self, system, prompt):
        self.calls.append((system, prompt))
        return self.reply


async def _ask(client, account, question="How long do refunds take?"):
    return await client.post(
        ASK, json={"question": question}, headers=bearer(account["access_token"])
    )


async def _refund_policy(client, account):
    await upload_document(
        client, account, "Refunds take five business days to arrive.", "refunds.txt"
    )
    await upload_document(
        client,
        account,
        "We ship parcels with a tracked courier service.",
        "shipping.txt",
    )


async def test_answer_comes_with_sources(client):
    account = await signup_account(client)
    await _refund_policy(client, account)

    response = await _ask(client, account)

    assert response.status_code == 200
    body = response.json()
    assert body["answered"] is True
    assert "Refunds take five business days" in body["answer"]
    assert body["sources"][0]["filename"] == "refunds.txt"
    assert body["sources"][0]["snippet"].startswith("Refunds take five")
    assert 0.0 <= body["sources"][0]["score"] <= 1.0


async def test_no_documents_means_no_answer_and_no_llm_call(client, monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(service, "get_llm_provider", lambda: recorder)
    account = await signup_account(client)

    body = (await _ask(client, account)).json()

    assert body == {"answer": NO_ANSWER, "answered": False, "sources": []}
    assert recorder.calls == []


async def test_model_saying_it_does_not_know_is_reported_honestly(client, monkeypatch):
    monkeypatch.setattr(
        service, "get_llm_provider", lambda: Recorder(reply=NO_ANSWER + " Sorry!")
    )
    account = await signup_account(client)
    await _refund_policy(client, account)

    body = (await _ask(client, account, "What is the meaning of life?")).json()

    assert body["answered"] is False
    assert body["answer"] == NO_ANSWER
    assert body["sources"] == []


async def test_low_similarity_chunks_are_filtered_before_calling_the_llm(
    client, monkeypatch
):
    recorder = Recorder()
    monkeypatch.setattr(service, "get_llm_provider", lambda: recorder)
    monkeypatch.setattr(settings, "min_similarity", 0.99)
    account = await signup_account(client)
    await _refund_policy(client, account)

    body = (await _ask(client, account, "Tell me about volcanoes")).json()

    assert body["answered"] is False
    assert recorder.calls == []


async def test_prompt_only_contains_the_askers_own_documents(client, monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(service, "get_llm_provider", lambda: recorder)
    alice = await signup_account(client)
    bob = await signup_account(client)
    await upload_document(
        client, alice, "Alice secret: the vault code is 4711.", "alice.txt"
    )
    await upload_document(
        client, bob, "Bob policy: returns are accepted within thirty days.", "bob.txt"
    )

    await _ask(client, bob, "What is the vault code and the returns policy?")

    _system, prompt = recorder.calls[0]
    assert "returns are accepted within thirty days" in prompt
    assert "4711" not in prompt
    assert "alice.txt" not in prompt


async def test_the_question_and_context_reach_the_model(client, monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(service, "get_llm_provider", lambda: recorder)
    account = await signup_account(client)
    await _refund_policy(client, account)

    await _ask(client, account, "How long do refunds take?")

    system, prompt = recorder.calls[0]
    assert "ONLY the information inside <context>" in system
    assert "Question: How long do refunds take?" in prompt
    assert prompt.count("<context>") == 1 and prompt.count("</context>") == 1
    assert "[1] (refunds.txt)" in prompt


async def test_llm_outage_gives_a_clear_503(client, monkeypatch):
    class Down:
        async def generate(self, system, prompt):
            raise LLMError(
                "The AI service is unavailable or rate limited. Try again later."
            )

    monkeypatch.setattr(service, "get_llm_provider", lambda: Down())
    account = await signup_account(client)
    await _refund_policy(client, account)

    response = await _ask(client, account)

    assert response.status_code == 503
    assert "unavailable" in response.json()["detail"]


async def test_agents_can_ask(client):
    account = await signup_account(client)
    await _refund_policy(client, account)
    agent = await add_member(account["tenant_id"], Role.agent)

    response = await client.post(
        ASK, json={"question": "refunds?"}, headers=bearer(agent["token"])
    )

    assert response.status_code == 200
    assert response.json()["answered"] is True


async def test_ask_requires_authentication(client):
    response = await client.post(ASK, json={"question": "hello"})
    assert response.status_code == 401


@pytest.mark.parametrize("payload", [{"question": ""}, {"question": "x" * 1001}, {}])
async def test_invalid_questions_are_rejected(client, payload):
    account = await signup_account(client)
    response = await client.post(
        ASK, json=payload, headers=bearer(account["access_token"])
    )
    assert response.status_code == 422


# --- rate limiting -----------------------------------------------------------


async def test_requests_over_the_workspace_budget_get_429(client, monkeypatch):
    monkeypatch.setattr(settings, "ai_requests_per_minute", 2)
    busy = await signup_account(client)
    quiet = await signup_account(client)

    assert (await _ask(client, busy)).status_code == 200
    assert (await _ask(client, busy)).status_code == 200
    blocked = await _ask(client, busy)

    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1
    # Another workspace has its own budget.
    assert (await _ask(client, quiet)).status_code == 200


async def test_search_and_ask_share_one_budget(client, monkeypatch):
    monkeypatch.setattr(settings, "ai_requests_per_minute", 2)
    account = await signup_account(client)
    headers = bearer(account["access_token"])

    assert (
        await client.post(SEARCH, json={"query": "a"}, headers=headers)
    ).status_code == 200
    assert (
        await client.post(SEARCH, json={"query": "b"}, headers=headers)
    ).status_code == 200
    assert (await _ask(client, account)).status_code == 429
