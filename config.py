from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Runtime connection (limited role, subject to row-level security)
    database_url: str = "postgresql+asyncpg://app_user:app_user@localhost:5432/app"
    # Set TESTING=true so each test gets fresh connections (no cross-loop pooling)
    testing: bool = False


settings = Settings()
