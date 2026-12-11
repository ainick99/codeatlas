"""Password policy and hashing (ADR-0009).

Policy, following NIST SP 800-63B (August 2025) for single-factor passwords: at least 15
characters, at most 256, no composition rules, and the whole password compared against a
blocklist. The blocklist here is a small built-in list of common long passwords plus checks for
repetition, sequences and context words (product name, email, display name); see ADR-0017 for its
limits.

Hashing: Argon2id with parameters from settings (OWASP minimum by default). Passwords are
NFKC-normalized before both checking and hashing, so visually identical input always matches.
"""

import re
import secrets
import unicodedata
from enum import StrEnum
from functools import cache
from importlib import resources

from argon2 import PasswordHasher as Argon2Hasher
from argon2.exceptions import InvalidHashError, VerificationError

from codeatlas.core.config import Settings

MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 256

PRODUCT_WORDS = ("codeatlas", "codeatlascloudstudio")

_SEQUENCES = (
    "0123456789",
    "abcdefghijklmnopqrstuvwxyz",
    "qwertyuiopasdfghjklzxcvbnm",
    "qwertyuiop",
    "asdfghjkl",
    "zxcvbnm",
    "1qaz2wsx3edc4rfv5tgb6yhn7ujm8ik9ol0p",
    "qazwsxedcrfvtgbyhnujmikolp",
)
_REPEATED_UNIT = re.compile(r"(.{1,6}?)\1+")


class PasswordProblem(StrEnum):
    TOO_SHORT = "too_short"
    TOO_LONG = "too_long"
    COMMON = "common"
    REPETITIVE = "repetitive_or_sequential"
    CONTEXT = "contains_account_details"
    BREACHED = "breached"


PROBLEM_MESSAGES: dict[PasswordProblem, str] = {
    PasswordProblem.TOO_SHORT: f"Use at least {MIN_PASSWORD_LENGTH} characters.",
    PasswordProblem.TOO_LONG: f"Use at most {MAX_PASSWORD_LENGTH} characters.",
    PasswordProblem.COMMON: "This password is on a list of commonly used passwords.",
    PasswordProblem.REPETITIVE: "Avoid repeated or sequential characters.",
    PasswordProblem.CONTEXT: "Don't base the password on your email, name or the product name.",
    PasswordProblem.BREACHED: "This password appeared in a data breach. Choose another one.",
}


def normalize_password(password: str) -> str:
    return unicodedata.normalize("NFKC", password)


@cache
def _blocklist() -> frozenset[str]:
    text = (resources.files("codeatlas.identity") / "data" / "common_passwords.txt").read_text(
        encoding="utf-8"
    )
    return frozenset(
        line.strip().casefold()
        for line in text.splitlines()
        if line.strip() and not line.startswith("#")
    )


@cache
def _sequence_text() -> str:
    forward = [sequence * 3 for sequence in _SEQUENCES]
    return "|".join(forward + [sequence[::-1] for sequence in forward])


def _alphanumeric(text: str) -> str:
    return "".join(char for char in text.casefold() if char.isalnum())


def _context_words(email: str, display_name: str) -> set[str]:
    local_part = email.split("@", 1)[0]
    words = {_alphanumeric(local_part), _alphanumeric(email), _alphanumeric(display_name)}
    words.update(PRODUCT_WORDS)
    return {word for word in words if len(word) >= 3}


def _is_context_derived(password: str, email: str, display_name: str) -> bool:
    compact = _alphanumeric(password)
    return any(
        re.fullmatch(rf"(?:{re.escape(word)})+\d*", compact)
        for word in _context_words(email, display_name)
    )


def password_problems(password: str, *, email: str, display_name: str) -> list[PasswordProblem]:
    """Return every policy violation; an empty list means the password is acceptable."""
    normalized = normalize_password(password)
    if len(normalized) < MIN_PASSWORD_LENGTH:
        return [PasswordProblem.TOO_SHORT]
    if len(normalized) > MAX_PASSWORD_LENGTH:
        return [PasswordProblem.TOO_LONG]
    problems: list[PasswordProblem] = []
    folded = normalized.casefold()
    if folded in _blocklist() or folded.replace(" ", "") in _blocklist():
        problems.append(PasswordProblem.COMMON)
    compact = folded.replace(" ", "")
    if _REPEATED_UNIT.fullmatch(compact) or compact in _sequence_text():
        problems.append(PasswordProblem.REPETITIVE)
    if _is_context_derived(normalized, email, display_name):
        problems.append(PasswordProblem.CONTEXT)
    return problems


class PasswordHasher:
    """Argon2id hashing with a constant-cost path for unknown accounts."""

    def __init__(self, *, time_cost: int, memory_kib: int, parallelism: int) -> None:
        self._hasher = Argon2Hasher(
            time_cost=time_cost,
            memory_cost=memory_kib,
            parallelism=parallelism,
            hash_len=32,
            salt_len=16,
        )
        # Verifying against this keeps sign-in timing similar for unknown email addresses.
        self._dummy_hash = self._hasher.hash(secrets.token_urlsafe(24))

    @classmethod
    def from_settings(cls, settings: Settings) -> PasswordHasher:
        return cls(
            time_cost=settings.password_hash_time_cost,
            memory_kib=settings.password_hash_memory_kib,
            parallelism=settings.password_hash_parallelism,
        )

    def hash(self, password: str) -> str:
        return self._hasher.hash(normalize_password(password))

    def verify(self, password_hash: str, password: str) -> bool:
        try:
            return self._hasher.verify(password_hash, normalize_password(password))
        except VerificationError, InvalidHashError:
            return False

    def burn_time(self, password: str) -> None:
        """Spend the same effort as a real verification, for accounts that don't exist."""
        self.verify(self._dummy_hash, password)

    def needs_rehash(self, password_hash: str) -> bool:
        return self._hasher.check_needs_rehash(password_hash)
