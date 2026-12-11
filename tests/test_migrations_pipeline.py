"""The pipeline-config migrations keep every existing project, mount and asset path."""

from alembic import command
from sqlalchemy import text

from wah_server.db.engine import transaction
from wah_server.db.migrate import alembic_config

BEFORE_STORAGE_ROOTS = "76745e07596b"
STAMP = "2026-01-01T00:00:00.000Z"


def _insert(sql: str, **params: object) -> None:
    with transaction(write=True) as db:
        db.execute(text(sql), {"stamp": STAMP, **params})


def _rows(sql: str) -> list[tuple]:
    with transaction(write=False) as db:
        return [tuple(row) for row in db.execute(text(sql)).all()]


def _seed_old_data() -> None:
    """A workstation, a project with a hand-typed root and an override, and one asset."""
    _insert(
        "INSERT INTO workstations (uuid, hostname, display_name, os, nas_mount_path,"
        " is_render_node, created_at, updated_at, version) VALUES ('w1', 'bay', 'Bay', 'macos',"
        " '/Volumes/WAH', 0, :stamp, :stamp, 1)"
    )
    _insert(
        "INSERT INTO projects (uuid, code, name, status, root_path, required_copies,"
        " destination_template, created_at, updated_at, version) VALUES ('p1', 'OLD', 'Old',"
        " 'active', 'Clients/Old Job', 2, 'Rushes/{roll}', :stamp, :stamp, 1)"
    )
    _insert(
        "INSERT INTO path_profiles (uuid, project_id, key, label, asset_type_id,"
        " folder_template, version_padding, app, created_at, updated_at, version) VALUES"
        " ('pp1', (SELECT id FROM projects), 'ocf', 'OCF',"
        " (SELECT id FROM asset_types WHERE key = 'ocf'), 'Rushes/{roll}', 3, 'launcher',"
        " :stamp, :stamp, 1)"
    )
    _insert(
        "INSERT INTO project_assets (uuid, project_id, asset_type_id, relative_path, folder,"
        " status, created_at, updated_at, version) VALUES ('a1', (SELECT id FROM projects),"
        " (SELECT id FROM asset_types WHERE key = 'edit'), 'Edit/cut_v001.mov', 'Edit',"
        " 'written', :stamp, :stamp, 1)"
    )


def _check_old_data_kept() -> None:
    assert _rows(
        "SELECT p.root_path, p.destination_template, r.key FROM projects p"
        " JOIN storage_roots r ON r.id = p.storage_root_id"
    ) == [("Clients/Old Job", "Rushes/{roll}", "primary")]
    assert _rows(
        "SELECT r.key, m.mount_path FROM workstation_mounts m"
        " JOIN storage_roots r ON r.id = m.storage_root_id"
    ) == [("primary", "/Volumes/WAH")]
    assert _rows(
        "SELECT folder_template, scope FROM path_profiles WHERE project_id IS NOT NULL"
    ) == [("Rushes/{roll}", "project")]
    assert _rows("SELECT relative_path, root_relative_path FROM project_assets") == [
        ("Edit/cut_v001.mov", "Clients/Old Job/Edit/cut_v001.mov")
    ]
    # Unused starter types are gone; `edit` is used by the asset, so it stays.
    assert _rows("SELECT key FROM asset_types ORDER BY key") == [("edit",), ("ocf",), ("proxy",)]
    assert _rows("SELECT folder_template, scope FROM path_profiles WHERE key = 'project_root'") == [
        ("Projects/{project_code}", "root")
    ]


def test_existing_data_survives_upgrade_and_round_trip() -> None:
    config = alembic_config()
    command.downgrade(config, BEFORE_STORAGE_ROOTS)
    _seed_old_data()
    command.upgrade(config, "head")
    _check_old_data_kept()
    command.downgrade(config, BEFORE_STORAGE_ROOTS)
    assert _rows("SELECT root_path, nas_mount_path FROM projects, workstations") == [
        ("Clients/Old Job", "/Volumes/WAH")
    ]
    command.upgrade(config, "head")
    command.check(config)
    _check_old_data_kept()
