import pytest

from app.core.config import DEFAULT_JWT_SECRET, settings
from app.main import check_settings

STRONG_SECRET = "a-strong-secret-that-is-long-enough-0000"


def _set(monkeypatch, **values):
    for name, value in values.items():
        monkeypatch.setattr(settings, name, value)


def _production(monkeypatch, **overrides):
    """A fully valid production configuration, with optional overrides."""
    values = {
        "environment": "production",
        "jwt_secret": STRONG_SECRET,
        "embedding_provider": "gemini",
        "llm_provider": "gemini",
        "gemini_api_key": "a-key",
        "gemini_llm_model": "some-model",
    }
    values.update(overrides)
    _set(monkeypatch, **values)


def test_development_defaults_are_allowed(monkeypatch):
    _set(
        monkeypatch,
        environment="development",
        embedding_provider="fake",
        llm_provider="fake",
    )
    check_settings()


def test_production_with_real_settings_is_allowed(monkeypatch):
    _production(monkeypatch)
    check_settings()


def test_production_refuses_the_default_jwt_secret(monkeypatch):
    _production(monkeypatch, jwt_secret=DEFAULT_JWT_SECRET)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        check_settings()


def test_production_refuses_the_fake_embedding_provider(monkeypatch):
    _production(monkeypatch, embedding_provider="fake")
    with pytest.raises(RuntimeError, match="EMBEDDING_PROVIDER"):
        check_settings()


def test_production_refuses_the_fake_llm_provider(monkeypatch):
    _production(monkeypatch, llm_provider="fake")
    with pytest.raises(RuntimeError, match="LLM_PROVIDER"):
        check_settings()


@pytest.mark.parametrize("provider_setting", ["embedding_provider", "llm_provider"])
def test_gemini_without_a_key_is_refused(monkeypatch, provider_setting):
    _set(
        monkeypatch,
        environment="development",
        embedding_provider="fake",
        llm_provider="fake",
        gemini_api_key="",
        gemini_llm_model="some-model",
    )
    monkeypatch.setattr(settings, provider_setting, "gemini")
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        check_settings()


def test_gemini_llm_without_a_model_is_refused(monkeypatch):
    _set(
        monkeypatch,
        environment="development",
        embedding_provider="fake",
        llm_provider="gemini",
        gemini_api_key="a-key",
        gemini_llm_model="",
    )
    with pytest.raises(RuntimeError, match="GEMINI_LLM_MODEL"):
        check_settings()
