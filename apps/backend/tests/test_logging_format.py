import json
import logging

from codeatlas.core.logging import ConsoleFormatter, ContextFilter, JsonFormatter
from codeatlas.core.request_context import request_id_var


def _record(**extra: object) -> logging.LogRecord:
    record = logging.LogRecord(
        "codeatlas.test", logging.INFO, __file__, 1, "hello %s", ("world",), None
    )
    for key, value in extra.items():
        setattr(record, key, value)
    ContextFilter().filter(record)
    return record


def test_json_lines_include_request_id_and_allowed_fields_only() -> None:
    token = request_id_var.set("req-12345678")
    try:
        record = _record(
            status=200,
            path="/api/healthz",
            body="SECRET BODY",
            password="hunter2",  # noqa: S106 - fake value; the test proves it is dropped
        )
    finally:
        request_id_var.reset(token)

    payload = json.loads(JsonFormatter().format(record))

    assert payload["message"] == "hello world"
    assert payload["request_id"] == "req-12345678"
    assert payload["status"] == 200
    assert payload["path"] == "/api/healthz"
    assert "body" not in payload
    assert "password" not in payload
    assert payload["ts"].endswith("+00:00")


def test_console_lines_are_readable_and_filtered() -> None:
    record = _record(status=503, token="abc")  # noqa: S106 - fake value; must be dropped
    line = ConsoleFormatter().format(record)

    assert "hello world" in line
    assert "status=503" in line
    assert "token" not in line
