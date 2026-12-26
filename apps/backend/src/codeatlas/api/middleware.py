"""Request context middleware (pure ASGI).

For every HTTP request it:
- adopts a well-formed ``X-Request-ID`` from the edge proxy or generates one, and returns it;
- adds baseline security headers to API responses;
- turns unhandled exceptions into a problem+json 500 that still carries the request ID;
- logs one line per request with method, path (never the query string), status and duration.
"""

import logging
import re
import time
import uuid

from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from codeatlas.api.errors import internal_error_response, problem_response
from codeatlas.core.request_context import request_id_var

logger = logging.getLogger("codeatlas.api.request")

REQUEST_ID_HEADER = "x-request-id"
_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9-]{8,64}")

SECURITY_HEADERS: dict[str, str] = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "x-frame-options": "DENY",
    "cache-control": "no-store",
}

# Probed every few seconds by containers and the edge: successful hits are logged at DEBUG.
QUIET_PATHS = frozenset({"/api/healthz", "/api/readyz"})


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = Headers(scope=scope).get(REQUEST_ID_HEADER, "")
        request_id = incoming if _VALID_REQUEST_ID.fullmatch(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                message.setdefault("headers", [])
                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = request_id
                for name, value in SECURITY_HEADERS.items():
                    if name not in headers:
                        headers[name] = value
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception:
            logger.exception("unhandled error while processing a request")
            if response_started:
                raise
            await internal_error_response(request_id)(scope, receive, send_with_headers)
        finally:
            quiet = scope["path"] in QUIET_PATHS and status_code < 400
            logger.log(
                logging.DEBUG if quiet else logging.INFO,
                "request completed",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            request_id_var.reset(token)


MAX_BODY_BYTES = 1024 * 1024
# These two stream their bodies and enforce their own limits.
_STREAMED_BODIES = re.compile(r"/api/v1/(?:orgs/[^/]+/projects/[^/]+/uploads|github/webhooks)")


class BodyLimitMiddleware:
    """Refuses large JSON bodies: the framework reads a whole body into memory, and parses it,
    before any route or sign-in check runs."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or _STREAMED_BODIES.fullmatch(scope["path"]):
            await self.app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            await problem_response(413, detail="The request body is too large.")(
                scope, receive, send
            )
            return
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > MAX_BODY_BYTES:  # sent in chunks, without declaring a length
                raise HTTPException(413, "The request body is too large.")
            return message

        await self.app(scope, limited_receive, send)
