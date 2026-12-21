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

    # Document ingestion
    embedding_provider: str = "fake"  # "fake" (offline, for tests/dev) or "gemini"
    gemini_api_key: str = ""
    gemini_embedding_model: str = "gemini-embedding-001"
    max_upload_bytes: int = 5_000_000
    max_pdf_pages: int = 200
    max_chunks_per_document: int = 500
    max_documents_per_tenant: int = 50

    # Answers (retrieval + LLM)
    llm_provider: str = "fake"  # "fake" (offline, for tests/dev) or "gemini"
    gemini_llm_model: str = ""  # copy a model id from Google AI Studio
    retrieval_top_k: int = 5
    # Chunks scoring below this cosine similarity are ignored. Tune it with real data.
    min_similarity: float = 0.0
    # Search and ask requests allowed per workspace per minute (protects API quota).
    ai_requests_per_minute: int = 20

    # Authentication
    jwt_secret: str = DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30


settings = Settings()
