import threading
from collections.abc import Callable

import pytest
from sqlalchemy import create_engine

from codeatlas.core.config import Settings
from codeatlas.worker.__main__ import main as worker_main
from codeatlas.worker.runner import Worker

type SettingsFactory = Callable[..., Settings]


def test_worker_idles_until_stop_is_requested(
    make_settings: SettingsFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("codeatlas.worker.runner.ping_database", lambda _engine: None)
    settings: Settings = make_settings(worker_poll_interval_seconds=0.05)
    worker = Worker(settings, create_engine("sqlite://"))  # never connected: ping is stubbed
    thread = threading.Thread(target=worker.run)
    try:
        thread.start()
        assert worker.ready.wait(timeout=5), "worker never became ready"
        assert thread.is_alive()

        worker.request_stop()
        thread.join(timeout=5)

        assert not thread.is_alive()
    finally:
        worker.request_stop()


def test_worker_keeps_retrying_an_unreachable_database_until_stopped(
    make_settings: SettingsFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts: list[int] = []
    worker = Worker(make_settings(), create_engine("sqlite://"))

    def failing_ping(_engine: object) -> None:
        attempts.append(1)
        if len(attempts) >= 2:
            worker.request_stop()
        raise ConnectionError("database down")

    monkeypatch.setattr("codeatlas.worker.runner.ping_database", failing_ping)
    monkeypatch.setattr("codeatlas.worker.runner.MAX_RETRY_DELAY_SECONDS", 0.01)

    assert worker.wait_for_database() is False
    assert len(attempts) == 2


def test_check_mode_fails_when_the_database_is_unreachable(
    unreachable_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEATLAS_DATABASE_URL", unreachable_database_url)
    monkeypatch.setenv("CODEATLAS_DB_CONNECT_TIMEOUT_SECONDS", "1")

    assert worker_main(["--check"]) == 1
