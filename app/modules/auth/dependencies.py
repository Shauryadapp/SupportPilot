"""FastAPI dependencies that turn a bearer token into an authenticated user."""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from app.core.security import TokenData, TokenError, decode_access_token
from app.db.session import tenant_session
from app.models import Membership, Role

# auto_error=False so a missing header gives our own consistent 401.
bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> TokenData:
    """Return the user, tenant and role from a valid bearer token, or raise 401.

    This only proves the token is genuine. It does not ask the database whether the
    user still belongs to the workspace; use ActiveMember for that.
    """
    if credentials is None:
        raise _unauthorized()
    try:
        return decode_access_token(credentials.credentials)
    except TokenError:
        raise _unauthorized() from None


CurrentUser = Annotated[TokenData, Depends(get_current_user)]


async def get_active_member(user: CurrentUser) -> TokenData:
    """Check the database: the user must still belong, and the role is the stored one.

    A removed member loses access on their very next request, and a demoted member is
    treated as demoted, instead of keeping the role frozen into an old token.
    """
    async with tenant_session(user.tenant_id) as session:
        role = await session.scalar(
            select(Membership.role).where(Membership.user_id == user.user_id)
        )
    if role is None:
        raise _unauthorized()
    return TokenData(user_id=user.user_id, tenant_id=user.tenant_id, role=role.value)


ActiveMember = Annotated[TokenData, Depends(get_active_member)]


def require_roles(*roles: Role) -> Callable[..., Awaitable[TokenData]]:
    """Build a dependency that only lets members with one of the given roles through."""
    allowed = {role.value for role in roles}

    async def checker(member: ActiveMember) -> TokenData:
        if member.role not in allowed:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "You do not have permission to do that"
            )
        return member

    return checker
