"""Process-wide settings, read from environment (12-factor). Secrets are never defaulted in prod."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="KELVIN_", env_file=".env", extra="ignore")

    env: str = "dev"  # dev | staging | prod
    database_url: str = "postgresql+psycopg://kelvin_app:kelvin_app@localhost:5432/kelvin"
    # Owner/migration connection (bypasses RLS). Used only by migrations, seeding and admin jobs.
    admin_database_url: str = "postgresql+psycopg://kelvin:kelvin@localhost:5432/kelvin"
    redis_url: str = "redis://localhost:6379/0"
    tenants_dir: Path = REPO_ROOT / "tenants"
    models_dir: Path = REPO_ROOT / "backend" / "models"
    data_dir: Path = REPO_ROOT / "data"
    mock_url: str = "http://localhost:9100"
    drop_dir: Path = REPO_ROOT / "data" / "drop"

    # Auth: HS256 for local dev; set jwks_url + issuer/audience for OIDC in staging/prod.
    jwt_secret: str = Field(default="dev-only-change-me-0123456789abcdef")
    jwt_issuer: str = "kelvin-dev"
    jwt_audience: str = "kelvin"
    jwks_url: str | None = None
    allow_dev_login: bool = True
    webhook_hmac_secret: str = "dev-webhook-secret"

    # LLM provider credentials (optional). Absent => provider reported unavailable.
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-sonnet-4-5"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4.1-mini"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"
    llm_timeout_s: float = 20.0

    rate_limit_per_minute: int = 300
    outbox_max_attempts: int = 6
    job_lease_seconds: int = 60
    otel_exporter_endpoint: str | None = None

    def assert_safe_for_env(self) -> None:
        if self.env == "prod":
            if self.jwt_secret.startswith("dev-") and not self.jwks_url:
                raise RuntimeError("Refusing to start in prod with the dev JWT secret")
            if self.allow_dev_login:
                raise RuntimeError("Dev login must be disabled in prod")


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.assert_safe_for_env()
    return s
