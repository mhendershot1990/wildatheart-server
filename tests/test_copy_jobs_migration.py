"""Migration 000000000006: an offload's one job becomes a copy job per attempt, and back."""

import json
from typing import Any

import pytest
from alembic import command
from sqlalchemy import select, text

from tests.test_path_template_migration import NOW, PROJECT, add_row
from wah_server.db.engine import get_engine, transaction
from wah_server.db.migrate import alembic_config
from wah_server.models import CopyJob, Issue

BEFORE, AFTER = "000000000005", "000000000006"
OFFLOAD = {
    "name": "A001",
    "card_format": "generic",
    "card_status": "has_issues",
    "status": "failed",
    "attempt": 2,
    "source_root": "/Volumes/A001",
    "is_reoffload": True,
    "expected_file_count": 3,
    "expected_bytes": 30,
    "planned_file_count": 2,
    "planned_bytes": 20,
    "copy_job_id": "JOB-2",
    "past_copy_job_ids": ["JOB-1"],
    "excluded_paths": [],
    "copy_rows": [],
    "tags": {},
    "committed_at": NOW,
    "started_at": NOW,
}
FILES = {  # path → plan state, copy status, attempt
    "a.mov": ("planned", "secured", 2),
    "b.mov": ("planned", "failed", 2),
    "c.txt": ("not_planned", "not_planned", 2),
    "old.mov": ("planned", "secured", 1),
}
STEPS = [{"type": "tag", "rows": []}, {"type": "copy", "rows": []}]


def _rows(query: str) -> list[tuple[Any, ...]]:
    with get_engine().connect() as db:
        return [tuple(row) for row in db.execute(text(query))]


def _file(ids: dict[str, int], name: str, **more: Any) -> int:
    shared = {"filename": name, "extension": "mov", "role": "essence", "checksum": f"sum-{name}"}
    return add_row("asset_files", **ids, **shared, **more)


def _offload() -> dict[str, int]:
    """The project, the offload with its workflow, and an asset; their ids."""
    project = {k: v for k, v in PROJECT.items() if k != "destination_template"}
    project_id = add_row("projects", **project)
    body = {"label": "Card", "filter": None, "steps": STEPS, "destinations": []}
    body |= {"verify_mode": "standard", "extra_checksums": []}
    workflow_id = add_row("config", kind="workflow", key="card", body=body)
    offload_id = add_row("offloads", project_id=project_id, workflow_id=workflow_id, **OFFLOAD)
    ids = {"project_id": project_id, "offload_id": offload_id}
    return {**ids, "asset_id": add_row("assets", **ids, name="A", status="partial")}


def _destination(offload_id: int, attempt: int) -> int:
    return add_row(
        "offload_destinations",
        offload_id=offload_id,
        offload_attempt=attempt,
        label="NAS",
        destination_path="Projects/P1",
        absolute_destination_path="/Volumes/NAS/Projects/P1",
        copy_job_id=f"JOB-{attempt}",
        copy_destination_id="D-0",
        attempt=1,
        state="failed",
    )


@pytest.fixture(autouse=True)
def old_offload() -> None:
    """Two attempts, a verified copy from each, and an open issue on each."""
    command.downgrade(alembic_config(), BEFORE)
    ids = _offload()
    files = {
        path: _file(
            ids, path, card_relative_path=path, plan_state=plan, copy_status=copy, attempt=n
        )
        for path, (plan, copy, n) in FILES.items()
    }
    issue = {"offload_id": ids["offload_id"], "severity": "error", "detected_at": NOW}
    for attempt, path in ((1, "old.mov"), (2, "a.mov")):
        destination = {"offload_destination_id": _destination(ids["offload_id"], attempt)}
        copy = {"source_file_id": files[path], "path": f"Projects/P1/{path}", "verified_at": NOW}
        _file(ids, path, **copy, **destination)
        failed = {"kind": "transfer_failed", "message": f"try {attempt}"}
        add_row("issues", **issue, **destination, **failed)
    add_row("issues", **issue, asset_file_id=files["b.mov"], kind="missing_file", message="b.mov")


KEPT = (
    "SELECT id, card_relative_path, path, plan_state, copy_status, attempt, checksum,"
    " source_file_id, offload_destination_id, verified_at FROM asset_files ORDER BY id",
    "SELECT id, offload_id, offload_destination_id, asset_file_id, kind, message, resolved_at"
    " FROM issues ORDER BY id",
    "SELECT id, label, destination_path, absolute_destination_path, state"
    " FROM offload_destinations ORDER BY id",
    "SELECT id, name, status, card_status, attempt, committed_at FROM offloads",
)


def test_nothing_is_lost_on_the_way_there_and_back() -> None:
    old = "SELECT workflow_id, copy_job_id, planned_file_count, started_at FROM offloads"
    tries = "SELECT offload_id, offload_attempt, copy_job_id FROM offload_destinations ORDER BY id"
    before, moved = [_rows(query) for query in KEPT], [_rows(old), _rows(tries)]
    assert [len(rows) for rows in before] == [6, 3, 2, 1]
    command.upgrade(alembic_config(), AFTER)
    assert [_rows(query) for query in KEPT] == before
    command.downgrade(alembic_config(), BEFORE)
    assert [_rows(query) for query in KEPT] == before
    assert [_rows(old), _rows(tries)] == moved


def test_each_attempt_gets_its_copy_job() -> None:
    command.upgrade(alembic_config(), AFTER)
    jobs = _rows(
        "SELECT j.attempt, j.status, j.planned_file_count, j.copyd_job_id, c.key, j.verify_mode"
        " FROM copy_jobs j LEFT JOIN config c ON c.id = j.workflow_id ORDER BY j.attempt"
    )
    assert jobs[1] == (2, "failed", 2, "JOB-2", "card", "verified_with_source")
    assert [job[0] for job in jobs] == [1, 2]
    destinations = _rows(
        "SELECT j.attempt, d.copyd_job_id FROM offload_destinations d"
        " JOIN copy_jobs j ON j.id = d.copy_job_id ORDER BY d.id"
    )
    assert destinations == [(1, "JOB-1"), (2, "JOB-2")]
    issues = _rows(
        "SELECT i.message, j.attempt FROM issues i"
        " JOIN copy_jobs j ON j.id = i.copy_job_id ORDER BY i.id"
    )
    assert issues == [("try 1", 1), ("try 2", 2), ("b.mov", 2)]
    files = _rows(
        "SELECT f.card_relative_path, j.attempt FROM asset_files f LEFT JOIN copy_jobs j"
        " ON j.id = f.copy_job_id WHERE f.source_file_id IS NULL ORDER BY f.id"
    )
    assert files == [("a.mov", 2), ("b.mov", 2), ("c.txt", None), ("old.mov", 1)]


def test_a_card_being_offloaded_again_keeps_its_finished_attempt() -> None:
    kept = dict.fromkeys(("copyd_version", "started_at", "completed_at", "last_event_at"))
    kept |= {"attempt": 1, "status": "completed", "copy_job_id": "JOB-1", "workflow_id": None}
    kept |= {"planned_file_count": 1, "planned_bytes": 10}
    kept |= {"committed_at": "2026-12-01T10:00:00+00:00"}
    with get_engine().begin() as db:
        remember = text("UPDATE offloads SET previous_attempt = :kept, status = 'registering'")
        db.execute(remember.bindparams(kept=json.dumps(kept)))
        db.execute(text("UPDATE issues SET offload_destination_id = NULL WHERE id = 1"))
        db.execute(
            text(
                "UPDATE issues SET asset_file_id = (SELECT id FROM asset_files"
                " WHERE card_relative_path = 'old.mov') WHERE id = 1"
            )
        )
    command.upgrade(alembic_config(), "head")
    with transaction(write=False) as session:
        first, second = session.scalars(select(CopyJob).order_by(CopyJob.id))
        assert (first.status, first.copyd_job_id, first.planned_bytes) == ("completed", "JOB-1", 10)
        assert first.committed_at is not None
        assert second.status == "registering"
        assert session.get_one(Issue, 1).copy_job_id == first.id
