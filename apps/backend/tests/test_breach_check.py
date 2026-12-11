"""Breached-password check (ADR-0017): k-anonymity requests, parsing, failing open, and where the
account flows use it. A local stand-in server replaces the real service: no test calls it."""

import dataclasses
import hashlib
import socket
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, text

from codeatlas.identity.breach import USER_AGENT, PwnedPasswordsChecker, range_contains

PASSWORD = "violet-anchor-planet-river-42"
NEW_PASSWORD = "copper-meadow-lantern-orbit-77"
DIGEST = hashlib.sha1(PASSWORD.encode("utf-8"), usedforsecurity=False).hexdigest().upper()
PREFIX, SUFFIX = DIGEST[:5], DIGEST[5:]


def test_range_answers_match_the_suffix_and_ignore_padding() -> None:
    other = "0018A45C4D1DEF81644B54AB7F969B88D65"

    assert range_contains(f"{other}:1\r\n{SUFFIX}:42\r\n", SUFFIX)
    assert range_contains(f"{SUFFIX.lower()}:3", SUFFIX)
    assert not range_contains(f"{SUFFIX}:0", SUFFIX)  # padding entries carry a count of 0
    assert not range_contains(f"{other}:1", SUFFIX)


# ------------------------------------------------------------------ against a local stand-in


@dataclasses.dataclass
class RangeServer:
    url: str
    requests: list[tuple[str, dict[str, str]]]
    respond: Callable[[], tuple[int, str]]


@pytest.fixture
def range_server() -> Iterator[RangeServer]:
    state = RangeServer(url="", requests=[], respond=lambda: (200, f"{SUFFIX}:7\r\n"))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            state.requests.append((self.path, dict(self.headers.items())))
            status, body = state.respond()
            payload = body.encode("ascii")
            try:
                self.send_response(status)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except BrokenPipeError, ConnectionResetError:
                pass  # the client gave up first: the timeout test wants exactly that

        def log_message(self, *_args: Any) -> None:  # keep test output quiet
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state.url = f"http://127.0.0.1:{server.server_port}/range/"
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()


def test_only_the_hash_prefix_leaves_the_server(range_server: RangeServer) -> None:
    checker = PwnedPasswordsChecker(range_server.url, timeout_seconds=2)

    assert checker.is_breached(PASSWORD) is True

    [(path, headers)] = range_server.requests
    assert path == f"/range/{PREFIX}"
    assert headers["Add-Padding"] == "true"
    assert headers["User-Agent"] == USER_AGENT
    assert SUFFIX not in path
    assert all(SUFFIX not in value and PASSWORD not in value for value in headers.values())


def test_an_unlisted_password_is_not_breached(range_server: RangeServer) -> None:
    range_server.respond = lambda: (200, "0018A45C4D1DEF81644B54AB7F969B88D65:1\r\n")

    assert PwnedPasswordsChecker(range_server.url, timeout_seconds=2).is_breached(PASSWORD) is False


def test_server_errors_and_timeouts_leave_the_password_unchecked(range_server: RangeServer) -> None:
    range_server.respond = lambda: (503, "")
    assert PwnedPasswordsChecker(range_server.url, timeout_seconds=2).is_breached(PASSWORD) is None

    def slow() -> tuple[int, str]:
        time.sleep(1)
        return 200, f"{SUFFIX}:1"

    range_server.respond = slow
    assert (
        PwnedPasswordsChecker(range_server.url, timeout_seconds=0.2).is_breached(PASSWORD) is None
    )


def test_an_unreachable_service_leaves_the_password_unchecked() -> None:
    with socket.socket() as probe:  # a port nobody listens on once this socket closes
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    checker = PwnedPasswordsChecker(f"http://127.0.0.1:{port}/range/", timeout_seconds=1)

    assert checker.is_breached(PASSWORD) is None


# ------------------------------------------------------------------ in the account flows


class FakeChecker:
    def __init__(self, answer: bool | None) -> None:
        self.answer = answer
        self.calls: list[str] = []

    def is_breached(self, password: str) -> bool | None:
        self.calls.append(password)
        return self.answer


@pytest.fixture
def install_checker(app: FastAPI) -> Callable[[bool | None], FakeChecker]:
    def install(answer: bool | None) -> FakeChecker:
        checker = FakeChecker(answer)
        app.state.identity = dataclasses.replace(app.state.identity, breach_checker=checker)
        return checker

    return install


def sign_up_body(email: str, password: str = PASSWORD) -> dict[str, str]:
    return {"email": email, "display_name": "Breach Test", "password": password}


@pytest.mark.db
def test_breached_passwords_are_refused_at_sign_up(
    make_client: Any, install_checker: Callable[[bool | None], FakeChecker]
) -> None:
    checker = install_checker(True)

    response = make_client().post("/api/v1/auth/signup", json=sign_up_body("leak@example.test"))

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "weak_password"
    assert [(e["location"], e["type"]) for e in body["errors"]] == [
        (["body", "password"], "breached")
    ]
    assert checker.calls == [PASSWORD]


@pytest.mark.db
def test_weak_passwords_never_reach_the_service(
    make_client: Any, install_checker: Callable[[bool | None], FakeChecker]
) -> None:
    checker = install_checker(False)

    response = make_client().post(
        "/api/v1/auth/signup", json=sign_up_body("weak@example.test", "passwordpassword")
    )

    assert response.status_code == 422
    assert checker.calls == []


@pytest.mark.db
def test_an_unavailable_check_fails_open_and_is_recorded(
    make_client: Any, install_checker: Callable[[bool | None], FakeChecker], admin_engine: Engine
) -> None:
    install_checker(None)

    make_client().sign_up("open@example.test")

    with admin_engine.connect() as connection:
        events = connection.execute(
            text("SELECT count(*) FROM security_events WHERE event_type = :kind"),
            {"kind": "password_breach_check_unavailable"},
        ).scalar_one()
    assert events == 1


@pytest.mark.db
def test_a_changed_password_is_checked_too(
    make_client: Any, install_checker: Callable[[bool | None], FakeChecker]
) -> None:
    client = make_client()
    client.sign_up("changer@example.test")
    checker = install_checker(True)

    response = client.post(
        "/api/v1/me/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    )

    assert response.status_code == 422
    assert response.json()["errors"][0]["location"] == ["body", "new_password"]
    assert checker.calls == [NEW_PASSWORD]
