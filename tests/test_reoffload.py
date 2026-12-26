"""Offloading a card again: same offload, next attempt, and nothing verified is ever lost."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from tests.copyd_sim import Copyd
from tests.offload_helpers import (
    RED_CARD,
    Setup,
    add_workflow,
    commit,
    copy_row,
    job_body,
    make_setup,
    plan_lines,
    register,
    start_and_upload,
    start_body,
)
from wah_server.db.engine import transaction
from wah_server.db.types import utcnow
from wah_server.models import Asset, AssetFile, Offload

H = dict[str, str]
NAS = [{"label": "NAS", "kind": "nas"}]
NEW_CLIP = ("SOUND/T002.WAV", 700)


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    return make_setup(client, admin_headers)


@pytest.fixture
def first(client: TestClient, setup: Setup) -> Copyd:
    """A card that was offloaded and secured once."""
    copyd = Copyd(client, setup, register(client, setup)["offload"])
    finish(copyd)
    assert (copyd.state()["status"], copyd.roll()["status"]) == ("completed", "secured")
    return copyd


def finish(copyd: Copyd) -> None:
    copyd.accept_and_run()
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    assert copyd.upload_log(copyd.log_lines())[-1] == "reconciled"


def again(client: TestClient, setup: Setup, **extra: object) -> Copyd:
    offload = register(client, setup, RED_CARD, reoffload=True, **extra)["offload"]
    return Copyd(client, setup, offload, job="JOB-2")


def cancel(copyd: Copyd) -> dict:
    url = f"/api/v1/offloads/{copyd.offload['uuid']}/cancel"
    response = copyd.client.post(url, headers=copyd.headers)
    assert response.status_code == 200, response.text
    return response.json()


def file_statuses() -> dict[str, str]:
    """Without .DS_Store, which is never copied."""
    with transaction(write=False) as db:
        files = db.scalars(select(AssetFile).where(AssetFile.source_file_id.is_(None)))
        return {
            str(f.card_relative_path): str(f.copy_status)
            for f in files
            if f.filename != ".DS_Store"
        }


def test_a_second_offload_is_the_same_one_at_its_next_attempt(
    client: TestClient, setup: Setup, first: Copyd
) -> None:
    refused = client.post(
        "/api/v1/offloads", json=start_body(setup, RED_CARD), headers=setup.assistant
    )
    assert refused.json()["error"]["code"] == "roll_already_offloaded"
    second = again(client, setup)
    assert second.offload["uuid"] == first.offload["uuid"] == second.offload["roll_uuid"]
    assert second.offload["is_reoffload"] is True
    with transaction(write=False) as db:
        attempts = set(db.scalars(select(AssetFile.attempt).where(AssetFile.attempt.is_not(None))))
        assert attempts == {2}
        assert len(db.scalars(select(Asset)).all()) == 4, "3 clips and the loose files"
    finish(second)
    assert second.roll()["status"] == "secured"
    assert set(file_statuses().values()) == {"secured"}


def test_a_card_being_copied_cannot_be_offloaded_again(client: TestClient, setup: Setup) -> None:
    Copyd(client, setup, register(client, setup)["offload"]).accept_and_run()
    body = start_body(setup, RED_CARD, reoffload=True)
    busy = client.post("/api/v1/offloads", json=body, headers=setup.assistant)
    assert (busy.status_code, busy.json()["error"]["code"]) == (409, "offload_in_progress")


@pytest.mark.parametrize("committed", [False, True])
def test_withdrawing_before_the_copy_brings_the_old_result_back(
    client: TestClient, setup: Setup, first: Copyd, *, committed: bool
) -> None:
    before = first.state()
    offload = start_and_upload(client, setup, RED_CARD, reoffload=True, exclude=["SOUND"])
    if committed:
        assert commit(client, setup, offload["uuid"], RED_CARD).status_code == 200
    second = Copyd(client, setup, offload, job="JOB-2")
    assert cancel(second)["status"] == "completed"
    assert second.state() == before
    assert second.roll()["status"] == "secured"
    assert set(file_statuses().values()) == {"secured"}
    target = plan_lines(client, setup, offload["uuid"])["SOUND/T001.WAV"]["target"]
    assert target == "Footage/D03/A/A001/SOUND/T001.WAV"
    # The withdrawn job may still have been accepted by wah-copyd: it no longer counts.
    second.event("job.accepted", mode="offload", destinations=second.destinations())
    second.event("job.state", state="running")
    assert second.state() == before


def test_withdrawing_brings_the_old_workflow_back(
    client: TestClient, setup: Setup, first: Copyd
) -> None:
    tags, copies = (step["rows"] for step in setup.workflow["steps"])
    other = add_workflow(client, setup.producer, "other", tags, copies)
    second = again(client, setup, jobs=[job_body(other)], copy_rows=[copy_row("ocf", "ocf")])
    assert second.copy_job["workflow"] == other["uuid"]
    withdrawn = cancel(second)
    assert [job["workflow"] for job in withdrawn["jobs"]] == [setup.workflow["uuid"]]
    assert withdrawn["copy_rows"] == []


def test_starting_over_twice_still_leads_back(
    client: TestClient, setup: Setup, first: Copyd
) -> None:
    before = first.state()
    again(client, setup)
    third = again(client, setup, jobs=[job_body(setup.workflow, destinations=NAS)])
    assert [d["label"] for d in third.copy_job["destinations"]] == ["NAS"]
    assert cancel(third)["status"] == "completed"
    assert third.state() == before
    fourth = again(client, setup)
    assert len(fourth.copy_job["destinations"]) == 2
    finish(fourth)
    assert fourth.roll()["status"] == "secured"


def test_cancelling_mid_copy_keeps_verified_copies_but_not_a_new_file(
    client: TestClient, setup: Setup, first: Copyd
) -> None:
    second = again(client, setup)
    second.accept_and_run()
    assert cancel(second)["status"] == "canceled"
    assert set(file_statuses().values()) == {"secured"}
    assert second.roll()["status"] == "secured"

    card = [*RED_CARD, NEW_CLIP]
    offload = register(client, setup, card)["offload"]
    third = Copyd(client, setup, offload, job="JOB-3")
    third.accept_and_run()
    cancel(third)
    assert third.roll()["status"] == "registered", "the new clip is only on the card"
    assert file_statuses()[NEW_CLIP[0]] == "waiting"


def test_a_failed_attempt_keeps_earlier_copies(
    client: TestClient, setup: Setup, first: Copyd
) -> None:
    second = again(client, setup)
    second.accept_and_run()
    failed = {"NAS": "failed", "Shuttle 1": "failed"}
    second.event("job.completed", state="failed", destinations=second.destinations(**failed))
    header = {**second.log_lines()[0], "destinations": second.destinations(**failed)}
    second.upload_log([header, {"summary": {"files": 0}}])
    assert second.state()["status"] == "failed"
    assert set(file_statuses().values()) == {"secured"}


def test_a_file_that_changed_on_the_card_loses_its_old_copies(
    client: TestClient, setup: Setup, first: Copyd
) -> None:
    card = [(p, 501 if p == "SOUND/T001.WAV" else size) for p, size in RED_CARD]
    offload = start_and_upload(client, setup, card, reoffload=True)
    assert commit(client, setup, offload["uuid"], card).status_code == 200
    second = Copyd(client, setup, offload, job="JOB-2")
    cancel(second)
    assert file_statuses()["SOUND/T001.WAV"] == "waiting"
    assert second.roll()["status"] == "registered"


def test_late_news_from_the_old_job_is_ignored(
    client: TestClient, setup: Setup, first: Copyd
) -> None:
    late_log = first.log_lines()
    second = again(client, setup)
    first.event("job.state", state="cancelled")
    first.event("volume.removed", volumePath="/Volumes/A001", role="source")
    assert set(first.upload_log(late_log)) == {"duplicate"}
    assert second.state()["status"] == "pending"
    issues = client.get(f"/api/v1/issues?offload={second.offload['uuid']}", headers=setup.producer)
    assert issues.json()["items"] == []


def test_only_this_attempts_destinations_are_listed(
    client: TestClient, setup: Setup, first: Copyd
) -> None:
    second = again(client, setup, jobs=[job_body(setup.workflow, destinations=NAS)])
    [nas] = second.copy_job["destinations"]
    assert (nas["label"], nas["attempt"], nas["state"]) == ("NAS", 1, None)
    finish(second)
    assert second.roll()["status"] == "secured", "the shuttle copy of attempt 1 still counts"


def test_disagreeing_with_an_earlier_copy_is_never_quietly_resolved(
    client: TestClient, setup: Setup, first: Copyd
) -> None:
    second = again(client, setup)
    second.accept_and_run()
    lines = second.log_lines()
    wav = next(line for line in lines if line.get("path") == "SOUND/T001.WAV")
    wav["source"] = {"xxh64": "different"}
    second.upload_log(lines)
    assert second.state()["status"] == "failed"
    assert file_statuses()["SOUND/T001.WAV"] == "failed"
    assert second.roll()["status"] == "has_issues"


def test_another_workstation_cannot_take_a_card_being_registered(
    client: TestClient, setup: Setup, admin_headers: H
) -> None:
    station = {
        "hostname": "cart2",
        "display_name": "Cart 2",
        "os": "macos",
        "mounts": {"primary": "/Volumes/WAH-RAID"},
    }
    other = client.post("/api/v1/admin/workstations", json=station, headers=admin_headers).json()
    elsewhere = {**setup.assistant, "X-WAH-Workstation": other["uuid"]}
    body = start_body(setup, RED_CARD)
    held = start_and_upload(client, setup, RED_CARD)

    refused = client.post("/api/v1/offloads", json=body, headers=elsewhere)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "offload_in_progress")
    assert "already being registered on DIT" in refused.json()["error"]["message"]
    assert commit(client, setup, held["uuid"], RED_CARD).status_code == 200, "its list is intact"
    assert client.post("/api/v1/offloads", json=body, headers=elsewhere).status_code == 409

    with transaction(write=True) as db:  # its launcher went away
        db.execute(update(Offload).values(updated_at=utcnow() - timedelta(minutes=31)))
    assert client.post("/api/v1/offloads", json=body, headers=elsewhere).status_code == 201
