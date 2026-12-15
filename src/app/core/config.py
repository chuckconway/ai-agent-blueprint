"""Application configuration via environment variables and .env file."""

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for the AI Agent Blueprint application.

    Values are loaded from environment variables and .env file.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # App
    # "development" allows the published login and secret. The API won't start with them in "production".
    environment: Literal["development", "production"] = "production"
    app_name: str = "AI Agent Blueprint"
    debug: bool = False

    # Database
    database_url: str = "postgresql+asyncpg://app:app@localhost:5432/app"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Auth
    auth_provider: str = "dev"  # see app/api/auth/factory.py
    jwt_secret_key: str = "change-me-in-production"  # noqa: S105 - placeholder for local development
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24  # 24 hours

    # LLM
    llm_provider: str = "anthropic"  # anthropic, openai, google
    llm_model: str = "claude-sonnet-5-5"
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    google_api_key: str = ""


def get_settings() -> Settings:
    """Return the application settings singleton."""
    return Settings()
