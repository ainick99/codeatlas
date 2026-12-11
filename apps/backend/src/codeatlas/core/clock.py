"""The application's clock: timezone-aware UTC, so comparisons with the database never mix naive
and aware datetimes."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)
