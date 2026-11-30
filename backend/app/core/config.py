"""Application configuration and operational limits for the Codebase Intelligence Platform."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _split_csv(value: object) -> list[str]:
    """Parse a comma-separated string or sequence into stripped non-empty strings."""
    if value is None:
        return []
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    raise ValueError("Expected a comma-separated string or list of strings.")


class Settings(BaseSettings):
    """Typed, secret-safe runtime configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Codebase Intelligence Platform"
    app_version: str = "0.1.0"
    app_env: Literal["development", "test", "production"] = "development"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    log_level: str = "INFO"

    # Network / local security boundaries
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://127.0.0.1:5173", "http://localhost:5173"]
    )
    allowed_local_roots: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # Persistence & vector store
    database_url: SecretStr = Field(default=SecretStr(""))
    chroma_persist_dir: str = "./data/chroma"
    chroma_collection_prefix: str = "codeintel"

    # Local embeddings (CPU target)
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_model_revision: str = ""
    embedding_dimension: int = Field(default=384, ge=1)
    embedding_normalize: bool = True
    embedding_device: str = "cpu"

    # External LLM provider (disabled unless explicitly permitted)
    groq_model: str = "openai/gpt-oss-120b"
    groq_api_key: SecretStr = Field(default=SecretStr(""))
    allow_external_llm: bool = False
    provider_timeout_seconds: int = Field(default=30, ge=1, le=300)

    # Operational caps
    max_files: int = Field(default=2000, ge=1)
    max_file_bytes: int = Field(default=524_288, ge=1)
    max_total_bytes: int = Field(default=52_428_800, ge=1)
    default_search_hits: int = Field(default=10, ge=1, le=20)
    max_search_hits: int = Field(default=20, ge=1, le=100)
    max_tool_rounds: int = Field(default=6, ge=1, le=20)
    max_chat_history_messages: int = Field(default=20, ge=0, le=100)
    max_chat_message_chars: int = Field(default=4000, ge=100, le=32_000)

    @field_validator("cors_origins", "allowed_local_roots", mode="before")
    @classmethod
    def _parse_csv_list(cls, value: object) -> list[str]:
        return _split_csv(value)

    @model_validator(mode="after")
    def _validate_default_hits(self) -> Settings:
        if self.default_search_hits > self.max_search_hits:
            raise ValueError("default_search_hits cannot exceed max_search_hits.")
        return self

    def secret_values(self) -> list[str]:
        """Return non-empty secret strings so loggers and error handlers can redact them."""
        secrets: list[str] = []
        candidates = (
            self.groq_api_key.get_secret_value(),
            self.database_url.get_secret_value(),
        )
        for candidate in candidates:
            if candidate:
                secrets.append(candidate)
        return secrets

    def safe_summary(self) -> dict[str, object]:
        """Return non-sensitive runtime settings for diagnostics."""
        return {
            "app_name": self.app_name,
            "app_version": self.app_version,
            "app_env": self.app_env,
            "embedding_model": self.embedding_model,
            "embedding_dimension": self.embedding_dimension,
            "embedding_normalize": self.embedding_normalize,
            "embedding_device": self.embedding_device,
            "groq_model": self.groq_model,
            "allow_external_llm": self.allow_external_llm,
            "database_configured": bool(self.database_url.get_secret_value().strip()),
            "groq_api_key_configured": bool(self.groq_api_key.get_secret_value().strip()),
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
