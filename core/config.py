"""Typed settings loaded from environment variables and .env."""

from functools import lru_cache
from pathlib import Path
from typing import Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App configuration. Fields match ARCHITECTURE.md section 10."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ollama_base_url: str = "http://localhost:11434"
    ollama_chat_model: str = ""
    ollama_embed_model: str = ""
    chunk_size: int = Field(default=1000, gt=0)
    chunk_overlap: int = Field(default=150, ge=0)
    top_k: int = Field(default=4, ge=1)
    temperature: float = Field(default=0.1, ge=0)
    max_file_mb: int = Field(default=50, gt=0)
    data_dir: Path = Path("./data")
    # Unlocks documents tagged confidential. Not set means nothing can be tagged.
    app_password: SecretStr | None = None
    unlock_max_tries: int = Field(default=5, ge=1)
    unlock_lockout_minutes: float = Field(default=15, gt=0)
    idle_lock_minutes: float = Field(default=15, gt=0)
    delete_confidential_on_end: bool = False

    @field_validator("app_password", mode="before")
    @classmethod
    def _blank_password_is_none(cls, value: object) -> object:
        # Only spaces is a slip in .env, not a password anyone chose.
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _overlap_below_chunk_size(self) -> Self:
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP must be smaller than CHUNK_SIZE")
        return self


@lru_cache
def get_settings() -> Settings:
    """Read the settings once and cache them."""
    return Settings()
