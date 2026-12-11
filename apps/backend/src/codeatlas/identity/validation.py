"""Validation of user-supplied identity fields."""

import re
import unicodedata

from codeatlas.core.errors import ValidationFailedError

MAX_EMAIL_LENGTH = 254
MAX_DISPLAY_NAME_LENGTH = 100

# Deliberately simple: the verification email is the real proof that an address works.
_EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def normalize_email(raw: str) -> str:
    """Trimmed, lower-cased address used for uniqueness and look-ups."""
    email = raw.strip()
    if (
        len(email) > MAX_EMAIL_LENGTH
        or not _EMAIL_PATTERN.fullmatch(email)
        or any(unicodedata.category(char).startswith("C") for char in email)
    ):
        raise ValidationFailedError(
            "Enter a valid email address.", field="email", problems=["invalid_email"]
        )
    return email.lower()


def clean_display_name(raw: str) -> str:
    """Collapse whitespace; reject control and format characters (including bidi overrides)."""
    name = " ".join(raw.split())
    if not 1 <= len(name) <= MAX_DISPLAY_NAME_LENGTH or any(
        unicodedata.category(char).startswith("C") for char in name
    ):
        raise ValidationFailedError(
            "Enter a name of 1 to 100 visible characters.",
            field="display_name",
            problems=["invalid_display_name"],
        )
    return name
