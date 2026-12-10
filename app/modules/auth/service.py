import asyncio
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.security import (
    TokenData,
    create_access_token,
    hash_password,
    verify_password,
)
from app.db.session import SessionLocal, set_tenant_context, tenant_session
from app.models import Membership, Role, Tenant, User

# Verified against when the email is unknown, so "no such user" and "wrong
# password" take about the same time and cannot be told apart by timing.
_DUMMY_HASH = hash_password("timing-equalizer-not-a-real-password")


class EmailTakenError(Exception):
    pass


class SlugTakenError(Exception):
    pass


class InvalidCredentialsError(Exception):
    """Wrong email, wrong password, unknown workspace, or not a member.

    One error for all of them on purpose: callers must not learn which part failed.
    """


@dataclass(frozen=True)
class SignupResult:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    access_token: str


@dataclass(frozen=True)
class LoginResult:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: str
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


async def authenticate(*, email: str, password: str, tenant_slug: str) -> LoginResult:
    """Check credentials for one workspace and issue a token for it."""
    email = email.strip().lower()
    slug = tenant_slug.strip().lower()

    # users and tenants are global tables, so no tenant context is needed yet.
    async with SessionLocal() as session, session.begin():
        user = await session.scalar(select(User).where(User.email == email))
        tenant = await session.scalar(select(Tenant).where(Tenant.slug == slug))

    stored_hash = user.password_hash if user else _DUMMY_HASH
    password_ok = await asyncio.to_thread(verify_password, password, stored_hash)
    if user is None or tenant is None or not password_ok:
        raise InvalidCredentialsError

    # Now that the tenant is known, Row-Level Security lets us read memberships.
    async with tenant_session(tenant.id) as session:
        membership = await session.scalar(
            select(Membership).where(Membership.user_id == user.id)
        )
    if membership is None:
        raise InvalidCredentialsError

    token = create_access_token(user.id, tenant.id, membership.role.value)
    return LoginResult(
        user_id=user.id,
        tenant_id=tenant.id,
        role=membership.role.value,
        access_token=token,
    )


@dataclass(frozen=True)
class Profile:
    user_id: uuid.UUID
    email: str
    tenant_id: uuid.UUID
    tenant_name: str
    tenant_slug: str
    role: str


async def get_profile(token: TokenData) -> Profile:
    """Load the signed-in user's profile, re-checking that they still belong.

    A valid signature is not enough: the membership must still exist, and the role
    reported is the one stored now, not the one frozen into the token.
    """
    async with tenant_session(token.tenant_id) as session:
        membership = await session.scalar(
            select(Membership).where(Membership.user_id == token.user_id)
        )
        user = await session.get(User, token.user_id)
        tenant = await session.get(Tenant, token.tenant_id)

    if membership is None or user is None or tenant is None:
        raise InvalidCredentialsError

    return Profile(
        user_id=user.id,
        email=user.email,
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        tenant_slug=tenant.slug,
        role=membership.role.value,
    )
