"""Migration 000000000007: job recipes become workflows, and back again."""

import json
from typing import Any

import pytest
import sqlalchemy as sa
from alembic import command

from tests.test_path_template_migration import CLOUD, JOB, PROJECT, add_row
from wah_server.db.engine import get_engine, transaction
from wah_server.db.migrate import alembic_config
from wah_server.models import WorkflowKind
from wah_server.services.workflows import list_workflows

BEFORE, AFTER = "000000000006", "000000000007"
OUTPUT = {"asset_type": "proxy", "path_template": "proxy", "link_as_proxy": True}
PRESET = {"label": "P", "resolve_preset_name": "H264", **OUTPUT}
SYNC = {
    "mode": "timecode",
    "channel": "auto",
    "retain_embedded_audio": False,
    "retain_video_metadata": False,
    "audio_sources": "all",
    "audio_asset_type": "audio",
    "audio_match": "same_roll",
}
STEPS = [
    {"type": "open_project", "resolve_project": None},
    {"type": "import"},
    {"type": "sync_audio", **SYNC},
    {"type": "render", "preset": "proxy_nas", "per": "clip"},
]
RECIPE = {"label": "Day", "description": None, "steps": STEPS}
JOB_STEPS = [
    {"index": 0, "type": "sync_audio", "options": SYNC},
    {"index": 1, "type": "render", "options": {"per": "clip"}},
]
INGEST = {
    "label": "Offload",
    "filter": None,
    "steps": [{"type": "tag", "rows": []}],
    "destinations": [],
    "verify_mode": "verified",
    "extra_checksums": [],
}


def _rows(query: str) -> list[Any]:
    with get_engine().connect() as db:
        return [tuple(row) for row in db.execute(sa.text(query))]


@pytest.fixture(autouse=True)
def old_setup() -> None:
    """A recipe with the same key as an offload workflow, and three jobs of it."""
    command.downgrade(alembic_config(), BEFORE)
    project = add_row(
        "projects", **{k: v for k, v in PROJECT.items() if k != "destination_template"}
    )
    add_row("asset_types", key="audio", label="Audio", is_system=False)
    preset = add_row("config", kind="render_preset", key="proxy_nas", body=PRESET)
    add_row("config", kind="workflow", key="day", body=INGEST)
    recipe = add_row("config", kind="job_recipe", key="day", body=RECIPE)
    cloud = add_row("config", kind="resolve_project", key="cloud", project_id=project, body=CLOUD)
    owner = {"project_id": project, "status": "written"}
    clip, sound = (add_row("assets", name=name, **owner) for name in ("A1", "T1"))
    add_row("assets", name="A1 proxy", source_asset_id=clip, render_preset_id=preset, **owner)
    job = {**JOB, "project_id": project, "recipe_id": recipe, "resolve_project_id": cloud}
    job["steps"] = JOB_STEPS
    first = add_row("resolve_jobs", **job)
    add_row("resolve_jobs", **{**job, "priority": 5})
    add_row("resolve_jobs", **{**job, "status": "completed"})
    for asset, role in ((clip, "video"), (sound, "audio")):
        add_row(
            "resolve_job_items", job_id=first, asset_id=asset, role=role, status="queued", flags=[]
        )
    command.upgrade(alembic_config(), AFTER)


def test_recipes_become_workflows() -> None:
    with transaction(write=False) as db:
        found = {w.key: w for w in list_workflows(db)}
        assert {k: w.kind for k, w in found.items()} == {
            "day": WorkflowKind.INGEST,
            "day_resolve": WorkflowKind.RESOLVE,
        }
        _, _, sync, render = found["day_resolve"].steps_json
    assert (sync["match"]["asset_type"], sync["audio_from"]) == ("audio", "same_roll")
    assert {name: render[name] for name in OUTPUT} == OUTPUT
    [(preset,)] = _rows("SELECT body FROM config WHERE kind = 'render_preset'")
    assert json.loads(preset) == {"label": "P", "resolve_preset_name": "H264"}


def test_jobs_keep_their_order_and_clips() -> None:
    assert _rows("SELECT queue_position FROM resolve_jobs ORDER BY id") == [(2,), (1,), (0,)]
    assert _rows("SELECT role, steps FROM resolve_job_items ORDER BY id") == [
        ("video", "[1]"),
        ("audio", "[0]"),
    ]
    assert _rows("SELECT name FROM assets WHERE is_proxy") == [("A1 proxy",)]


def test_downgrade_gives_the_recipes_back() -> None:
    command.downgrade(alembic_config(), BEFORE)
    [(recipe,)] = _rows("SELECT body FROM config WHERE kind = 'job_recipe'")
    assert json.loads(recipe) == RECIPE
    [(preset,)] = _rows("SELECT body FROM config WHERE kind = 'render_preset'")
    assert json.loads(preset) == PRESET
    assert json.loads(_rows("SELECT steps FROM resolve_jobs")[0][0]) == JOB_STEPS
