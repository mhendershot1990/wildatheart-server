"""The migration chain matches the models and can step down and back up."""

from alembic import command
from sqlalchemy import inspect, text

from wah_server.db.engine import get_engine, transaction
from wah_server.db.migrate import alembic_config, current_revision, head_revision

ASSET_PROFILES_REVISION = "73b78d2ac4fa"


def _tables() -> set[str]:
    return set(inspect(get_engine()).get_table_names())


def test_models_match_the_migrations() -> None:
    command.check(alembic_config())  # raises if autogenerate would emit anything


def test_downgrade_one_then_upgrade_again() -> None:
    config = alembic_config()
    before = _tables()
    command.downgrade(config, "-1")
    assert current_revision() != head_revision()
    assert _tables() < before, "the newest migration's tables are gone"
    command.upgrade(config, "head")
    assert current_revision() == head_revision()
    assert _tables() == before
    command.check(config)


def test_custom_destination_templates_become_ocf_overrides() -> None:
    config = alembic_config()
    command.downgrade(config, f"{ASSET_PROFILES_REVISION}-1")
    with transaction(write=True) as db:
        for uuid, code, template in [
            ("00000000-0000-7000-8000-00000000000a", "A", "Rushes/{camera}/{roll}"),
            ("00000000-0000-7000-8000-00000000000b", "B", "Footage/D{day:02}/{camera}/{roll}"),
        ]:
            db.execute(
                text(
                    "INSERT INTO projects (uuid, code, name, status, root_path, required_copies,"
                    " destination_template, created_at, updated_at, version) VALUES"
                    " (:u, :c, :c, 'active', :r, 2, :t, '2026-01-01T00:00:00.000Z',"
                    " '2026-01-01T00:00:00.000Z', 1)"
                ),
                {
                    "u": uuid,
                    "c": code,
                    "r": f"Projects/{code}",
                    "t": template,
                },
            )
    command.upgrade(config, "head")
    with transaction(write=False) as db:
        rows = db.execute(
            text(
                "SELECT p.code, pp.folder_template FROM path_profiles pp"
                " JOIN projects p ON p.id = pp.project_id WHERE pp.key = 'ocf'"
            )
        ).all()
    assert rows == [("A", "Rushes/{camera}/{roll}")], "only the non-default template is copied"
