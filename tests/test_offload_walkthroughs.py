"""dev-docs/03 Walkthroughs A-E, end to end: register, wah-copyd events, transfer log."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.copyd_sim import Copyd
from tests.offload_helpers import RED_CARD, Setup, make_setup, register, set_steps
from wah_server.db.engine import transaction
from wah_server.models import Asset, AssetFile, InboxItem, InboxKind, Issue

H = dict[str, str]


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    return make_setup(client, admin_headers)


@pytest.fixture
def copyd(client: TestClient, setup: Setup) -> Copyd:
    return Copyd(client, setup, register(client, setup)["offload"])


def _issues() -> dict[str, str]:
    with transaction(write=False) as db:
        rows = db.scalars(select(Issue).where(Issue.resolved_at.is_(None)))
        return {row.kind.value: row.severity.value for row in rows}


def _statuses(model: type) -> dict[str, str]:
    """Without .DS_Store and the asset holding it: clutter is never copied."""
    with transaction(write=False) as db:
        if model is AssetFile:
            on_card = AssetFile.source_file_id.is_(None) & (AssetFile.filename != ".DS_Store")
            files = db.scalars(select(AssetFile).where(on_card))
            return {str(f.card_relative_path): str(f.copy_status) for f in files}
        return {
            a.name: a.status.value for a in db.scalars(select(Asset)) if a.name != "Loose files"
        }


def test_a_clean_offload_secures_the_roll(copyd: Copyd) -> None:
    copyd.accept_and_run()
    assert copyd.state()["status"] == "copying"
    assert copyd.roll()["status"] == "offloading"
    assert (
        copyd.event(
            "job.completed", state="completed", destinations=copyd.destinations("completed")
        )
        == "processed"
    )
    assert copyd.upload_log(copyd.log_lines()) == ["stored", "stored", "reconciled"]

    assert copyd.state()["status"] == "completed"
    roll = copyd.roll()
    assert roll["status"] == "secured"
    assert roll["secured_at"] is not None
    assert set(_statuses(AssetFile).values()) == {"secured"}
    assert set(_statuses(Asset).values()) == {"secured"}
    assert _issues() == {}


def test_b_a_failed_destination_leaves_files_copied_once(copyd: Copyd) -> None:
    copyd.accept_and_run()
    copyd.event(
        "job.completed",
        state="failed",
        destinations=copyd.destinations("completed", **{"Shuttle 1": "failed"}),
    )
    copyd.upload_log(copyd.log_lines(failed_labels=("Shuttle 1",), state="failed"))
    assert copyd.state()["status"] == "failed"
    assert copyd.roll()["status"] == "has_issues"
    assert set(_statuses(AssetFile).values()) == {"copied"}  # 1 of 2 copies
    assert _issues() == {"transfer_failed": "error"}


def test_c_pulled_card_suspends_then_resumes(copyd: Copyd) -> None:
    copyd.accept_and_run()
    copyd.event("volume.removed", volumePath="/Volumes/A001", role="source")
    assert copyd.state()["status"] == "suspended"
    assert _issues() == {"volume_removed": "error"}
    copyd.event("job.state", state="running")  # wah-copyd auto-resumed on remount
    assert copyd.state()["status"] == "copying"
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    copyd.upload_log(copyd.log_lines())
    assert copyd.state()["status"] == "completed"
    assert _issues() == {}, "volume_removed is auto-cleared by a clean finish"


def test_d_duplicate_and_late_events(copyd: Copyd) -> None:
    payload = {"mode": "offload", "destinations": copyd.destinations()}
    assert copyd.event("job.accepted", spool_id="spool-1", **payload) == "processed"
    assert copyd.event("job.accepted", spool_id="spool-1", **payload) == "duplicate"
    copyd.event("job.state", state="running")
    copyd.event(
        "job.completed",
        minutes_ago=25,
        state="completed",
        destinations=copyd.destinations("completed"),
    )
    log = copyd.log_lines()
    assert copyd.upload_log(log, per_page=100) == ["reconciled"]
    assert copyd.upload_log(log, per_page=100) == ["duplicate"]
    assert copyd.state()["status"] == "completed_with_warnings"
    assert _issues() == {"event_spooled_late": "warning"}
    assert copyd.roll()["status"] == "secured", "warnings don't block secured"


def test_missing_unexpected_and_mismatched_files(copyd: Copyd) -> None:
    copyd.accept_and_run()
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    wav, jpg = "SOUND/T001.WAV", "DCIM/IMG_0001.JPG"
    lines = copyd.log_lines(skip=(wav,), extra=("STRAY.MOV",), size_of={jpg: 999})
    copyd.upload_log(lines)
    statuses = _statuses(AssetFile)
    assert statuses[wav] == "missing"
    assert statuses[jpg] == "failed"
    assert statuses["STRAY.MOV"] == "unexpected"
    assert _issues() == {
        "missing_file": "error",
        "size_mismatch": "error",
        "unexpected_file": "warning",
    }
    assert copyd.state()["status"] == "failed"
    assert _statuses(Asset)["T001"] == "missing"


def test_file_failed_events_raise_issues_live(copyd: Copyd) -> None:
    copyd.accept_and_run()
    copyd.event("file.failed", path=RED_CARD[0][0], error="changed", failureKind="source_changed")
    assert _issues() == {"source_changed": "error"}


def test_unmatched_events_are_stored_for_replay(copyd: Copyd) -> None:
    assert (
        copyd.event("job.state", externalRef="not-an-offload", state="running")
        == "stored_unmatched"
    )
    with transaction(write=False) as db:
        row = db.scalars(select(InboxItem).where(InboxItem.kind == InboxKind.EVENT)).one()
    assert row.process_error == "no_matching_offload"
    assert row.processed_at is None


def test_copy_agent_key_can_report(client: TestClient, admin_headers: H, setup: Setup) -> None:
    station = client.get("/api/v1/admin/workstations", headers=admin_headers).json()[0]
    body = {
        "name": "dit agent",
        "kind": "copy_agent",
        "scopes": ["hooks:transfer"],
        "workstation_uuid": station["uuid"],
    }
    key = client.post("/api/v1/admin/api-keys", json=body, headers=admin_headers).json()["key"]
    headers = {"Authorization": f"Bearer {key}", "X-WAH-Workstation": station["uuid"]}
    copyd = Copyd(client, setup, register(client, setup)["offload"], headers=headers)
    assert (
        copyd.event("job.accepted", mode="offload", destinations=copyd.destinations())
        == "processed"
    )
    assert client.get("/api/v1/projects", headers=headers).status_code == 403, "nothing else"


def test_e_a_workflow_secures_without_skipped_files(client: TestClient, setup: Setup) -> None:
    skip_stills = {"match": {"role": "still"}, "skip": True}
    tags, copies = (step["rows"] for step in setup.workflow["steps"])
    set_steps(client, setup, [skip_stills, *tags], copies)
    copyd = Copyd(client, setup, register(client, setup)["offload"])
    copyd.accept_and_run()
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    copyd.upload_log(copyd.log_lines())
    assert _statuses(AssetFile)["DCIM/IMG_0001.JPG"] == "not_planned"
    assert copyd.state()["status"] == "completed"
    assert copyd.roll()["status"] == "secured"
