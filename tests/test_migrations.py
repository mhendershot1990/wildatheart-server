"""The migrations match the models and can step down and back up."""

from alembic import command
from sqlalchemy import inspect

from wah_server.db.engine import get_engine
from wah_server.db.migrate import alembic_config, current_revision, head_revision


def _tables() -> set[str]:
    return set(inspect(get_engine()).get_table_names())


def test_models_match_the_migrations() -> None:
    command.check(alembic_config())  # raises if autogenerate would emit anything


def test_downgrade_one_then_upgrade_again() -> None:
    config = alembic_config()
    before = _tables()
    command.downgrade(config, "-1")
    assert current_revision() != head_revision()
    command.upgrade(config, "head")
    assert current_revision() == head_revision()
    assert _tables() == before
    command.check(config)
