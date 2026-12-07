import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.security import decode_access_token
from app.db.session import SessionLocal, tenant_session
from app.main import app
from app.models import Membership, Role, User

URL = "/api/v1/auth/signup"


@pytest.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


def _payload(**overrides) -> dict:
    unique = uuid.uuid4().hex[:10]
    data = {
        "email": f"owner-{unique}@example.com",
        "password": "a-good-password",
        "tenant_name": "Acme Support",
        "tenant_slug": f"acme-{unique}",
    }
    data.update(overrides)
    return data


async def test_signup_creates_owner_and_returns_working_token(client):
    response = await client.post(URL, json=_payload())

    assert response.status_code == 201
    body = response.json()
    token = decode_access_token(body["access_token"])
    assert str(token.user_id) == body["user_id"]
    assert str(token.tenant_id) == body["tenant_id"]
    assert token.role == "owner"

    # The owner membership exists and is visible inside its own tenant.
    async with tenant_session(token.tenant_id) as session:
        memberships = (await session.scalars(select(Membership))).all()
    assert len(memberships) == 1
    assert memberships[0].user_id == token.user_id
    assert memberships[0].role == Role.owner


async def test_password_is_stored_hashed(client):
    payload = _payload()
    response = await client.post(URL, json=payload)
    user_id = uuid.UUID(response.json()["user_id"])

    async with SessionLocal() as session:
        stored = await session.scalar(
            select(User.password_hash).where(User.id == user_id)
        )

    assert stored != payload["password"]
    assert stored.startswith("$argon2")


async def test_duplicate_email_is_rejected_case_insensitively(client):
    unique = uuid.uuid4().hex[:10]
    first = _payload(email=f"Someone.Mixed.{unique}@Example.com")
    assert (await client.post(URL, json=first)).status_code == 201

    second = _payload(email=f"someone.mixed.{unique}@example.com")
    response = await client.post(URL, json=second)

    assert response.status_code == 409


async def test_duplicate_workspace_slug_is_rejected(client):
    first = _payload()
    assert (await client.post(URL, json=first)).status_code == 201

    second = _payload(tenant_slug=first["tenant_slug"])
    response = await client.post(URL, json=second)

    assert response.status_code == 409


@pytest.mark.parametrize(
    "overrides",
    [
        {"email": "not-an-email"},
        {"password": "short"},
        {"tenant_slug": "Has Spaces"},
        {"tenant_slug": "UPPERCASE"},
        {"tenant_slug": "ab"},
        {"tenant_name": ""},
    ],
)
async def test_invalid_input_is_rejected(client, overrides):
    response = await client.post(URL, json=_payload(**overrides))
    assert response.status_code == 422
