"""Migration 000000000004: old path profiles become path templates, and back again."""

import json
from typing import Any

import pytest
import sqlalchemy as sa
from alembic import command

from wah_server.db.base import new_uuid
from wah_server.db.engine import get_engine
from wah_server.db.migrate import alembic_config

BEFORE, AFTER = "000000000003", "000000000004"
NOW = "2026-01-01T00:00:00.000Z"
OLD_PROFILE = {
    "label": "Old",
    "asset_type": "ocf",
    "folder_template": "Audio/{roll}",
    "filename_template": None,
    "version_padding": 3,
    "app": "any",
    "storage_root": "primary",
    "scope": "project",
    "create_on_project_start": False,
}
MASTERS = {
    **OLD_PROFILE,
    "asset_type": "proxy",
    "folder_template": "Masters/{project_code}",
    "filename_template": "{timeline}_v{version}.{ext}",
    "version_padding": 2,
    "app": "resolve",
    "scope": "root",
}
PRESET = {
    "label": "Masters",
    "resolve_preset_name": "H264",
    "asset_type": "proxy",
    "path_profile": "masters",
    "link_as_proxy": False,
}
TIMELINE = {"type": "build_timeline", "name": "{session}_{date}", "bin": "{date}"}
CLOUD = {"label": "Cloud", "kind": "cloud", "cloud_media_profile": "ocf", "is_main": True}
PROJECT = {
    "code": "P1",
    "name": "P",
    "status": "active",
    "storage_root_id": 1,
    "root_path": "Projects/P1",
    "required_copies": 2,
    "destination_template": "Footage/{roll}",
    "project_days": [],
    "cameras": [],
    "fields": {},
}
JOB_STEP = {"index": 0, "type": "render", "options": {"path_profile": "masters"}}
JOB = {
    "project_day": 1,
    "unit": "Main",
    "target": "any_render_node",
    "status": "queued",
    "steps": [JOB_STEP],
    "priority": 0,
    "attempts": 0,
    "max_attempts": 3,
}


def add_row(table: str, **values: Any) -> int:
    """One old row, with the uuid, timestamps and version its table has; returns its id."""
    with get_engine().begin() as db:
        old = sa.Table(table, sa.MetaData(), autoload_with=db)
        filled = {"uuid": new_uuid(), "created_at": NOW, "updated_at": NOW, "version": 1}
        row = {name: value for name, value in filled.items() if name in old.c} | values
        return db.execute(sa.insert(old).values(row).returning(old.c.id)).scalar_one()


def _one(query: str, **values: str) -> Any:
    with get_engine().connect() as db:
        return db.execute(sa.text(query), values).scalar_one()


def _body(kind: str, key: str) -> dict[str, Any]:
    query = "SELECT body FROM config WHERE kind = :kind AND key = :key"
    return json.loads(_one(query, kind=kind, key=key))


@pytest.fixture
def masters_id() -> int:
    """A database from before the change; returns the id of the profile its asset names."""
    command.downgrade(alembic_config(), BEFORE)
    project = add_row("projects", **PROJECT)
    add_row("config", kind="path_profile", key="audio", body=OLD_PROFILE)
    masters = add_row("config", kind="path_profile", key="masters", body=MASTERS)
    add_row("config", kind="render_preset", key="masters", body=PRESET)
    recipe = add_row(
        "config", kind="job_recipe", key="day", body={"label": "D", "steps": [TIMELINE]}
    )
    cloud = add_row("config", kind="resolve_project", key="cloud", project_id=project, body=CLOUD)
    render = {"asset_type_id": 2, "name": "Cut_v01", "status": "written", "version_number": 1}
    add_row("assets", project_id=project, path_profile_id=masters, folder="Masters/P1", **render)
    add_row("resolve_jobs", project_id=project, recipe_id=recipe, resolve_project_id=cloud, **JOB)
    return masters


def test_upgrade_rewrites_old_setup(masters_id: int) -> None:
    command.upgrade(alembic_config(), AFTER)
    audio, masters = _body("path_template", "audio"), _body("path_template", "masters")
    assert audio == {
        "label": "Old",
        "type": "copy",
        "asset_type": "ocf",
        "storage_root": "primary",
        "folder": "{project_path}/Audio/{roll}",
        "file_name": None,
        "create_on_project_start": False,
    }
    assert (masters["type"], masters["folder"]) == ("render", "Masters/{project_code}")
    assert masters["file_name"] == "{timeline}_v{version:02}.{ext}"
    root = _body("path_template", "project_root")
    assert (root["type"], root["folder"]) == ("folder", "Projects/{project_code}")
    assert _body("app_setting", "project_folder") == {"value": "project_root"}

    assert _body("render_preset", "masters")["path_template"] == "masters"
    assert _body("resolve_project", "cloud")["cloud_media_template"] == "ocf"
    timeline = _body("job_recipe", "day")["steps"][0]
    assert (timeline["name"], timeline["bin"]) == ("{session}_{day_date}", "{day_date}")
    [step] = json.loads(_one("SELECT steps FROM resolve_jobs"))
    assert step["options"] == {"path_template": "masters"}
    assert _one("SELECT path_template_id FROM assets") == masters_id


def test_downgrade_gives_the_old_setup_back(masters_id: int) -> None:
    command.upgrade(alembic_config(), AFTER)
    command.downgrade(alembic_config(), BEFORE)
    assert _body("path_profile", "audio") == OLD_PROFILE
    assert _body("path_profile", "masters") == MASTERS
    assert _body("path_profile", "project_root")["scope"] == "root"
    assert _body("render_preset", "masters") == PRESET
    assert _body("resolve_project", "cloud") == CLOUD
    assert _body("job_recipe", "day")["steps"] == [TIMELINE]
    assert json.loads(_one("SELECT steps FROM resolve_jobs")) == [JOB_STEP]
    assert _one("SELECT path_profile_id FROM assets") == masters_id
    assert _one("SELECT count(*) FROM config WHERE kind = 'app_setting'") == 0


@pytest.mark.parametrize(
    ("moved", "folder", "root_id", "after"),
    [
        ({"scope": "project", "storage_root": "cache"}, "M", 2, "Projects/P1/M"),
        ({"folder_template": "{project_path}/M"}, "Projects/P1/M", 1, "M"),
    ],
)
def test_versions_keep_counting(
    moved: dict[str, str], folder: str, root_id: int, after: str
) -> None:
    """Next version numbers are looked up by folder, so written files get the new one."""
    command.downgrade(alembic_config(), BEFORE)
    add_row("storage_roots", key="cache", label="Cache")
    project = add_row("projects", **PROJECT)
    body = {**MASTERS, "folder_template": "M", **moved}
    profile = add_row("config", kind="path_profile", key="masters", body=body)
    made = {"project_id": project, "asset_type_id": 2}
    render = {"name": "T_v01", "status": "written", "version_number": 1, "folder": folder}
    asset = add_row("assets", path_profile_id=profile, **made, **render)
    file = {"filename": "T.mov", "extension": "mov", "role": "essence", "asset_id": asset}
    places = {"relative_path": f"{folder}/T.mov", "path": "Projects/P1/M/T.mov"}
    add_row("asset_files", storage_root_id=root_id, **made, **file, **places)

    command.upgrade(alembic_config(), AFTER)
    assert _one("SELECT folder FROM assets") == after
    command.downgrade(alembic_config(), BEFORE)
    assert _one("SELECT relative_path FROM asset_files") == "M/T.mov"
