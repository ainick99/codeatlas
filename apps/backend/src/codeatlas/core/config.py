"""Application settings, read from environment variables prefixed ``CODEATLAS_``.

Values come from the process environment and, in development, from a ``.env`` file in the
current directory. Secrets use ``SecretStr`` so they never show up in reprs or logs. Unsafe
combinations are rejected at startup when running with ``CODEATLAS_ENV=production``.
"""

from collections.abc import Mapping
from enum import StrEnum
from functools import lru_cache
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
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)
    worker_poll_interval_seconds: float = Field(default=2.0, gt=0, le=60)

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
        if PLACEHOLDER_MARKER in self.database_url.get_secret_value():
            problems.append("database_url still contains a placeholder password")
        if self.log_format != "json":
            problems.append("log_format must be json")
        if problems:
            raise ValueError("unsafe production settings: " + "; ".join(problems))
        return self

    @property
    def is_development(self) -> bool:
        return self.env is Environment.DEVELOPMENT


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
