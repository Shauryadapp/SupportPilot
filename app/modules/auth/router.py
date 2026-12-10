from fastapi import APIRouter, HTTPException, status

from app.modules.auth.dependencies import CurrentUser
from app.modules.auth.schemas import (
    LoginRequest,
    LoginResponse,
    MeResponse,
    SignupRequest,
    SignupResponse,
)
from app.modules.auth.service import (
    EmailTakenError,
    InvalidCredentialsError,
    SlugTakenError,
    authenticate,
    get_profile,
    register_tenant_owner,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/signup", response_model=SignupResponse, status_code=status.HTTP_201_CREATED
)
async def signup(body: SignupRequest) -> SignupResponse:
    try:
        result = await register_tenant_owner(
            email=body.email,
            password=body.password,
            tenant_name=body.tenant_name,
            tenant_slug=body.tenant_slug,
        )
    except EmailTakenError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email is already registered")
    except SlugTakenError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Workspace URL is already taken")
    return SignupResponse(
        user_id=result.user_id,
        tenant_id=result.tenant_id,
        email=result.email,
        access_token=result.access_token,
    )


@router.post("/login", response_model=LoginResponse)
async def login(body: LoginRequest) -> LoginResponse:
    try:
        result = await authenticate(
            email=body.email,
            password=body.password,
            tenant_slug=body.tenant_slug,
        )
    except InvalidCredentialsError:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Invalid email, password or workspace",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return LoginResponse(
        user_id=result.user_id,
        tenant_id=result.tenant_id,
        role=result.role,
        access_token=result.access_token,
    )


@router.get("/me", response_model=MeResponse)
async def me(user: CurrentUser) -> MeResponse:
    """Who am I, and which workspace am I signed in to?"""
    try:
        profile = await get_profile(user)
    except InvalidCredentialsError:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return MeResponse(
        user_id=profile.user_id,
        email=profile.email,
        tenant_id=profile.tenant_id,
        tenant_name=profile.tenant_name,
        tenant_slug=profile.tenant_slug,
        role=profile.role,
    )
