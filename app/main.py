from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import DEFAULT_JWT_SECRET, settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if (
        settings.environment == "production"
        and settings.jwt_secret == DEFAULT_JWT_SECRET
    ):
        raise RuntimeError("JWT_SECRET must be set to a strong secret in production")
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="SupportPilot", version="0.2.0", lifespan=lifespan)

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
