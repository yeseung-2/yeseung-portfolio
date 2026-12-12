from functools import lru_cache
from pathlib import Path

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

    def neo4j_configured(self) -> bool:
        return bool(self.neo4j_uri and self.neo4j_username and self.neo4j_password)

    def llm_configured(self) -> bool:
        return bool(self.llm_provider and self.llm_model)


@lru_cache
def get_settings() -> Settings:
    return Settings()