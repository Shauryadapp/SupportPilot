from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import DEFAULT_JWT_SECRET, settings
from app.modules.auth.router import router as auth_router
from app.modules.tickets.router import router as tickets_router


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

    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(tickets_router, prefix="/api/v1")

    return app


app = create_app()
