"""Create the PostgreSQL roles and the database, idempotently.

Needs an administrator connection: the local superuser in development and tests, or an admin role
with CREATEROLE and CREATEDB in production (Milestone 13). The statements here act on the whole
cluster, so they run from the maintenance database: the target database doesn't have to exist,
even when the administrator URL names it. Role passwords are taken from the connection URLs the
application will use, so they're defined in exactly one place.
"""

from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

from codeatlas.db.roles import APPLICATION_ROLES, OWNER_ROLE

MAINTENANCE_DATABASE = "postgres"


@dataclass(frozen=True, slots=True)
class RoleLogin:
    name: str
    password: str


def libpq_url(url: str) -> str:
    """Convert a SQLAlchemy URL (``postgresql+psycopg://``) into a libpq URI for psycopg."""
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


def _cluster_connection(admin_url: str) -> psycopg.Connection[tuple[Any, ...]]:
    url = make_url(admin_url).set(drivername="postgresql", database=MAINTENANCE_DATABASE)
    return psycopg.connect(url.render_as_string(hide_password=False), autocommit=True)


def role_login_from_url(url: str) -> RoleLogin:
    parsed = make_url(url)
    if not parsed.username or parsed.password is None:
        msg = "database URLs must include a user name and a password"
        raise ValueError(msg)
    return RoleLogin(name=parsed.username, password=str(parsed.password))


def database_name_from_url(url: str) -> str:
    name = make_url(url).database
    if not name:
        msg = "database URLs must include a database name"
        raise ValueError(msg)
    return name


def ensure_roles(admin_url: str, logins: list[RoleLogin]) -> None:
    """Create missing login roles and (re)set their attributes and passwords."""
    with _cluster_connection(admin_url) as conn:
        for login in logins:
            exists = conn.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = %s", (login.name,)
            ).fetchone()
            if exists is None:
                conn.execute(sql.SQL("CREATE ROLE {}").format(sql.Identifier(login.name)))
            conn.execute(
                sql.SQL(
                    "ALTER ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                    "NOREPLICATION NOBYPASSRLS PASSWORD {}"
                ).format(sql.Identifier(login.name), sql.Literal(login.password))
            )


def ensure_database(admin_url: str, database: str) -> None:
    """Create the database owned by the owner role; only the application roles may connect."""
    name = sql.Identifier(database)
    app_roles = sql.SQL(", ").join(sql.Identifier(role) for role in APPLICATION_ROLES)
    with _cluster_connection(admin_url) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (database,)
        ).fetchone()
        if exists is None:
            conn.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(name, sql.Identifier(OWNER_ROLE))
            )
        else:
            conn.execute(
                sql.SQL("ALTER DATABASE {} OWNER TO {}").format(name, sql.Identifier(OWNER_ROLE))
            )
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(name))
        conn.execute(
            sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO {}").format(name, app_roles)
        )


def drop_database(admin_url: str, database: str) -> None:
    with _cluster_connection(admin_url) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database))
        )
