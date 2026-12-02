"""App settings, read from environment variables or backend/.env (prefix RV_)."""

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="RV_", extra="ignore")

    # SQLite works with zero setup; docker-compose sets a PostgreSQL URL.
    database_url: str = "sqlite:///./repo_visual.db"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # Limits for untrusted repos
    max_repo_size_kb: int = 200_000  # as reported by the GitHub API
    max_files: int = 20_000
    max_total_bytes: int = 300_000_000
    clone_timeout_s: int = 120

    # AI explanations (Milestone 11). Without a key the rest of the app still works.
    anthropic_api_key: str | None = Field(
        default=None, validation_alias=AliasChoices("RV_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY")
    )
    anthropic_model: str = "claude-sonnet-5-5"


settings = Settings()
