"""Structured logging.

Every line carries the request or job ID from context. Only an allowlist of extra fields is
emitted, so request bodies, headers, tokens or source code can't reach the logs through a
careless ``extra=...`` (threat model T-DATA-1).
"""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any, Final

from codeatlas.core.config import Settings
from codeatlas.core.request_context import job_id_var, request_id_var

ALLOWED_EXTRA_FIELDS: Final = frozenset(
    {
        "method",
        "path",
        "status",
        "duration_ms",
        "check",
        "attempt",
        "error_type",
        # Jobs (NFR-OBS-1): identifiers and outcomes only, never input content.
        "org_id",
        "kind",
        "outcome",
        "error_code",
    }
)


class ContextFilter(logging.Filter):
    """Copies the current request and job IDs onto each record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        record.job_id = job_id_var.get()
        return True


def _allowed_extras(record: logging.LogRecord) -> dict[str, Any]:
    return {
        key: record.__dict__[key] for key in sorted(ALLOWED_EXTRA_FIELDS) if key in record.__dict__
    }


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in ("request_id", "job_id"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        payload.update(_allowed_extras(record))
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


class ConsoleFormatter(logging.Formatter):
    """Readable single-line output for local development."""

    def format(self, record: logging.LogRecord) -> str:
        context = getattr(record, "request_id", None) or getattr(record, "job_id", None) or "-"
        line = (
            f"{self.formatTime(record, '%H:%M:%S')} {record.levelname:<7} {record.name} "
            f"[{context}] {record.getMessage()}"
        )
        extras = _allowed_extras(record)
        if extras:
            line += " (" + " ".join(f"{key}={value}" for key, value in extras.items()) + ")"
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


def configure_logging(settings: Settings) -> None:
    """Route all logging (including uvicorn's) through one handler on stdout."""
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(ContextFilter())
    handler.setFormatter(JsonFormatter() if settings.log_format == "json" else ConsoleFormatter())

    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(settings.log_level)

    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
    # The API logs each request itself, without query strings.
    logging.getLogger("uvicorn.access").disabled = True
    # HTTP clients log full request URLs at INFO; GitHub's temporary archive links carry access in
    # their query string, so only their warnings and errors get through (NFR-PRIV-1).
    for name in ("httpx2", "httpx", "httpcore", "httpcore2"):
        logging.getLogger(name).setLevel(logging.WARNING)
