import pytest

from app.core.config import DEFAULT_JWT_SECRET, settings
from app.main import check_settings


def _set(monkeypatch, **values):
    for name, value in values.items():
        monkeypatch.setattr(settings, name, value)


def test_development_defaults_are_allowed(monkeypatch):
    _set(monkeypatch, environment="development", embedding_provider="fake")
    check_settings()


def test_production_refuses_the_default_jwt_secret(monkeypatch):
    _set(
        monkeypatch,
        environment="production",
        jwt_secret=DEFAULT_JWT_SECRET,
        embedding_provider="gemini",
        gemini_api_key="key",
    )
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        check_settings()


def test_production_refuses_the_fake_embedding_provider(monkeypatch):
    _set(
        monkeypatch,
        environment="production",
        jwt_secret="a-strong-secret-that-is-long-enough-0000",
        embedding_provider="fake",
    )
    with pytest.raises(RuntimeError, match="EMBEDDING_PROVIDER"):
        check_settings()


def test_gemini_without_a_key_is_refused(monkeypatch):
    _set(
        monkeypatch,
        environment="development",
        embedding_provider="gemini",
        gemini_api_key="",
    )
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        check_settings()


def test_production_with_real_settings_is_allowed(monkeypatch):
    _set(
        monkeypatch,
        environment="production",
        jwt_secret="a-strong-secret-that-is-long-enough-0000",
        embedding_provider="gemini",
        gemini_api_key="a-key",
    )
    check_settings()
