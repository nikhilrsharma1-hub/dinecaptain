from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from the environment (see .env.example). No secrets in code."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="DC_", extra="ignore")

    env: Literal["dev", "test", "staging", "production"] = "dev"
    # The API connects as a non-owner role WITHOUT BYPASSRLS, so row-level security always applies.
    database_url: str = "postgresql+asyncpg://dc_app:dc_app@localhost:5432/dinecaptain"
    # Migrations run as the schema owner.
    migration_database_url: str = "postgresql+psycopg://postgres@localhost:5432/dinecaptain"

    base_domain: str = "dinecaptain.localhost"
    public_app_url: str = "http://localhost:5173"
    cookie_secure: bool = False
    session_ttl_hours: int = 24 * 14
    session_idle_hours: int = 24 * 3
    reset_ttl_minutes: int = 30
    invite_ttl_hours: int = 72

    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "DineCaptain <no-reply@dinecaptain.localhost>"

    rate_limit_enabled: bool = True
    # Background loop that delivers app.email_outbox. Off in tests (they read the outbox directly).
    outbox_worker: bool = True
    # Background loop that escalates unanswered floor tasks. Off in tests (they tick it by hand).
    scheduler: bool = True
    # Online payments. `sandbox` is a built-in test gateway (no real money) and never runs in production.
    # A real provider is added once the restaurant's merchant account exists.
    payment_provider: Literal["none", "sandbox"] = "sandbox"
    payment_webhook_secret: str = "dev-only-sandbox-secret"  # noqa: S105 - placeholder for the test gateway; set a real one per environment
    cors_origins: list[str] = Field(default_factory=list)

    @property
    def online_payments(self) -> bool:
        return self.payment_provider == "sandbox" and self.env != "production"

    @property
    def is_prod(self) -> bool:
        return self.env in ("staging", "production")


@lru_cache
def get_settings() -> Settings:
    return Settings()
