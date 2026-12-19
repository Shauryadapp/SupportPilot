import uuid

from httpx import AsyncClient

from app.core.security import create_access_token
from app.db.session import SessionLocal, tenant_session
from app.models import Membership, Role, Tenant, User


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def signup_account(client: AsyncClient) -> dict:
    """Create a fresh workspace with an owner. Returns credentials, ids and token."""
    unique = uuid.uuid4().hex[:10]
    payload = {
        "email": f"user-{unique}@example.com",
        "password": "a-good-password",
        "tenant_name": f"Workspace {unique}",
        "tenant_slug": f"acme-{unique}",
    }
    response = await client.post("/api/v1/auth/signup", json=payload)
    assert response.status_code == 201, response.text
    return {**payload, **response.json()}


async def add_member(tenant_id: uuid.UUID | str, role: Role) -> dict:
    """Add another member with the given role straight in the database.

    Returns their user id and a valid token for the workspace.
    """
    tenant_id = uuid.UUID(str(tenant_id))
    user_id = uuid.uuid4()
    async with SessionLocal() as session, session.begin():
        session.add(
            User(
                id=user_id,
                email=f"{user_id.hex[:12]}@example.com",
                password_hash="not-a-real-hash",
            )
        )
    async with tenant_session(tenant_id) as session:
        session.add(Membership(tenant_id=tenant_id, user_id=user_id, role=role))
    return {
        "user_id": user_id,
        "token": create_access_token(user_id, tenant_id, role.value),
    }


async def make_tenant(name: str = "t") -> uuid.UUID:
    """Create a bare tenant (no users) and return its id."""
    async with SessionLocal() as session, session.begin():
        tenant = Tenant(name=name, slug=f"{name}-{uuid.uuid4().hex[:10]}")
        session.add(tenant)
    return tenant.id
