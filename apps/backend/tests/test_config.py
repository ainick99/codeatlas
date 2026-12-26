from collections.abc import Callable

import pytest
from pydantic import SecretStr, ValidationError

from codeatlas.core.config import Environment, Settings, get_settings, settings_from_values

type SettingsFactory = Callable[..., Settings]

SAFE_SECRET = SecretStr("a-strong-production-like-secret-" + "q" * 16)


def test_trusted_hosts_accepts_comma_separated_values(make_settings: SettingsFactory) -> None:
    settings = make_settings(trusted_hosts="localhost, example.test ,")

    assert settings.trusted_hosts == ("localhost", "example.test")


def test_rejects_database_urls_without_the_psycopg_driver(make_settings: SettingsFactory) -> None:
    with pytest.raises(ValidationError, match="postgresql\\+psycopg://"):
        make_settings(database_url=SecretStr("postgresql://user:pw@localhost/db"))


def test_rejects_short_csrf_secrets(make_settings: SettingsFactory) -> None:
    with pytest.raises(ValidationError, match="at least 32 characters"):
        make_settings(csrf_secret=SecretStr("too-short"))


def test_secrets_are_hidden_from_repr(make_settings: SettingsFactory) -> None:
    settings = make_settings()

    assert "not-a-real-secret" not in repr(settings)
    assert "test-only-csrf-secret" not in repr(settings)


@pytest.mark.parametrize(
    ("url", "origin"),
    [
        ("http://localhost:8090", "http://localhost:8090"),
        ("https://codeatlas.example/", "https://codeatlas.example"),
        ("https://codeatlas.example:443/app", "https://codeatlas.example"),
        ("https://codeatlas.example:8443", "https://codeatlas.example:8443"),
    ],
)
def test_public_origin_matches_what_browsers_send(
    make_settings: SettingsFactory, url: str, origin: str
) -> None:
    assert make_settings(public_base_url=url).public_origin == origin


def test_cookie_name_uses_the_host_prefix_only_for_secure_cookies(
    make_settings: SettingsFactory,
) -> None:
    assert make_settings().session_cookie_name == "__Host-codeatlas_session"
    insecure = make_settings(session_cookie_secure=False)
    assert insecure.session_cookie_name == "codeatlas_session"


def _production_values(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "env": Environment.PRODUCTION,
        "database_url": SecretStr("postgresql+psycopg://app:s3cure@db.internal:5432/codeatlas"),
        "csrf_secret": SAFE_SECRET,
        "public_base_url": "https://codeatlas.example",
        "trusted_hosts": "codeatlas.example",
        "log_format": "json",
        "smtp_starttls": True,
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
        ({"forwarded_allow_ips": "*"}, "forwarded_allow_ips must name the proxy"),
        ({"github_api_url": "http://github.test"}, "GitHub URLs must use https"),
        ({"public_base_url": "http://codeatlas.example"}, "must use https"),
        ({"trusted_hosts": "*"}, "wildcard"),
        (
            {"database_url": SecretStr("postgresql+psycopg://app:change-me@db:5432/codeatlas")},
            "placeholder password",
        ),
        ({"csrf_secret": SecretStr("change-me-" + "x" * 32)}, "csrf_secret is still a placeholder"),
        ({"log_format": "console"}, "log_format must be json"),
        ({"session_cookie_secure": False}, "session_cookie_secure must be true"),
        ({"smtp_starttls": False}, "smtp_starttls must be true"),
        ({"password_hash_memory_kib": 4096}, "below the OWASP minimum"),
        ({"password_hash_time_cost": 1}, "below the OWASP minimum"),
        (
            {
                "password_breach_check": True,
                "password_breach_check_url": "http://pwned.example/range/",
            },
            "password_breach_check_url must use https",
        ),
    ],
)
def test_unsafe_production_settings_are_rejected(override: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        settings_from_values(_production_values(**override))


def test_get_settings_reads_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODEATLAS_DATABASE_URL", "postgresql+psycopg://env:pw@localhost:5432/env")
    monkeypatch.setenv("CODEATLAS_CSRF_SECRET", SAFE_SECRET.get_secret_value())
    monkeypatch.setenv("CODEATLAS_LOG_LEVEL", "WARNING")

    settings = get_settings()

    assert settings.log_level == "WARNING"
    assert settings.database_url.get_secret_value().endswith("/env")


def test_explicit_settings_ignore_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CODEATLAS_API_RELOAD", "true")
    monkeypatch.setenv("CODEATLAS_LOG_LEVEL", "DEBUG")

    settings = settings_from_values(
        {
            "database_url": SecretStr("postgresql+psycopg://user:pw@localhost:5432/db"),
            "csrf_secret": SAFE_SECRET,
        }
    )

    assert settings.api_reload is False
    assert settings.log_level == "INFO"


def test_github_is_off_until_every_value_is_set(make_settings: SettingsFactory) -> None:
    """The empty placeholders copied from .env.example mean "not configured", not an error."""
    values = {
        "github_app_id": "123",
        "github_app_slug": "codeatlas-test",
        "github_client_id": "Iv1.client",
        "github_client_secret": "client-secret",
        "github_private_key": "-----BEGIN PRIVATE KEY-----\\nabc\\n-----END PRIVATE KEY-----",
        "github_webhook_secret": "webhook-secret",
    }

    assert make_settings(**values).github_unavailable_reason is None
    for name in values:
        settings = make_settings(**{**values, name: "  "})
        assert settings.github_unavailable_reason == "github_not_configured", name
    assert make_settings(
        **{**values, "github_webhook_secret": "change-me"}
    ).github_unavailable_reason
