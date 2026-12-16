from functools import lru_cache
from pathlib import Path

from pydantic import Field, IPvAnyNetwork, TypeAdapter, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "yeseung-portfolio"
    debug: bool = False
    cors_origins: list[str] = ["http://localhost:3000"]

    neo4j_uri: str | None = None
    neo4j_username: str | None = None
    neo4j_password: str | None = None
    neo4j_connection_timeout_seconds: float = 15.0

    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    groq_api_key: str | None = None
    telegram_bot_token: str | None = None

    llm_provider: str | None = None
    llm_model: str | None = None
    admin_trace_token: str | None = None
    # Unset for evaluation tools. The chat route copies its own limit here.
    llm_timeout_seconds: float | None = None
    # Model load (about 8 s) plus this stays under the 30 s browser limit.
    chat_llm_timeout_seconds: float = Field(default=15.0, ge=10, le=20)

    chat_rate_limit_per_minute: int = Field(default=5, ge=1)
    chat_rate_limit_per_hour: int = Field(default=30, ge=1)
    # JSON list of proxy addresses or networks whose X-Forwarded-For is read.
    trusted_proxy_ips: list[str] = []

    # Shared only with the edge Worker. When set, every path except /health
    # needs it, and the visitor address is read from the Worker's header.
    edge_proxy_secret: str | None = Field(default=None, min_length=32)
    # Loads BGE-M3 in the background at startup instead of on the first chat.
    embedding_preload: bool = False

    inquiry_retention_days: int = Field(default=90, ge=1)
    inquiry_auto_delete: bool = False
    chat_query_retention_days: int = Field(default=90, ge=1)

    @field_validator("edge_proxy_secret", mode="before")
    @classmethod
    def _blank_secret(cls, value: str | None) -> str | None:
        return value or None

    @field_validator("trusted_proxy_ips")
    @classmethod
    def _proxy_networks(cls, value: list[str]) -> list[str]:
        for item in value:
            TypeAdapter(IPvAnyNetwork).validate_python(item)
        return value

    def neo4j_configured(self) -> bool:
        return bool(self.neo4j_uri and self.neo4j_username and self.neo4j_password)

    def llm_configured(self) -> bool:
        return bool(self.llm_provider and self.llm_model)


@lru_cache
def get_settings() -> Settings:
    return Settings()