"""Breached-password check through the Pwned Passwords range API (ADR-0017).

k-anonymity: only the first five hex characters of the password's SHA-1 leave the server. The
service answers with every hash suffix sharing that prefix, padded with zero-count entries so the
response size reveals nothing, and the comparison happens here. The check fails open: when the
service can't be reached, the password is accepted and the caller records that it went unchecked.
"""

import hashlib
import logging
import urllib.error
import urllib.request
from typing import Protocol

from codeatlas.core.config import Settings

logger = logging.getLogger("codeatlas.identity.breach")

USER_AGENT = "CodeAtlas-password-check"
PREFIX_LENGTH = 5
# A padded answer holds at most about 1,000 lines of 40 bytes; anything far larger is not one.
MAX_RESPONSE_BYTES = 1024 * 1024


class BreachChecker(Protocol):
    def is_breached(self, password: str) -> bool | None:
        """Whether the password appears in known breaches; None when the check couldn't run."""
        ...


def range_contains(range_body: str, suffix: str) -> bool:
    """Whether a range answer lists ``suffix`` with a non-zero count (zero means padding)."""
    wanted = suffix.upper()
    for line in range_body.splitlines():
        candidate, _, count = line.strip().partition(":")
        if candidate.upper() == wanted and count.strip() not in {"", "0"}:
            return True
    return False


class PwnedPasswordsChecker:
    def __init__(self, base_url: str, timeout_seconds: float) -> None:
        self._base_url = base_url.rstrip("/") + "/"
        self._timeout = timeout_seconds

    @classmethod
    def from_settings(cls, settings: Settings) -> PwnedPasswordsChecker | None:
        if not settings.password_breach_check:
            return None
        return cls(
            str(settings.password_breach_check_url),
            settings.password_breach_check_timeout_seconds,
        )

    def is_breached(self, password: str) -> bool | None:
        # SHA-1 is what the service indexes by; it protects nothing here (only 5 characters leave).
        digest = hashlib.sha1(password.encode("utf-8"), usedforsecurity=False).hexdigest().upper()
        prefix, suffix = digest[:PREFIX_LENGTH], digest[PREFIX_LENGTH:]
        request = urllib.request.Request(  # noqa: S310 - http(s) URL validated by the settings
            self._base_url + prefix,
            headers={"User-Agent": USER_AGENT, "Add-Padding": "true"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:  # noqa: S310
                body: bytes = response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            exc.close()  # an HTTPError holds the open response
            logger.warning("password breach check unavailable (HTTP %s)", exc.code)
            return None
        except (OSError, ValueError) as exc:  # URLError and timeouts are OSErrors
            logger.warning("password breach check unavailable (%s)", type(exc).__name__)
            return None
        if len(body) > MAX_RESPONSE_BYTES:
            logger.warning("password breach check answered with an oversized response")
            return None
        return range_contains(body.decode("ascii", errors="replace"), suffix)
