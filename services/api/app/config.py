from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Development-only placeholder. Staging and production refuse to start with it.
DEV_WEBHOOK_SECRET = "dev-only-sandbox-secret"  # noqa: S105
DEV_CAMERA_KEY = "ZGV2LW9ubHktY2FtZXJhLWtleS1kby1ub3QtdXNlISE="  # noqa: S105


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
    reset_link_hours: int = 24  # links a manager or platform admin hands over in person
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
    payment_webhook_secret: str = DEV_WEBHOOK_SECRET  # noqa: S105 - placeholder for the test gateway; set a real one per environment
    # Encrypts camera stream addresses (they can contain a camera's username and password).
    # A Fernet key: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    camera_secret_key: str = DEV_CAMERA_KEY
    cors_origins: list[str] = Field(default_factory=list)
    # Custom domains. Restaurants point a CNAME at `edge_hostname`; a domain goes live only when it resolves to the
    # same addresses as the edge (or to one of `edge_ips`, if set). Empty edge_hostname switches custom domains off.
    edge_hostname: str = ""
    edge_ips: list[str] = Field(default_factory=list)
    # Cloud media server (MediaMTX). Empty switches the feature off.
    # media_rtsp_internal: where the cloud worker reads relayed cameras, e.g. rtsp://dinecaptain-media:8554
    # media_publish_url: where site connectors push, e.g. rtsps://media.example.com:8322 (needs an open port)
    media_rtsp_internal: str = ""
    media_publish_url: str = ""
    # The published connector downloads (manifest.json and the files), mounted read-only.
    connector_downloads_dir: str = "/srv/connector"
    # DineCaptain's own cloud AI worker signs in with this key (starts dcp_) and reads every restaurant's relayed
    # cameras. Empty switches it off; restaurants can still run a worker of their own.
    cloud_worker_token: str = ""
    # Web Push to staff phones: a P-256 private key as 32 bytes, base64url. Empty switches push off.
    #   python3 -c "from cryptography.hazmat.primitives.asymmetric import ec; import base64; k=ec.generate_private_key(ec.SECP256R1()); print(base64.urlsafe_b64encode(k.private_numbers().private_value.to_bytes(32,'big')).decode().rstrip('='))"
    vapid_private_key: str = ""
    # DineCaptain's own team: comma-separated emails that may open the platform admin (/admin).
    platform_admins: str = ""
    support_contact: str = ""  # shown to locked-out owners when email is off, e.g. "WhatsApp +91 98xxxxxxx"

    def is_platform_admin(self, email: str | None) -> bool:
        wanted = {e.strip().lower() for e in self.platform_admins.split(",") if e.strip()}
        return bool(email) and email.lower() in wanted

    @model_validator(mode="after")
    def _real_secrets_outside_dev(self):
        if self.is_prod and self.camera_secret_key == DEV_CAMERA_KEY:
            raise ValueError("Set DC_CAMERA_SECRET_KEY to a real Fernet key outside development.")
        if self.is_prod:
            if not self.cookie_secure:
                raise ValueError("DC_COOKIE_SECURE must be true outside development: sessions travel over HTTPS only.")
            if not self.public_app_url.startswith("https://"):
                raise ValueError("DC_PUBLIC_APP_URL must be an https:// address outside development.")
            if self.payment_provider == "sandbox" and self.payment_webhook_secret == DEV_WEBHOOK_SECRET:
                raise ValueError("Set DC_PAYMENT_WEBHOOK_SECRET to a long random value, or DC_PAYMENT_PROVIDER=none.")
        return self

    @property
    def online_payments(self) -> bool:
        return self.payment_provider == "sandbox" and self.env != "production"

    @property
    def is_prod(self) -> bool:
        return self.env in ("staging", "production")

    @property
    def email_on(self) -> bool:
        """Emails reach people: SMTP is set, or this is a developer machine (emails are written to the log)."""
        return bool(self.smtp_host) or not self.is_prod


@lru_cache
def get_settings() -> Settings:
    return Settings()
