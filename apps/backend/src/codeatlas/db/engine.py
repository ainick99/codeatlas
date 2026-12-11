"""SQLAlchemy engine factory (synchronous SQLAlchemy 2 over psycopg 3, ADR-0006)."""

from sqlalchemy import Engine, create_engine, text

from codeatlas.core.config import Settings


def create_db_engine(settings: Settings, *, application_name: str) -> Engine:
    """Create a pooled engine. No connection is opened until first use.

    ``hide_parameters`` keeps bound values (which may hold user data) out of exception messages
    and logs.
    """
    return create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_pool_size,
        pool_timeout=10,
        hide_parameters=True,
        connect_args={
            "connect_timeout": settings.db_connect_timeout_seconds,
            "application_name": application_name,
        },
    )


def ping_database(engine: Engine) -> None:
    """Raise if the database can't answer a trivial query."""
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


def schema_revision(engine: Engine) -> str | None:
    """The Alembic revision the database is at (None before the first migration)."""
    with engine.connect() as connection:
        revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
    return None if revision is None else str(revision)
