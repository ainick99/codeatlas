from collections.abc import Callable

import pytest
from pydantic import SecretStr, ValidationError

from codeatlas.core.config import Environment, Settings, get_settings, settings_from_values

type SettingsFactory = Callable[..., Settings]


def test_trusted_hosts_accepts_comma_separated_values(make_settings: SettingsFactory) -> None:
    settings = make_settings(trusted_hosts="localhost, example.test ,")

    assert settings.trusted_hosts == ("localhost", "example.test")


def test_rejects_database_urls_without_the_psycopg_driver(make_settings: SettingsFactory) -> None:
    with pytest.raises(ValidationError, match="postgresql\\+psycopg://"):
        make_settings(database_url=SecretStr("postgresql://user:pw@localhost/db"))


def test_secrets_are_hidden_from_repr(make_settings: SettingsFactory) -> None:
    settings = make_settings()

    assert "not-a-real-secret" not in repr(settings)


def _production_values(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "env": Environment.PRODUCTION,
        "database_url": SecretStr("postgresql+psycopg://app:s3cure@db.internal:5432/codeatlas"),
        "public_base_url": "https://codeatlas.example",
        "trusted_hosts": "codeatlas.example",
        "log_format": "json",
    }
    values.update(overrides)
    return values


def test_safe_production_settings_are_accepted() -> None:
    settings = settings_from_values(_production_values())

    assert settings.env is Environment.PRODUCTION


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"api_reload": True}, "api_reload must be false"),
        ({"public_base_url": "http://codeatlas.example"}, "must use https"),
        ({"trusted_hosts": "*"}, "wildcard"),
        (
            {"database_url": SecretStr("postgresql+psycopg://app:change-me@db:5432/codeatlas")},
            "placeholder password",
        ),
        ({"log_format": "console"}, "log_format must be json"),
    ],
)
def test_unsafe_production_settings_are_rejected(override: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        settings_from_values(_production_values(**override))


def test_get_settings_reads_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODEATLAS_DATABASE_URL", "postgresql+psycopg://env:pw@localhost:5432/env")
    monkeypatch.setenv("CODEATLAS_LOG_LEVEL", "WARNING")

    settings = get_settings()

    assert settings.log_level == "WARNING"
    assert settings.database_url.get_secret_value().endswith("/env")


def test_explicit_settings_ignore_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODEATLAS_API_RELOAD", "true")
    monkeypatch.setenv("CODEATLAS_LOG_LEVEL", "DEBUG")

    settings = settings_from_values(
        {"database_url": SecretStr("postgresql+psycopg://user:pw@localhost:5432/db")}
    )

    assert settings.api_reload is False
    assert settings.log_level == "INFO"
