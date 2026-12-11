"""Random tokens (sessions, password resets, email verification) and CSRF tokens.

Tokens are 256-bit random values; only their SHA-256 digest is stored. CSRF tokens are an HMAC of
the session ID under a server key: bound to the session, verifiable without storage (ADR-0009).
"""

import base64
import hashlib
import hmac
import re
import secrets
from typing import TypeIs
from uuid import UUID

TOKEN_BYTES = 32
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{32,128}")


def new_token() -> tuple[str, bytes]:
    """Return a URL-safe random token and the digest to store."""
    raw = secrets.token_urlsafe(TOKEN_BYTES)
    return raw, token_digest(raw)


def token_digest(raw: str) -> bytes:
    return hashlib.sha256(raw.encode("ascii")).digest()


def looks_like_token(raw: str | None) -> TypeIs[str]:
    """Cheap shape check before any database look-up."""
    return raw is not None and _TOKEN_PATTERN.fullmatch(raw) is not None


def csrf_token(secret: str, session_id: UUID) -> str:
    mac = hmac.new(secret.encode("utf-8"), b"csrf:" + session_id.bytes, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode("ascii")


def csrf_token_matches(secret: str, session_id: UUID, candidate: str | None) -> bool:
    if not candidate:
        return False
    expected = csrf_token(secret, session_id)
    return hmac.compare_digest(expected.encode("ascii"), candidate.encode("utf-8", "replace"))
