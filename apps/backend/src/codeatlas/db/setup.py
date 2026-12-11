"""Prepare the database: roles, database, migrations. Idempotent; run before the API starts.

    python -m codeatlas.db.setup

Reads CODEATLAS_DB_ADMIN_URL (administrator), CODEATLAS_MIGRATION_DATABASE_URL (owner role),
CODEATLAS_APP_DATABASE_URL and CODEATLAS_WORKER_DATABASE_URL (application roles). All four must
point to the same database.
"""

import logging

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from codeatlas.db.bootstrap import (
    database_name_from_url,
    ensure_database,
    ensure_roles,
    role_login_from_url,
)
from codeatlas.db.migrate import current_revision, upgrade
from codeatlas.db.roles import APP_ROLE, OWNER_ROLE, WORKER_ROLE

logger = logging.getLogger("codeatlas.db.setup")


class DatabaseSetupSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CODEATLAS_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    db_admin_url: SecretStr
    migration_database_url: SecretStr
    app_database_url: SecretStr
    worker_database_url: SecretStr


def setup_database(admin_url: str, owner_url: str, app_url: str, worker_url: str) -> str:
    """Create roles and database if needed and migrate to head. Returns the database name."""
    expected = {OWNER_ROLE: owner_url, APP_ROLE: app_url, WORKER_ROLE: worker_url}
    logins = []
    for role, url in expected.items():
        login = role_login_from_url(url)
        if login.name != role:
            msg = f"the URL for the {role} role connects as {login.name!r}"
            raise ValueError(msg)
        logins.append(login)
    databases = {database_name_from_url(url) for url in expected.values()}
    if len(databases) != 1:
        msg = "owner, app and worker URLs must point to the same database"
        raise ValueError(msg)
    database = databases.pop()

    ensure_roles(admin_url, logins)
    ensure_database(admin_url, database)
    upgrade(owner_url)
    return database


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    settings = DatabaseSetupSettings()
    owner_url = settings.migration_database_url.get_secret_value()
    database = setup_database(
        settings.db_admin_url.get_secret_value(),
        owner_url,
        settings.app_database_url.get_secret_value(),
        settings.worker_database_url.get_secret_value(),
    )
    logger.info("database %s ready at revision %s", database, current_revision(owner_url))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
