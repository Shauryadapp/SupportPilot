import asyncio
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal, set_tenant_context
from app.models import Membership, Role, Tenant, User


class EmailTakenError(Exception):
    pass


class SlugTakenError(Exception):
    pass


@dataclass(frozen=True)
class SignupResult:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    access_token: str


async def register_tenant_owner(
    *, email: str, password: str, tenant_name: str, tenant_slug: str
) -> SignupResult:
    """Create a user, a tenant and an owner membership in one transaction."""
    email = email.strip().lower()
    # Argon2 is deliberately slow; keep it off the event loop.
    password_hash = await asyncio.to_thread(hash_password, password)

    try:
        async with SessionLocal() as session, session.begin():
            if await session.scalar(select(User.id).where(User.email == email)):
                raise EmailTakenError
            if await session.scalar(
                select(Tenant.id).where(Tenant.slug == tenant_slug)
            ):
                raise SlugTakenError

            tenant = Tenant(name=tenant_name, slug=tenant_slug)
            user = User(email=email, password_hash=password_hash)
            session.add_all([tenant, user])
            await session.flush()

            # memberships is protected by Row-Level Security, so the tenant must
            # be set before the owner membership can be written.
            await set_tenant_context(session, tenant.id)
            session.add(
                Membership(tenant_id=tenant.id, user_id=user.id, role=Role.owner)
            )
    except IntegrityError as exc:
        # Lost a race with a concurrent signup for the same email or slug.
        raise EmailTakenError from exc

    token = create_access_token(user.id, tenant.id, Role.owner.value)
    return SignupResult(
        user_id=user.id, tenant_id=tenant.id, email=email, access_token=token
    )
