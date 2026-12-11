import logging
import os
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from codeatlas.api.app import create_app
from codeatlas.core.config import Environment, Settings, get_settings, settings_from_values

# Nothing listens on port 1, so connections fail fast without touching a real database.
UNREACHABLE_DATABASE_URL = "postgresql+psycopg://codeatlas:not-a-real-secret@127.0.0.1:1/codeatlas"

type SettingsFactory = Callable[..., Settings]


@pytest.fixture
def make_settings() -> SettingsFactory:
    """Build settings from explicit values only, so a developer's environment or ``.env``
    file can't leak into tests."""

    def factory(**overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "env": Environment.TEST,
            "database_url": SecretStr(UNREACHABLE_DATABASE_URL),
            "db_connect_timeout_seconds": 1,
        }
        values.update(overrides)
        return settings_from_values(values)

    return factory


@pytest.fixture
def unreachable_database_url() -> str:
    return UNREACHABLE_DATABASE_URL


@pytest.fixture
def settings(make_settings: SettingsFactory) -> Settings:
    return make_settings()


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), base_url="http://localhost") as test_client:
        yield test_client


@pytest.fixture
def database_url() -> str:
    url = os.environ.get("CODEATLAS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("CODEATLAS_TEST_DATABASE_URL is not set; start the Compose stack to run it")
    return url


@pytest.fixture(autouse=True)
def _isolate_global_state() -> Iterator[None]:
    """Undo logging configuration and cached settings changed by entry-point tests."""
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    root.handlers[:] = handlers
    root.setLevel(level)
