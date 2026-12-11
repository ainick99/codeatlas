"""Liveness and readiness endpoints for the edge proxy, containers and operators."""

import logging
import time
from collections.abc import Callable
from typing import Literal, cast

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy import Engine

from codeatlas import __version__
from codeatlas.db.engine import ping_database, schema_revision

logger = logging.getLogger("codeatlas.api.health")

router = APIRouter(prefix="/api", tags=["operations"])


class SchemaOutOfDateError(RuntimeError):
    """The database isn't at the migration revision this code expects."""


def _check_schema(engine: Engine, expected: str) -> None:
    if schema_revision(engine) != expected:
        raise SchemaOutOfDateError


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str


class CheckResult(BaseModel):
    name: str
    status: Literal["ok", "error"]
    duration_ms: float
    error_type: str | None = None


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: list[CheckResult]


def _run_check(name: str, check: Callable[[], None]) -> CheckResult:
    started = time.perf_counter()
    try:
        check()
    except Exception as exc:  # any failure means "not ready"; details go to the log only
        logger.warning(
            "readiness check failed", extra={"check": name, "error_type": type(exc).__name__}
        )
        return CheckResult(
            name=name,
            status="error",
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
            error_type=type(exc).__name__,
        )
    return CheckResult(
        name=name, status="ok", duration_ms=round((time.perf_counter() - started) * 1000, 1)
    )


@router.get("/healthz", summary="Liveness: the process is up")
def healthz() -> HealthResponse:
    return HealthResponse(status="ok", version=__version__)


@router.get(
    "/readyz",
    summary="Readiness: dependencies are reachable",
    responses={503: {"model": ReadinessResponse, "description": "A dependency is unavailable"}},
)
def readyz(request: Request, response: Response) -> ReadinessResponse:
    engine = cast(Engine, request.app.state.engine)
    expected = cast(str, request.app.state.expected_schema_revision)
    checks = [
        _run_check("database", lambda: ping_database(engine)),
        _run_check("migrations", lambda: _check_schema(engine, expected)),
    ]
    ready = all(check.status == "ok" for check in checks)
    if not ready:
        response.status_code = 503
    return ReadinessResponse(status="ready" if ready else "not_ready", checks=checks)
