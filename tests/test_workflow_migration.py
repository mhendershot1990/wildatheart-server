"""Migration 000000000005: offload templates become workflows that do the same.

The services only read the newest setup, so what a workflow does is checked at head."""

import json
from typing import Any

import pytest
from alembic import command
from sqlalchemy import select, text

from tests.test_path_template_migration import PROJECT, add_row
from wah_server.auth.principal import Actor
from wah_server.db.engine import transaction
from wah_server.db.migrate import alembic_config
from wah_server.models import KeepFolders, PathTemplate, Project, Workflow
from wah_server.schemas.pipeline import PipelineConfig
from wah_server.services.automatic_tags import load_automatic_tags
from wah_server.services.pipeline_config.export import export_dict
from wah_server.services.pipeline_config.importer import run_import
from wah_server.services.workflow_check import check_pasted

BEFORE, AFTER = "000000000004", "000000000005"
PATHS = {  # path template → its tag
    "audio": "audio",
    "graphics": "graphics",
    "logos": "graphics",
    "documents": "documents",
}


def _rule(action: str, asset_type: str | None = None, **more: Any) -> dict[str, Any]:
    empty = {"match_glob": None, "match_card_format": None, "match_role": None}
    rule = {**empty, "action": action, "asset_type": asset_type, "folder": None}
    return {**rule, "keep_subfolders": False, **more}


PRIMARY = "Primary storage/Projects/P1/"
CARD_RULES = [
    _rule("copy", "documents", match_role="sidecar"),  # never matched anything
    _rule("skip", match_role="system"),
    _rule("skip", match_glob="**/*.tmp"),
    _rule("copy", "audio", match_glob="**/SOUND/**"),
    _rule("in_place", "documents", match_glob="DIT/**"),
    _rule("copy", "documents", match_role="other"),
    _rule("copy", "ocf", match_role="essence"),
]
CARD = {
    "PRIVATE/M4ROOT/CLIP/C0001.MP4": ("ocf", "Video/A001/PRIVATE/M4ROOT/CLIP/C0001.MP4"),
    "PRIVATE/M4ROOT/CLIP/C0001M01.XML": (
        "ocf_sidecar",
        "Video/A001/PRIVATE/M4ROOT/CLIP/C0001M01.XML",
    ),
    "PRIVATE/M4ROOT/MEDIAPRO.XML": ("card_extras", "skip"),
    "DAY1/SOUND/T001.WAV": ("audio", "audio/DAY1/SOUND/T001.WAV"),
    "DIT/report.pdf": ("documents", "in_place"),
    "notes.pdf": ("documents", "documents/notes.pdf"),
    "old.tmp": (None, "skip"),
    "B.MOV": ("ocf", "Video/A001/B.MOV"),
}
SORT_RULES = [
    _rule("copy", "graphics", match_glob="**/Logos/**", folder="logos", keep_subfolders=True),
    _rule("copy", "graphics", match_glob="**/Titles/**", folder="graphics"),
    _rule("copy", "documents", match_glob="**/Docs/**", keep_subfolders=True),
    _rule("copy", "audio", match_role="audio"),
    # Graphics have two paths, so the user is asked; audio's path mustn't take them.
    _rule("copy", "graphics", match_role="still"),
    _rule("copy", "audio", match_glob="**/Music/**", folder="audio"),
]
DRIVE = {
    "Old/CamA/A001_C001.braw": ("ocf", "Video/CamA/A001_C001.braw"),
    "Old/Logos/New/logo.png": ("graphics", "logos/New/logo.png"),
    "Old/Titles/New/open.psd": ("graphics", "graphics/open.psd"),
    "Old/Docs/Legal/release.pdf": ("documents", "documents/Legal/release.pdf"),
    "Old/Mix/mix.wav": ("audio", "audio/mix.wav"),
    "Old/Music/cover.jpg": ("graphics", "no path"),
}
# It kept the source's folders in the project folder, for which there is no path. No row is
# about the camera files, so they wait for the user.
AS_IS = {
    "Old/CamA/A001_C001.braw": ("ocf", "wait"),
    "Old/Mix/mix.wav": ("audio", "no path"),
    "Old/Docs/release.pdf": ("documents", "in_place"),
}
AS_IS_RULES = [
    _rule("copy", "audio", match_role="audio", folder="audio"),
    _rule("in_place", "documents", match_glob="**/Docs/**"),
]
TEMPLATES = {"rules": CARD_RULES, "sort": SORT_RULES, "as_is": AS_IS_RULES}
OLD_TAGS = {
    "Old/Pictures": {"asset_type": "graphics", "folder": "logos"},
    "Old/Music": {"asset_type": "audio", "keep_subfolders": True},
    "Old/Mix": {"folder": "audio", "keep_subfolders": False, "roll": "MIX"},
}
OFFLOAD = {
    "name": "A001",
    "card_format": "generic",
    "card_status": "registered",
    "status": "registering",
    "layout": "sort",
    "attempt": 2,
    "source_root": "/Volumes/A001",
    "is_reoffload": True,
    "expected_file_count": 1,
    "expected_bytes": 1,
    "planned_file_count": 0,
    "planned_bytes": 0,
    "past_copy_job_ids": [],
    "excluded_paths": [],
    "tags": OLD_TAGS,
}


def _path(key: str, asset_type: str, folder: str, **more: Any) -> int:
    body = {"label": key, "type": "copy", "asset_type": asset_type, "storage_root": "primary"}
    rest = {"folder": folder, "file_name": None, "create_on_project_start": False}
    return add_row("config", kind="path_template", key=key, body={**body, **rest}, **more)


@pytest.fixture(autouse=True)
def template_ids() -> dict[str, int]:
    """A database with old setup and an offload, upgraded; the ids of its templates."""
    command.downgrade(alembic_config(), BEFORE)
    project = {k: v for k, v in PROJECT.items() if k != "destination_template"}
    project_id = add_row("projects", **project)
    for key in ("audio", "graphics", "documents"):
        add_row("asset_types", key=key, label=key, is_system=False)
    for key, asset_type in PATHS.items():
        _path(key, asset_type, f"{{project_path}}/{key}")
    _path("old_audio", "audio", "{project_path}/Old", archived_at="2026-01-01T00:00:00.000Z")
    # Another project's extra path must not make the studio's unclear.
    _path("ocf", "ocf", "{project_path}/Video/{roll}", project_id=project_id)
    other = add_row("projects", **{**project, "code": "P2", "root_path": "Projects/P2"})
    _path("ocf_b", "ocf", "{project_path}/B", project_id=other)
    ids = {}
    rest = {"destinations": ["NAS"], "verify_mode": "paranoid", "extra_checksums": ["md5"]}
    for layout, rules in TEMPLATES.items():
        body = {"label": layout, "layout": layout, "rules": rules, **rest}
        ids[layout] = add_row("config", kind="offload_template", key=layout, body=body)
    before = {"status": "completed", "layout": "rules", "as_is_folder": None, "attempt": 1}
    before |= {"template_id": ids["rules"], "tags": {"A": {"folder": "audio"}}}
    add_row(
        "offloads",
        project_id=project_id,
        template_id=ids["sort"],
        previous_attempt=before,
        **OFFLOAD,
    )
    command.upgrade(alembic_config(), AFTER)
    return ids


@pytest.fixture
def at_head() -> None:
    command.upgrade(alembic_config(), "head")


@pytest.mark.usefixtures("at_head")
@pytest.mark.parametrize(("key", "expected"), [("rules", CARD), ("sort", DRIVE), ("as_is", AS_IS)])
def test_a_workflow_does_what_its_template_did(
    key: str, expected: dict[str, tuple[str | None, str]]
) -> None:
    with transaction(write=False) as db:
        workflow = db.scalars(select(Workflow).where(Workflow.key == key)).one()
        project = db.scalars(select(Project).where(Project.code == "P1")).one()
        files = check_pasted(db, workflow, project, expected).files
        saved = (workflow.destinations, workflow.verify_mode, workflow.extra_checksums)
    done = {
        f.path: (
            f.asset_type,
            " ".join(f.targets).removeprefix(PRIMARY)
            or ("no path" if f.action == "copy" else f.action),
        )
        for f in files
    }
    assert done == expected
    assert saved == (["NAS"], "verified_with_source", ["md5"])


@pytest.mark.usefixtures("at_head")
def test_the_upgraded_setup_loads_and_reimports_unchanged() -> None:
    with transaction(write=False) as db:
        exported = PipelineConfig.model_validate(export_dict(db))
        paths = db.scalars(select(PathTemplate)).all()
        assert not [p.key for p in paths if "asset_type" in p.data.model_dump()]
        rows = load_automatic_tags(db).rows
    assert [json.loads(row.match.model_dump_json(exclude_none=True)) for row in rows] == [
        {"asset_type": "ocf", "role": "sidecar"},
        *({"card_format": f} for f in ("red", "sony_xavc", "sony_xocn", "canon", "braw", "arri")),
        {"role": "card_index"},
    ]
    assert [row.asset_type for row in rows] == ["ocf_sidecar", *["ocf"] * 6, "card_extras"]
    assert run_import(Actor.system("test"), exported, dry_run=True, archive=False) == []


def test_offloads_keep_their_picks(template_ids: dict[str, int]) -> None:
    query = text("SELECT workflow_id, copy_rows, tags, previous_attempt FROM offloads")
    with transaction(write=False) as db:
        workflow_id, *saved = db.execute(query).one()
    copy_rows, picked, before = (json.loads(value) for value in saved)
    assert (workflow_id, copy_rows) == (template_ids["sort"], [])
    assert [(tag.get("path_template"), tag["keep"]) for tag in picked.values()] == [
        ("logos", KeepFolders.TOGETHER),
        (None, KeepFolders.ALL),
        ("audio", KeepFolders.TOGETHER),
    ]
    assert picked["Old/Mix"]["roll"] == "MIX"
    assert before == {
        "status": "completed",
        "attempt": 1,
        "workflow_id": template_ids["rules"],
        "copy_rows": [],
        "tags": {"A": {"path_template": "audio"}},
    }
