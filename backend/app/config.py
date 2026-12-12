"""Application settings, loaded from environment variables (see .env.example).

Secrets are never hardcoded. Every value here has a safe local-development
default except where noted.
"""

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Belgian Housing Legal AI"
    app_env: str = Field(default="development", description="development | test | production")
    log_level: str = "INFO"

    # PostgreSQL
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "legal_ai"
    postgres_user: str = "legal_ai"
    postgres_password: SecretStr = SecretStr("change-me-local-only")

    # Qdrant
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: SecretStr | None = None
    qdrant_collection: str = "legal_chunks"
    qdrant_collection_version: int = 1

    # Embeddings (Phase 3). BGE-M3 dense output is 1024-dimensional.
    embedding_model: str = "BAAI/bge-m3"
    embedding_dimension: int = 1024

    # Health checks
    health_check_timeout_seconds: float = 2.0

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password.get_secret_value()}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def qdrant_physical_collection(self) -> str:
        """Versioned physical collection name; `qdrant_collection` is an alias to it.

        Re-embedding with a new model creates `legal_chunks_v2`, then the alias is
        switched atomically, so retrieval never sees a half-built index.
        """
        return f"{self.qdrant_collection}_v{self.qdrant_collection_version}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
