import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.security import decode_access_token
from app.main import app

SIGNUP = "/api/v1/auth/signup"
LOGIN = "/api/v1/auth/login"


@pytest.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _signup(client) -> dict:
    """Create a fresh account and return its credentials and ids."""
    unique = uuid.uuid4().hex[:10]
    payload = {
        "email": f"user-{unique}@example.com",
        "password": "a-good-password",
        "tenant_name": "Acme Support",
        "tenant_slug": f"acme-{unique}",
    }
    response = await client.post(SIGNUP, json=payload)
    assert response.status_code == 201
    return {
        **payload,
        "user_id": response.json()["user_id"],
        "tenant_id": response.json()["tenant_id"],
    }


def _credentials(account: dict, **overrides) -> dict:
    data = {
        "email": account["email"],
        "password": account["password"],
        "tenant_slug": account["tenant_slug"],
    }
    data.update(overrides)
    return data


async def test_login_returns_token_for_the_workspace(client):
    account = await _signup(client)

    response = await client.post(LOGIN, json=_credentials(account))

    assert response.status_code == 200
    body = response.json()
    token = decode_access_token(body["access_token"])
    assert str(token.user_id) == account["user_id"]
    assert str(token.tenant_id) == account["tenant_id"]
    assert token.role == body["role"] == "owner"


async def test_login_ignores_email_and_slug_case(client):
    account = await _signup(client)

    response = await client.post(
        LOGIN,
        json=_credentials(
            account,
            email=account["email"].upper(),
            tenant_slug=account["tenant_slug"].upper(),
        ),
    )

    assert response.status_code == 200


async def test_wrong_password_is_rejected(client):
    account = await _signup(client)
    response = await client.post(
        LOGIN, json=_credentials(account, password="nope-nope")
    )
    assert response.status_code == 401


async def test_unknown_email_is_rejected(client):
    account = await _signup(client)
    response = await client.post(
        LOGIN, json=_credentials(account, email="ghost@example.com")
    )
    assert response.status_code == 401


async def test_unknown_workspace_is_rejected(client):
    account = await _signup(client)
    response = await client.post(
        LOGIN, json=_credentials(account, tenant_slug="no-such-workspace")
    )
    assert response.status_code == 401


async def test_user_cannot_log_into_a_workspace_they_do_not_belong_to(client):
    alice = await _signup(client)
    bob = await _signup(client)

    # Alice has a valid password, but she is not a member of Bob's workspace.
    response = await client.post(
        LOGIN, json=_credentials(alice, tenant_slug=bob["tenant_slug"])
    )

    assert response.status_code == 401


async def test_all_failures_look_identical(client):
    """Callers must not learn whether the email, password or workspace was wrong."""
    account = await _signup(client)
    other = await _signup(client)

    attempts = [
        _credentials(account, password="wrong-password"),
        _credentials(account, email="ghost@example.com"),
        _credentials(account, tenant_slug="no-such-workspace"),
        _credentials(account, tenant_slug=other["tenant_slug"]),
    ]
    responses = [await client.post(LOGIN, json=a) for a in attempts]

    assert {r.status_code for r in responses} == {401}
    assert len({r.text for r in responses}) == 1


async def test_missing_fields_are_rejected(client):
    response = await client.post(LOGIN, json={"email": "a@example.com"})
    assert response.status_code == 422
