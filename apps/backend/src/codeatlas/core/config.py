"""Application settings, read from environment variables prefixed ``CODEATLAS_``.

Values come from the process environment and, in development, from a ``.env`` file in the
current directory. Secrets use ``SecretStr`` so they never show up in reprs or logs. Unsafe
combinations are rejected at startup when running with ``CODEATLAS_ENV=production``.
"""

from collections.abc import Mapping
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

PLACEHOLDER_MARKER = "change-me"
DATABASE_URL_SCHEME = "postgresql+psycopg://"
MIN_SECRET_LENGTH = 32
MIB = 1024 * 1024

# OWASP Password Storage Cheat Sheet minimum for Argon2id (ADR-0009).
OWASP_ARGON2_MEMORY_KIB = 19456
OWASP_ARGON2_TIME_COST = 2

_DEFAULT_PORTS = {"http": 80, "https": 443}


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CODEATLAS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    env: Environment = Environment.DEVELOPMENT
    public_base_url: AnyHttpUrl = AnyHttpUrl("http://localhost:8090")
    database_url: SecretStr
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    api_reload: bool = False
    trusted_hosts: Annotated[tuple[str, ...], NoDecode] = ("localhost", "127.0.0.1")
    # Proxies whose X-Forwarded-For uvicorn trusts (the edge proxy only).
    forwarded_allow_ips: str = "127.0.0.1"
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)
    worker_poll_interval_seconds: float = Field(default=2.0, gt=0, le=60)

    # Sessions and CSRF (ADR-0009).
    csrf_secret: SecretStr
    session_cookie_secure: bool = True
    session_idle_timeout_hours: int = Field(default=72, ge=1, le=24 * 30)
    session_absolute_timeout_days: int = Field(default=14, ge=1, le=90)

    # Password hashing: Argon2id. Production refuses values below the OWASP minimum; tests
    # lower them to stay fast.
    password_hash_time_cost: int = Field(default=OWASP_ARGON2_TIME_COST, ge=1, le=10)
    password_hash_memory_kib: int = Field(default=OWASP_ARGON2_MEMORY_KIB, ge=8, le=1_048_576)
    password_hash_parallelism: int = Field(default=1, ge=1, le=8)

    # Breached-password check against the Pwned Passwords range API (ADR-0017). Off by default;
    # only the first 5 hex characters of the password's SHA-1 leave the server.
    password_breach_check: bool = False
    password_breach_check_url: AnyHttpUrl = AnyHttpUrl("https://api.pwnedpasswords.com/range/")
    password_breach_check_timeout_seconds: float = Field(default=2.0, gt=0, le=10)

    # Account recovery and email verification.
    password_reset_ttl_minutes: int = Field(default=30, ge=5, le=240)
    email_verification_ttl_hours: int = Field(default=24, ge=1, le=168)
    invitation_ttl_days: int = Field(default=7, ge=1, le=30)

    # Outgoing email (Mailpit in development).
    smtp_host: str = "localhost"
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_starttls: bool = False
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str = "CodeAtlas <no-reply@codeatlas.localhost>"
    smtp_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    email_max_attempts: int = Field(default=5, ge=1, le=20)

    # File storage (ADR-0012). Relative paths resolve against the working directory, which is the
    # repository in development (/workspace in the containers), so archives, blobs and scratch
    # files stay on the repository's drive: never in the system drive or Docker's disk image.
    blob_store_root: Path = Path(".data/blobs")
    work_root: Path = Path(".data/work")  # upload spooling and sandbox runs; swept for leftovers

    # Uploads and archives (PRD §9).
    upload_max_bytes: int = Field(default=50 * MIB, ge=1024, le=1024 * MIB)
    archive_max_entries: int = Field(default=20_000, ge=1, le=1_000_000)
    archive_max_directory_bytes: int = Field(default=16 * MIB, ge=1024)
    archive_max_uncompressed_bytes: int = Field(default=512 * MIB, ge=1024)
    archive_max_entry_bytes: int = Field(default=32 * MIB, ge=1024)
    archive_max_ratio: int = Field(default=200, ge=2)
    archive_retention_days: int = Field(default=7, ge=1, le=365)
    snapshots_per_project: int = Field(default=10, ge=1, le=1000)  # older ones are deleted

    # Background jobs (SYSTEM_DESIGN §7).
    job_lease_seconds: int = Field(default=60, ge=10, le=3600)
    job_heartbeat_seconds: int = Field(default=20, ge=1, le=600)
    job_max_attempts: int = Field(default=3, ge=1, le=10)
    jobs_per_workspace: int = Field(default=2, ge=1, le=100)
    analysis_timeout_seconds: int = Field(default=900, ge=10, le=24 * 3600)
    # Exploration queries (search, graph, impact) are stopped after this (threat model T-API-4).
    query_timeout_ms: int = Field(default=5000, ge=100, le=600_000)
    sandbox_memory_bytes: int = Field(default=1024 * MIB, ge=64 * MIB)

    # Rate limits (PRD FR-AUTH-7; ADR-0009). Windows: login 15 minutes, everything else 1 hour.
    rate_limit_login_per_account: int = Field(default=10, ge=1)
    rate_limit_login_per_ip: int = Field(default=50, ge=1)
    rate_limit_signup_per_ip: int = Field(default=10, ge=1)
    rate_limit_recovery_per_account: int = Field(default=3, ge=1)
    rate_limit_recovery_per_ip: int = Field(default=20, ge=1)
    rate_limit_token_redemptions_per_ip: int = Field(default=20, ge=1)
    rate_limit_uploads_per_user: int = Field(default=20, ge=1)  # PRD §9

    # Optional AI explanations (ADR-0014; PRD FR-AI-1 to 3). Off unless a provider is chosen and,
    # for a real provider, its key is set; then each workspace owner opts in after a disclosure.
    # "mock" answers deterministically from the evidence and sends nothing anywhere.
    ai_provider: Literal["disabled", "mock", "anthropic"] = "disabled"
    anthropic_api_key: SecretStr | None = None
    ai_model: str = Field(default="claude-opus-5-5", min_length=1, max_length=100)
    ai_effort: Literal["low", "medium", "high"] = "medium"
    # Server-side refusal fallback: a declined request is retried on the model Anthropic
    # recommends for the refusal category (the response names the model that answered).
    ai_refusal_fallback: bool = True
    ai_timeout_seconds: float = Field(default=120.0, ge=5, le=600)
    ai_max_retries: int = Field(default=2, ge=0, le=5)  # the SDK's own retries; no loop of ours
    ai_max_input_tokens: int = Field(default=30_000, ge=1_000, le=200_000)
    # Thinking counts against max_tokens, so this is the cap on thinking plus the answer.
    ai_max_output_tokens: int = Field(default=16_000, ge=1_000, le=64_000)
    ai_monthly_token_budget: int = Field(default=1_000_000, ge=0, le=1_000_000_000)
    # GitHub integration (Milestone 9): a read-only GitHub App that the operator registers. Off
    # unless every value below is set. The private key, client secret and webhook secret are
    # server-side secrets; no GitHub token is ever stored.
    github_app_id: int | None = Field(default=None, ge=1)
    github_app_slug: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,99}$")
    github_client_id: str | None = Field(default=None, max_length=100)
    github_client_secret: SecretStr | None = None
    github_private_key: SecretStr | None = None  # PEM; "\\n" escapes are accepted
    github_webhook_secret: SecretStr | None = None
    github_api_url: AnyHttpUrl = AnyHttpUrl("https://api.github.com")
    github_web_url: AnyHttpUrl = AnyHttpUrl("https://github.com")
    # Hosts an archive download may be redirected to (GitHub serves zipballs from codeload).
    github_archive_hosts: Annotated[tuple[str, ...], NoDecode] = ("codeload.github.com",)
    github_timeout_seconds: float = Field(default=20.0, gt=0, le=120)

    ai_mock_behavior: Literal[
        "grounded", "uncited", "unknown_evidence", "unsupported_name", "refuse", "truncate", "fail"
    ] = "grounded"

    @field_validator(
        "github_app_id",
        "github_app_slug",
        "github_client_id",
        "github_client_secret",
        "github_private_key",
        "github_webhook_secret",
        mode="before",
    )
    @classmethod
    def _empty_github_value_is_unset(cls, value: object) -> object:
        """The placeholders in .env.example are empty: an empty value means "not configured"."""
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("github_archive_hosts", mode="before")
    @classmethod
    def _split_archive_hosts(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(part.strip().lower() for part in value.split(",") if part.strip())
        return value

    @field_validator("trusted_hosts", mode="before")
    @classmethod
    def _split_comma_separated_hosts(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(part.strip() for part in value.split(",") if part.strip())
        return value

    @field_validator("database_url")
    @classmethod
    def _require_psycopg_driver(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith(DATABASE_URL_SCHEME):
            msg = f"database_url must start with {DATABASE_URL_SCHEME!r} (psycopg 3 driver)"
            raise ValueError(msg)
        return value

    @field_validator("csrf_secret")
    @classmethod
    def _require_long_secret(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < MIN_SECRET_LENGTH:
            msg = f"csrf_secret must be at least {MIN_SECRET_LENGTH} characters"
            raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def _heartbeat_well_inside_the_lease(self) -> Settings:
        if self.job_heartbeat_seconds * 2 > self.job_lease_seconds:
            msg = "job_heartbeat_seconds must be at most half of job_lease_seconds"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _reject_unsafe_production_settings(self) -> Settings:
        if self.env is not Environment.PRODUCTION:
            return self
        problems: list[str] = []
        if self.api_reload:
            problems.append("api_reload must be false")
        if self.public_base_url.scheme != "https":
            problems.append("public_base_url must use https")
        if "*" in self.trusted_hosts:
            problems.append("trusted_hosts must not contain a wildcard")
        if "*" in self.forwarded_allow_ips:
            # Anyone could then choose the address that per-IP limits and security events use.
            problems.append("forwarded_allow_ips must name the proxy, not a wildcard")
        if self.github_api_url.scheme != "https" or self.github_web_url.scheme != "https":
            problems.append("the GitHub URLs must use https")
        if PLACEHOLDER_MARKER in self.database_url.get_secret_value():
            problems.append("database_url still contains a placeholder password")
        if PLACEHOLDER_MARKER in self.csrf_secret.get_secret_value():
            problems.append("csrf_secret is still a placeholder")
        if self.log_format != "json":
            problems.append("log_format must be json")
        if not self.session_cookie_secure:
            problems.append("session_cookie_secure must be true")
        if not self.smtp_starttls:
            problems.append("smtp_starttls must be true")
        if self.password_breach_check and self.password_breach_check_url.scheme != "https":
            problems.append("password_breach_check_url must use https")
        if (
            self.password_hash_memory_kib < OWASP_ARGON2_MEMORY_KIB
            or self.password_hash_time_cost < OWASP_ARGON2_TIME_COST
        ):
            problems.append("password hashing parameters are below the OWASP minimum")
        if self.ai_provider == "mock":
            problems.append("ai_provider must not be mock")
        if problems:
            raise ValueError("unsafe production settings: " + "; ".join(problems))
        return self

    @property
    def github_unavailable_reason(self) -> str | None:
        """Why the GitHub integration is off, or None when it's configured."""
        required = (
            self.github_app_id,
            self.github_app_slug,
            self.github_client_id,
            self.github_client_secret,
            self.github_private_key,
            self.github_webhook_secret,
        )
        if any(value is None for value in required):
            return "github_not_configured"
        secrets = (self.github_client_secret, self.github_private_key, self.github_webhook_secret)
        if any(
            PLACEHOLDER_MARKER in secret.get_secret_value() or not secret.get_secret_value().strip()
            for secret in secrets
            if secret is not None
        ):
            return "github_not_configured"
        return None

    @property
    def ai_unavailable_reason(self) -> str | None:
        """Why this deployment can't run AI explanations, or None when it can."""
        if self.ai_provider == "disabled":
            return "ai_not_configured"
        if self.ai_provider == "anthropic" and (
            self.anthropic_api_key is None
            or not self.anthropic_api_key.get_secret_value().strip()
            or PLACEHOLDER_MARKER in self.anthropic_api_key.get_secret_value()
        ):
            return "ai_key_missing"
        return None

    @property
    def is_development(self) -> bool:
        return self.env is Environment.DEVELOPMENT

    @property
    def public_origin(self) -> str:
        """Origin of the public URL, as browsers send it in the ``Origin`` header."""
        url = self.public_base_url
        origin = f"{url.scheme}://{url.host}"
        if url.port is not None and url.port != _DEFAULT_PORTS.get(url.scheme):
            origin += f":{url.port}"
        return origin

    @property
    def session_cookie_name(self) -> str:
        # The __Host- prefix makes browsers insist on Secure, Path=/ and no Domain attribute.
        return "__Host-codeatlas_session" if self.session_cookie_secure else "codeatlas_session"


class _ExplicitSettings(Settings):
    """Settings that read only the values passed in: no environment variables, no .env file."""

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (init_settings,)


def settings_from_values(values: Mapping[str, Any]) -> Settings:
    """Build settings from explicit values only, ignoring the caller's environment.

    For tests and for tools (such as the OpenAPI export) whose output must not depend on
    whatever happens to be configured where they run.
    """
    return _ExplicitSettings(**values)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Settings for the running process, read once from the environment."""
    return Settings()  # required values such as database_url come from the environment
