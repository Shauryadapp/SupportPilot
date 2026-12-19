from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_JWT_SECRET = "dev-only-secret-change-me-in-production-0000"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # "development" or "production". Production refuses to start with the default secret.
    environment: str = "development"

    # Runtime connection (limited role, subject to row-level security)
    database_url: str = "postgresql+asyncpg://app_user:app_user@localhost:5432/app"
    # Privileged connection used only by Alembic migrations (owns the tables)
    migration_database_url: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5432/app"
    )
    # Set TESTING=true so each test gets fresh connections (no cross-loop pooling)
    testing: bool = False

    # Authentication
    jwt_secret: str = DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30


settings = Settings()
