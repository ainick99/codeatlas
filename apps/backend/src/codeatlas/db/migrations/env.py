"""Alembic environment. Migrations run only through ``codeatlas.db.migrate``, which passes an
open owner-role connection in ``config.attributes["connection"]``."""

from alembic import context
from sqlalchemy import Connection

import codeatlas.db.models  # noqa: F401 - registers every table on Base.metadata
from codeatlas.db.base import Base


def run_migrations() -> None:
    if context.is_offline_mode():
        msg = "offline (SQL script) migrations aren't supported"
        raise RuntimeError(msg)
    connection = context.config.attributes.get("connection")
    if not isinstance(connection, Connection):
        msg = "run migrations with `python -m codeatlas.db.migrate`"
        raise RuntimeError(msg)
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


run_migrations()
