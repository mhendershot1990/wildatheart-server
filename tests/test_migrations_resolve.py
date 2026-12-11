"""The Resolve jobs migration adds its tables and steps down and back up cleanly."""

from alembic import command
from sqlalchemy import inspect, text

from wah_server.db.engine import get_engine, transaction
from wah_server.db.migrate import alembic_config

BEFORE_RESOLVE_JOBS = "5c1e7a9d3b20"
TABLES = {
    "resolve_projects",
    "render_presets",
    "job_recipes",
    "resolve_jobs",
    "resolve_job_items",
    "proxies",
    "worker_cloud_loads",
    "project_asset_sources",
}


def _tables() -> set[str]:
    return set(inspect(get_engine()).get_table_names())


def test_round_trip_keeps_existing_workstations() -> None:
    config = alembic_config()
    assert _tables() >= TABLES
    command.downgrade(config, BEFORE_RESOLVE_JOBS)
    assert not TABLES & _tables()
    with transaction(write=True) as db:
        db.execute(
            text(
                "INSERT INTO workstations (uuid, hostname, display_name, os, nas_mount_path,"
                " is_render_node, created_at, updated_at, version) VALUES ('w1', 'bay', 'Bay',"
                " 'macos', '/Volumes/WAH', 1, '2026-01-01T00:00:00.000Z',"
                " '2026-01-01T00:00:00.000Z', 1)"
            )
        )
    command.upgrade(config, "head")
    command.check(config)
    assert _tables() >= TABLES
    with transaction(write=False) as db:
        assert db.execute(text("SELECT hostname, is_render_node FROM workstations")).all() == [
            ("bay", 1)
        ]
