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
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            render_as_batch=True,  # SQLite needs table rebuilds for most ALTERs
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("Offline (--sql) migrations are not supported.")
run_migrations()
