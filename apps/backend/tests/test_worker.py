import threading
from collections.abc import Callable

import pytest
from sqlalchemy import create_engine

from codeatlas.core.config import Settings
from codeatlas.email.sender import InMemoryEmailSender
from codeatlas.identity.outbox import OutboxRun
from codeatlas.worker.__main__ import main as worker_main
from codeatlas.worker.runner import Worker

type SettingsFactory = Callable[..., Settings]

CSRF_SECRET = "worker-test-secret-" + "w" * 32


def test_worker_processes_the_outbox_until_stop_is_requested(
    make_settings: SettingsFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    iterations: list[int] = []

    def fake_outbox(*_args: object, **_kwargs: object) -> OutboxRun:
        iterations.append(1)
        return OutboxRun()

    monkeypatch.setattr("codeatlas.worker.runner.ping_database", lambda _engine: None)
    monkeypatch.setattr("codeatlas.worker.runner.process_email_outbox", fake_outbox)
    monkeypatch.setattr(Worker, "process_jobs", lambda _self: False)  # covered with PostgreSQL
    settings: Settings = make_settings(worker_poll_interval_seconds=0.01)
    worker = Worker(settings, create_engine("sqlite://"), sender=InMemoryEmailSender())
    thread = threading.Thread(target=worker.run)
    try:
        thread.start()
        assert worker.ready.wait(timeout=5), "worker never became ready"
        worker.request_stop()
        thread.join(timeout=5)

        assert not thread.is_alive()
        assert iterations, "the worker never ran an iteration"
    finally:
        worker.request_stop()


def test_a_failing_iteration_doesnt_stop_the_worker(
    make_settings: SettingsFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    worker = Worker(
        make_settings(worker_poll_interval_seconds=0.01),
        create_engine("sqlite://"),
        sender=InMemoryEmailSender(),
    )

    def flaky(*_args: object, **_kwargs: object) -> OutboxRun:
        calls.append(1)
        if len(calls) >= 3:
            worker.request_stop()
        raise RuntimeError("transient")

    monkeypatch.setattr("codeatlas.worker.runner.ping_database", lambda _engine: None)
    monkeypatch.setattr("codeatlas.worker.runner.process_email_outbox", flaky)
    monkeypatch.setattr(Worker, "process_jobs", lambda _self: False)

    worker.run()

    assert len(calls) == 3


def test_worker_keeps_retrying_an_unreachable_database_until_stopped(
    make_settings: SettingsFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts: list[int] = []
    worker = Worker(make_settings(), create_engine("sqlite://"), sender=InMemoryEmailSender())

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
    monkeypatch.setenv("CODEATLAS_CSRF_SECRET", CSRF_SECRET)
    monkeypatch.setenv("CODEATLAS_DB_CONNECT_TIMEOUT_SECONDS", "1")

    assert worker_main(["--check"]) == 1
