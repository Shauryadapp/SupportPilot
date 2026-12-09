"""FastAPI dependencies that turn a bearer token into an authenticated user."""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.security import TokenData, TokenError, decode_access_token
from app.models import Role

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
    """Return the user, tenant and role from a valid bearer token, or raise 401."""
    if credentials is None:
        raise _unauthorized()
    try:
        return decode_access_token(credentials.credentials)
    except TokenError:
        raise _unauthorized() from None


CurrentUser = Annotated[TokenData, Depends(get_current_user)]


def require_roles(*roles: Role) -> Callable[..., Awaitable[TokenData]]:
    """Build a dependency that only lets users with one of the given roles through."""
    allowed = {role.value for role in roles}

    async def checker(user: CurrentUser) -> TokenData:
        if user.role not in allowed:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "You do not have permission to do that"
            )
        return user

    return checker
