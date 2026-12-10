import uuid
from datetime import timedelta
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.security import TokenData, create_access_token
from app.main import app
from app.models import Role
from app.modules.auth.dependencies import require_roles

SIGNUP = "/api/v1/auth/signup"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"


@pytest.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _signup(client) -> dict:
    unique = uuid.uuid4().hex[:10]
    payload = {
        "email": f"user-{unique}@example.com",
        "password": "a-good-password",
        "tenant_name": f"Workspace {unique}",
        "tenant_slug": f"acme-{unique}",
    }
    response = await client.post(SIGNUP, json=payload)
    assert response.status_code == 201
    return {**payload, **response.json()}


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# --- GET /auth/me ------------------------------------------------------------


async def test_me_returns_the_signed_in_profile(client):
    account = await _signup(client)

    response = await client.get(ME, headers=_bearer(account["access_token"]))

    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == account["user_id"]
    assert body["email"] == account["email"]
    assert body["tenant_id"] == account["tenant_id"]
    assert body["tenant_name"] == account["tenant_name"]
    assert body["tenant_slug"] == account["tenant_slug"]
    assert body["role"] == "owner"


async def test_token_from_login_works_too(client):
    account = await _signup(client)
    login = await client.post(
        LOGIN,
        json={
            "email": account["email"],
            "password": account["password"],
            "tenant_slug": account["tenant_slug"],
        },
    )

    response = await client.get(ME, headers=_bearer(login.json()["access_token"]))

    assert response.status_code == 200
    assert response.json()["email"] == account["email"]


async def test_each_user_only_sees_their_own_workspace(client):
    alice = await _signup(client)
    bob = await _signup(client)

    alice_me = (await client.get(ME, headers=_bearer(alice["access_token"]))).json()
    bob_me = (await client.get(ME, headers=_bearer(bob["access_token"]))).json()

    assert alice_me["tenant_id"] == alice["tenant_id"]
    assert bob_me["tenant_id"] == bob["tenant_id"]
    assert alice_me["tenant_id"] != bob_me["tenant_id"]


async def test_missing_token_is_rejected(client):
    response = await client.get(ME)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


async def test_wrong_auth_scheme_is_rejected(client):
    response = await client.get(ME, headers={"Authorization": "Basic abc123"})
    assert response.status_code == 401


async def test_garbage_token_is_rejected(client):
    response = await client.get(ME, headers=_bearer("not.a.token"))
    assert response.status_code == 401


async def test_expired_token_is_rejected(client):
    account = await _signup(client)
    expired = create_access_token(
        uuid.UUID(account["user_id"]),
        uuid.UUID(account["tenant_id"]),
        "owner",
        expires_delta=timedelta(seconds=-5),
    )
    response = await client.get(ME, headers=_bearer(expired))
    assert response.status_code == 401


async def test_valid_token_without_a_membership_is_rejected(client):
    """A correctly signed token is not enough: the user must still belong."""
    account = await _signup(client)
    stranger = create_access_token(
        uuid.uuid4(), uuid.UUID(account["tenant_id"]), "owner"
    )

    response = await client.get(ME, headers=_bearer(stranger))

    assert response.status_code == 401


# --- require_roles -----------------------------------------------------------


def _role_app() -> FastAPI:
    role_app = FastAPI()

    @role_app.get("/admin-only")
    async def admin_only(
        user: Annotated[TokenData, Depends(require_roles(Role.owner, Role.admin))],
    ) -> dict[str, str]:
        return {"role": user.role}

    return role_app


@pytest.fixture
async def role_client():
    async with AsyncClient(
        transport=ASGITransport(app=_role_app()), base_url="http://test"
    ) as c:
        yield c


@pytest.mark.parametrize("role", ["owner", "admin"])
async def test_allowed_roles_get_through(role_client, role):
    token = create_access_token(uuid.uuid4(), uuid.uuid4(), role)
    response = await role_client.get("/admin-only", headers=_bearer(token))
    assert response.status_code == 200
    assert response.json() == {"role": role}


async def test_other_roles_are_forbidden(role_client):
    token = create_access_token(uuid.uuid4(), uuid.uuid4(), "agent")
    response = await role_client.get("/admin-only", headers=_bearer(token))
    assert response.status_code == 403


async def test_role_check_still_requires_authentication(role_client):
    response = await role_client.get("/admin-only")
    assert response.status_code == 401
