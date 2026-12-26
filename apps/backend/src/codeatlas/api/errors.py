"""Error responses as RFC 9457 problem details (``application/problem+json``).

Every error carries a stable machine-readable ``code`` and the request ID. Validation errors
report where and why a value was rejected, but never echo the submitted value back.
"""

import copy
import json
import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import DataError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import ClientDisconnect

from codeatlas.core.errors import (
    ConflictError,
    DomainError,
    GitHubUnavailableError,
    IdempotencyKeyReusedError,
    InvalidCredentialsError,
    InvalidTokenError,
    NotFoundError,
    PermissionDeniedError,
    QueryTimeoutError,
    RateLimitedError,
    SignInLockedError,
    StorageUnavailableError,
    UnsupportedMediaTypeError,
    UploadRejectedError,
    UploadTooLargeError,
    ValidationFailedError,
)
from codeatlas.core.request_context import request_id_var

logger = logging.getLogger("codeatlas.api.errors")

PROBLEM_MEDIA_TYPE = "application/problem+json"

_DEFAULT_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    503: "service_unavailable",
}


class FieldError(BaseModel):
    location: list[str | int]
    message: str
    type: str


class Problem(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None
    code: str
    request_id: str | None = None
    errors: list[FieldError] | None = None


def problem_response(
    status: int,
    *,
    code: str | None = None,
    detail: str | None = None,
    errors: list[FieldError] | None = None,
    request_id: str | None = None,
) -> JSONResponse:
    problem = Problem(
        title=HTTPStatus(status).phrase,
        status=status,
        detail=detail,
        code=code or _DEFAULT_CODES.get(status, "error"),
        request_id=request_id or request_id_var.get(),
        errors=errors,
    )
    return JSONResponse(
        problem.model_dump(exclude_none=True), status_code=status, media_type=PROBLEM_MEDIA_TYPE
    )


def internal_error_response(request_id: str) -> JSONResponse:
    return problem_response(500, detail="An unexpected error occurred.", request_id=request_id)


async def _handle_http_exception(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):  # pragma: no cover - registration guarantees it
        raise exc
    # FastAPI's subclass allows any detail type at runtime; only plain strings are passed on.
    raw_detail: object = exc.detail
    detail = raw_detail if isinstance(raw_detail, str) else None
    response = problem_response(exc.status_code, detail=detail)
    if exc.headers:
        response.headers.update(exc.headers)
    return response


async def _handle_validation_error(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):  # pragma: no cover - registration guarantees it
        raise exc
    errors = [
        FieldError(
            location=[
                part if isinstance(part, int) else str(part) for part in error.get("loc", ())
            ],
            message=str(error.get("msg", "")),
            type=str(error.get("type", "")),
        )
        for error in exc.errors()
    ]
    return problem_response(422, detail="The request is invalid.", errors=errors)


class ApiError(Exception):
    """An HTTP-level failure raised by API dependencies (authentication, CSRF)."""

    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail


# Most specific first: the first matching class decides the status.
_DOMAIN_STATUS: tuple[tuple[type[DomainError], int], ...] = (
    (InvalidCredentialsError, 401),
    (PermissionDeniedError, 403),
    (NotFoundError, 404),
    (ConflictError, 409),
    (ValidationFailedError, 422),
    (InvalidTokenError, 400),
    (RateLimitedError, 429),
    (SignInLockedError, 429),  # no Retry-After: waiting doesn't help
    (UploadTooLargeError, 413),
    (UnsupportedMediaTypeError, 415),
    (UploadRejectedError, 422),
    (IdempotencyKeyReusedError, 422),
    (StorageUnavailableError, 503),
    (QueryTimeoutError, 503),
    (GitHubUnavailableError, 503),
)


def _domain_status(error: DomainError) -> int:
    for error_type, status in _DOMAIN_STATUS:
        if isinstance(error, error_type):
            return status
    return 400  # pragma: no cover - every domain error type is listed above


async def _handle_domain_error(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, DomainError):  # pragma: no cover - registration guarantees it
        raise exc
    errors = None
    if isinstance(exc, ValidationFailedError):
        errors = [
            FieldError(location=["body", exc.field], message=exc.message, type=problem)
            for problem in exc.problems
        ]
    response = problem_response(
        _domain_status(exc), code=exc.code, detail=exc.message, errors=errors
    )
    if isinstance(exc, RateLimitedError):
        response.headers["Retry-After"] = str(exc.retry_after_seconds)
    return response


async def _handle_unstorable_value(_: Request, exc: Exception) -> JSONResponse:
    """NUL characters, lone surrogates and out-of-range numbers: the request's fault, not ours."""
    logger.warning("refused a value that can't be stored", extra={"error_type": type(exc).__name__})
    return problem_response(422, detail="The request contains a value that can't be used.")


async def _handle_disconnect(_: Request, _exc: Exception) -> JSONResponse:
    """The client went away while sending its body: nobody reads this, but it's no server error."""
    return problem_response(400, detail="The connection closed before the body arrived.")


async def _handle_api_error(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ApiError):  # pragma: no cover - registration guarantees it
        raise exc
    return problem_response(exc.status, code=exc.code, detail=exc.detail)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(DomainError, _handle_domain_error)
    app.add_exception_handler(ApiError, _handle_api_error)
    app.add_exception_handler(ClientDisconnect, _handle_disconnect)
    app.add_exception_handler(DataError, _handle_unstorable_value)
    app.add_exception_handler(UnicodeEncodeError, _handle_unstorable_value)


# ------------------------------------------------------------------ OpenAPI documentation

_SCHEMAS = "#/components/schemas/"
_DEFAULT_VALIDATION_SCHEMAS = ("HTTPValidationError", "ValidationError")


def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """The error statuses a route can return, for its ``responses`` argument.

    422 is added by FastAPI to every route with parameters or a body. The content of each error
    response is filled in by ``document_error_responses``.
    """
    return {status: {"description": HTTPStatus(status).phrase} for status in statuses}


def _problem_schemas() -> dict[str, Any]:
    schema = Problem.model_json_schema(ref_template=_SCHEMAS + "{model}", mode="serialization")
    definitions: dict[str, Any] = schema.pop("$defs", {})
    return {**definitions, "Problem": schema}


def _is_default_validation_error(response: dict[str, Any]) -> bool:
    schema = response.get("content", {}).get("application/json", {}).get("schema", {})
    return bool(schema.get("$ref") == _SCHEMAS + "HTTPValidationError")


def document_error_responses(app: FastAPI) -> None:
    """Describe error responses in the OpenAPI document as the problem details sent above.

    FastAPI documents validation errors with its own schema, which these handlers replace; and
    responses declared with ``error_responses`` carry no content of their own.
    """
    build_openapi = app.openapi
    problem_content = {PROBLEM_MEDIA_TYPE: {"schema": {"$ref": _SCHEMAS + "Problem"}}}

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is not None:
            return app.openapi_schema
        schema = build_openapi()
        schemas = schema.setdefault("components", {}).setdefault("schemas", {})
        schemas.update(_problem_schemas())
        for operations in schema.get("paths", {}).values():
            for operation in operations.values():
                for status, response in operation.get("responses", {}).items():
                    if status[:1] in {"4", "5"} and (
                        "content" not in response or _is_default_validation_error(response)
                    ):
                        response["content"] = copy.deepcopy(problem_content)
        for name in _DEFAULT_VALIDATION_SCHEMAS:
            if f'"{_SCHEMAS}{name}"' not in json.dumps(schema):
                schemas.pop(name, None)
        app.openapi_schema = schema
        return schema

    app.openapi = openapi  # type: ignore[method-assign]  # FastAPI's documented override
