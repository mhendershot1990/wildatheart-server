"""Alembic environment: migrates the database at WAH_DB_PATH using the app's engine settings."""

from logging.config import fileConfig

from alembic import context

import wah_server.models  # noqa: F401 — registers every table on Base.metadata
from wah_server.db.base import Base
from wah_server.db.engine import get_engine

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logging", True):
    fileConfig(config.config_file_name)


def run_migrations() -> None:
    engine = config.attributes.get("engine") or get_engine()
    with engine.connect() as connection:
        # A batch ALTER rebuilds a table (copy, drop, rename), which foreign keys pointing at
        # it would refuse. The SQLite recipe: keys off for the migration (the pragma only
        # works outside a transaction, so it goes straight to the driver), then check them.
        raw = connection.connection.driver_connection
        if raw is None:
            raise RuntimeError("no database connection")
        raw.execute("PRAGMA foreign_keys = OFF")
        try:
            context.configure(
                connection=connection,
                target_metadata=Base.metadata,
                render_as_batch=True,  # SQLite needs table rebuilds for most ALTERs
                compare_type=True,
            )
            with context.begin_transaction():
                context.run_migrations()
            violations = raw.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise RuntimeError(f"foreign key violations after migrating: {violations[:5]}")
        finally:
            raw.execute("PRAGMA foreign_keys = ON")


if context.is_offline_mode():
    raise SystemExit("Offline (--sql) migrations are not supported.")
run_migrations()
