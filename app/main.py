from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import DEFAULT_JWT_SECRET, settings
from app.modules.auth.router import router as auth_router
from app.modules.documents.router import router as documents_router
from app.modules.knowledge.router import router as knowledge_router
from app.modules.tickets.router import router as tickets_router


def check_settings() -> None:
    """Refuse to start with settings that are unsafe or incomplete."""
    if settings.environment == "production":
        if settings.jwt_secret == DEFAULT_JWT_SECRET:
            raise RuntimeError(
                "JWT_SECRET must be set to a strong secret in production"
            )
        if settings.embedding_provider == "fake":
            raise RuntimeError("EMBEDDING_PROVIDER must not be 'fake' in production")
        if settings.llm_provider == "fake":
            raise RuntimeError("LLM_PROVIDER must not be 'fake' in production")
    uses_gemini = "gemini" in (settings.embedding_provider, settings.llm_provider)
    if uses_gemini and not settings.gemini_api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is required when a Gemini provider is selected"
        )
    if settings.llm_provider == "gemini" and not settings.gemini_llm_model:
        raise RuntimeError("GEMINI_LLM_MODEL is required when LLM_PROVIDER=gemini")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    check_settings()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="SupportPilot", version="0.3.0", lifespan=lifespan)

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(tickets_router, prefix="/api/v1")
    app.include_router(documents_router, prefix="/api/v1")
    app.include_router(knowledge_router, prefix="/api/v1")

    return app


app = create_app()
