from functools import lru_cache
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    rescue_api_key: str = Field(default="plr_dev_only_change_me", alias="RESCUE_API_KEY")
    auth_secret: str = Field(default="dev-only-auth-secret-change-me", alias="AUTH_SECRET")

    postgres_user: str = Field(default="rescue", alias="POSTGRES_USER")
    postgres_password: str = Field(default="rescue", alias="POSTGRES_PASSWORD")
    postgres_db: str = Field(default="promptlayer_rescue", alias="POSTGRES_DB")
    postgres_host: str = Field(default="127.0.0.1", alias="POSTGRES_HOST")
    postgres_port: int = Field(default=5432, alias="POSTGRES_PORT")
    database_url: Optional[str] = Field(default=None, alias="DATABASE_URL")

    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")

    default_openai_model: str = Field(default="gpt-4o-mini", alias="DEFAULT_OPENAI_MODEL")
    default_anthropic_model: str = Field(
        default="claude-3-5-haiku-latest", alias="DEFAULT_ANTHROPIC_MODEL"
    )
    default_gemini_model: str = Field(default="gemini-2.0-flash", alias="DEFAULT_GEMINI_MODEL")

    app_host: str = Field(default="0.0.0.0", alias="APP_HOST")
    app_port: int = Field(default=8080, alias="APP_PORT")

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def mode_b_enabled(self) -> bool:
        return bool(
            self.openai_api_key.strip()
            or self.anthropic_api_key.strip()
            or self.gemini_api_key.strip()
        )

    def provider_key(self, provider: str) -> str:
        mapping = {
            "openai": self.openai_api_key,
            "anthropic": self.anthropic_api_key,
            "gemini": self.gemini_api_key,
            "google": self.gemini_api_key,
        }
        return (mapping.get(provider.lower()) or "").strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()
