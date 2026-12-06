import uuid
from datetime import timedelta

import jwt
import pytest

from app.core.config import settings
from app.core.security import (
    TokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_password_hash_verifies():
    hashed = hash_password("correct horse battery staple")
    assert hashed != "correct horse battery staple"
    assert verify_password("correct horse battery staple", hashed)


def test_wrong_password_is_rejected():
    hashed = hash_password("right-password")
    assert not verify_password("wrong-password", hashed)


def test_garbage_hash_is_rejected_not_crashing():
    assert not verify_password("anything", "not-a-real-hash")


def test_same_password_gets_different_hashes():
    assert hash_password("same") != hash_password("same")


def test_token_round_trip():
    user_id, tenant_id = uuid.uuid4(), uuid.uuid4()
    token = create_access_token(user_id, tenant_id, "admin")

    data = decode_access_token(token)

    assert data.user_id == user_id
    assert data.tenant_id == tenant_id
    assert data.role == "admin"


def test_expired_token_is_rejected():
    token = create_access_token(
        uuid.uuid4(), uuid.uuid4(), "agent", expires_delta=timedelta(seconds=-5)
    )
    with pytest.raises(TokenError):
        decode_access_token(token)


def test_tampered_token_is_rejected():
    token = create_access_token(uuid.uuid4(), uuid.uuid4(), "agent")
    with pytest.raises(TokenError):
        decode_access_token(token[:-2] + "xx")


def test_token_signed_with_other_secret_is_rejected():
    forged = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "tid": str(uuid.uuid4()),
            "role": "owner",
            "exp": 9999999999,
        },
        "some-other-secret-that-is-long-enough-0000",
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(TokenError):
        decode_access_token(forged)


def test_garbage_token_is_rejected():
    with pytest.raises(TokenError):
        decode_access_token("definitely.not.a-token")
