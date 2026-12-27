"""Migration 000000000008: a row per planned copy, and several paths per file, and back."""

import json
from typing import Any

import pytest
from alembic import command
from sqlalchemy import select, text

from tests.test_path_template_migration import NOW, PROJECT, add_row
from wah_server.db.engine import get_engine, transaction
from wah_server.db.migrate import alembic_config
from wah_server.models import CopyJob, Offload, Workflow
from wah_server.services.copy_job_plan import plan_page
from wah_server.services.offload_commit import read_copy_rows, read_tags

BEFORE = "000000000007"
OLD_ROW = {"match": {"asset_type": "ocf"}, "path_template": "ocf", "in_place": False, "keep": "all"}
OLD_TAG = {"A": {"path_template": "ocf", "workflow": "W-1", "roll": "X"}}
OFFLOAD = {
    "name": "A001",
    "card_format": "generic",
    "card_status": "offloading",
    "status": "copying",
    "attempt": 1,
    "source_root": "/Volumes/A001",
    "is_reoffload": False,
    "expected_file_count": 3,
    "expected_bytes": 30,
    "waiting_file_count": 0,
    "excluded_paths": [],
    "copy_rows": [OLD_ROW],
    "tags": OLD_TAG,
    "committed_at": NOW,
}
JOB = {"attempt": 1, "verify_mode": "verified", "extra_checksums": [], "planned_bytes": 20}


def _rows(query: str) -> list[tuple[Any, ...]]:
    with get_engine().connect() as db:
        return [tuple(row) for row in db.execute(text(query))]


def _destination(job: int, label: str, root: int | None, attempt: int) -> int:
    on_drive = "shuttle:S1/P1", "/Volumes/S1/P1"
    path, absolute = ("Projects/P1", "/Volumes/NAS/Projects/P1") if root else on_drive
    places = {"destination_path": path, "absolute_destination_path": absolute}
    return add_row(
        "offload_destinations",
        copy_job_id=job,
        label=label,
        storage_root_id=root,
        attempt=attempt,
        **places,
    )


@pytest.fixture(autouse=True)
def copying() -> None:
    """A job that retries its NAS: `a.mov` is there already, `b.mov` isn't. And one that isn't
    committed yet."""
    command.downgrade(alembic_config(), BEFORE)
    project = {k: v for k, v in PROJECT.items() if k != "destination_template"}
    project_id = add_row("projects", **project)
    steps = [{"type": "copy", "rows": [OLD_ROW]}]
    body = {"label": "Card", "filter": None, "steps": steps, "destinations": []}
    body |= {"verify_mode": "verified", "extra_checksums": []}
    add_row("config", kind="workflow", key="card", body=body)
    ids = {"project_id": project_id}
    ids["offload_id"] = add_row("offloads", **ids, **OFFLOAD)
    ids["asset_id"] = add_row("assets", **ids, name="A", status="partial", is_proxy=False)
    owner = {"offload_id": ids["offload_id"], "planned_file_count": 2, **JOB}
    job = add_row("copy_jobs", **owner, status="copying", committed_at=NOW)
    waiting = add_row("copy_jobs", **owner, status="registering")
    _destination(job, "NAS", 1, 1)
    _destination(job, "Shuttle", None, 1)
    nas = _destination(job, "NAS", 1, 2)
    _destination(waiting, "NAS", 1, 1)
    file = {**ids, "extension": "mov", "role": "essence", "checksum": "sum", "size_bytes": 10}
    for name, status in (("a.mov", "copied"), ("b.mov", "expected")):
        source = add_row(
            "asset_files",
            **file,
            filename=name,
            card_relative_path=name,
            relative_path=f"V/{name}",
            plan_state="planned",
            copy_status=status,
            attempt=1,
            copy_job_id=job,
        )
        if status == "copied":
            copy = {"source_file_id": source, "offload_destination_id": nas, "storage_root_id": 1}
            add_row("asset_files", **file, **copy, filename=name, path=f"Projects/P1/V/{name}")


def test_a_running_job_keeps_its_plan() -> None:
    command.upgrade(alembic_config(), "head")
    with transaction(write=False) as db:
        running, waiting = db.scalars(select(CopyJob).order_by(CopyJob.id))
        lines = plan_page(db, running.uuid, 1).lines
        assert [d.label for d in running.destinations] == ["NAS", "Shuttle", "NAS"]
        assert (waiting.to_locations, waiting.destinations) == (True, [])
    assert {line.path: line.targets for line in lines} == {
        name: {"/Volumes/NAS/Projects/P1": f"V/{name}", "/Volumes/S1/P1": f"V/{name}"}
        for name in ("a.mov", "b.mov")
    }
    copies = "SELECT path, copy_status FROM asset_files WHERE source_file_id IS NOT NULL"
    assert sorted(_rows(copies)) == [
        ("Projects/P1/V/a.mov", "copied"),
        ("Projects/P1/V/b.mov", "expected"),
        ("shuttle:S1/P1/V/a.mov", "expected"),
        ("shuttle:S1/P1/V/b.mov", "expected"),
    ]


def test_picks_and_workflows_can_have_several_paths_after() -> None:
    command.upgrade(alembic_config(), "head")
    with transaction(write=False) as db:
        offload = db.scalars(select(Offload)).one()
        tag, [row] = read_tags(offload)["A"], read_copy_rows(offload)
        assert (tag.path_templates, tag.workflows, tag.roll) == (["ocf"], ["W-1"], "X")
        workflow = db.scalars(select(Workflow)).one()
        assert (
            row.path_templates
            == workflow.data.model_dump()["steps"][0]["rows"][0]["path_templates"]
        )


def test_and_back() -> None:
    kept = (
        "SELECT id, path, relative_path, copy_status, copy_job_id FROM asset_files ORDER BY id",
        "SELECT body FROM config WHERE kind = 'workflow'",
    )
    before = [_rows(query) for query in kept]
    command.upgrade(alembic_config(), "head")
    command.downgrade(alembic_config(), BEFORE)
    assert [_rows(kept[0]), json.loads(_rows(kept[1])[0][0])] == [
        before[0],
        json.loads(before[1][0][0]),
    ]
    assert json.loads(_rows("SELECT tags FROM offloads")[0][0]) == OLD_TAG
