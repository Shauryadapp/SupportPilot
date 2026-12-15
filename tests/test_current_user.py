import uuid
from datetime import timedelta
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.core.security import TokenData, create_access_token
from app.db.session import tenant_session
from app.main import app
from app.models import Membership, Role
from app.modules.auth.dependencies import require_roles
from tests.helpers import add_member, bearer, signup_account

LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"


@pytest.fixture
async def client():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


# --- GET /auth/me ------------------------------------------------------------


async def test_me_returns_the_signed_in_profile(client):
    account = await signup_account(client)

    response = await client.get(ME, headers=bearer(account["access_token"]))

    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == account["user_id"]
    assert body["email"] == account["email"]
    assert body["tenant_id"] == account["tenant_id"]
    assert body["tenant_name"] == account["tenant_name"]
    assert body["tenant_slug"] == account["tenant_slug"]
    assert body["role"] == "owner"


async def test_token_from_login_works_too(client):
    account = await signup_account(client)
    login = await client.post(
        LOGIN,
        json={
            "email": account["email"],
            "password": account["password"],
            "tenant_slug": account["tenant_slug"],
        },
    )

    response = await client.get(ME, headers=bearer(login.json()["access_token"]))

    assert response.status_code == 200
    assert response.json()["email"] == account["email"]


async def test_each_user_only_sees_their_own_workspace(client):
    alice = await signup_account(client)
    bob = await signup_account(client)

    alice_me = (await client.get(ME, headers=bearer(alice["access_token"]))).json()
    bob_me = (await client.get(ME, headers=bearer(bob["access_token"]))).json()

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
    response = await client.get(ME, headers=bearer("not.a.token"))
    assert response.status_code == 401


async def test_expired_token_is_rejected(client):
    account = await signup_account(client)
    expired = create_access_token(
        uuid.UUID(account["user_id"]),
        uuid.UUID(account["tenant_id"]),
        "owner",
        expires_delta=timedelta(seconds=-5),
    )
    response = await client.get(ME, headers=bearer(expired))
    assert response.status_code == 401


async def test_valid_token_without_a_membership_is_rejected(client):
    """A correctly signed token is not enough: the user must still belong."""
    account = await signup_account(client)
    stranger = create_access_token(
        uuid.uuid4(), uuid.UUID(account["tenant_id"]), "owner"
    )

    response = await client.get(ME, headers=bearer(stranger))

    assert response.status_code == 401


# --- require_roles (checks the database, not just the token) -----------------


def _role_app() -> FastAPI:
    role_app = FastAPI()

    @role_app.get("/admin-only")
    async def admin_only(
        member: Annotated[TokenData, Depends(require_roles(Role.owner, Role.admin))],
    ) -> dict[str, str]:
        return {"role": member.role}

    return role_app


@pytest.fixture
async def role_client():
    async with AsyncClient(
        transport=ASGITransport(app=_role_app()), base_url="http://test"
    ) as c:
        yield c


@pytest.mark.parametrize("role", [Role.owner, Role.admin])
async def test_allowed_roles_get_through(client, role_client, role):
    account = await signup_account(client)
    member = await add_member(account["tenant_id"], role)

    response = await role_client.get("/admin-only", headers=bearer(member["token"]))

    assert response.status_code == 200
    assert response.json() == {"role": role.value}


async def test_other_roles_are_forbidden(client, role_client):
    account = await signup_account(client)
    agent = await add_member(account["tenant_id"], Role.agent)

    response = await role_client.get("/admin-only", headers=bearer(agent["token"]))

    assert response.status_code == 403


async def test_role_comes_from_the_database_not_the_token(client, role_client):
    """An agent holding a token that claims 'owner' must still be treated as agent."""
    account = await signup_account(client)
    agent = await add_member(account["tenant_id"], Role.agent)
    inflated = create_access_token(
        agent["user_id"], uuid.UUID(account["tenant_id"]), "owner"
    )

    response = await role_client.get("/admin-only", headers=bearer(inflated))

    assert response.status_code == 403


async def test_removed_member_loses_access_immediately(client, role_client):
    account = await signup_account(client)
    admin = await add_member(account["tenant_id"], Role.admin)
    headers = bearer(admin["token"])
    assert (await role_client.get("/admin-only", headers=headers)).status_code == 200

    async with tenant_session(uuid.UUID(account["tenant_id"])) as session:
        await session.execute(
            delete(Membership).where(Membership.user_id == admin["user_id"])
        )

    # The token is still validly signed and unexpired, but the membership is gone.
    assert (await role_client.get("/admin-only", headers=headers)).status_code == 401


async def test_role_check_still_requires_authentication(role_client):
    response = await role_client.get("/admin-only")
    assert response.status_code == 401
