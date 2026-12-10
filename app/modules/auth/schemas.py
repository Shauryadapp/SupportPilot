import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class SignupRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    tenant_name: str = Field(min_length=2, max_length=120)
    # lowercase letters, digits and single hyphens, e.g. "acme-support"
    tenant_slug: str = Field(
        min_length=3, max_length=63, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
    )


class SignupResponse(BaseModel):
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    email: EmailStr
    access_token: str
    token_type: str = "bearer"


class LoginRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    # The workspace to sign in to, e.g. "acme-support"
    tenant_slug: str = Field(min_length=1, max_length=63)


class LoginResponse(BaseModel):
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: str
    access_token: str
    token_type: str = "bearer"


class MeResponse(BaseModel):
    user_id: uuid.UUID
    email: EmailStr
    tenant_id: uuid.UUID
    tenant_name: str
    tenant_slug: str
    role: str
