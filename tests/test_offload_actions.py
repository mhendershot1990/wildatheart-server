"""Retry, cancel, issue actions, the watchdog and event replay (dev-docs/03)."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from tests.conftest import login, make_user
from tests.copyd_sim import Copyd
from tests.offload_helpers import Setup, make_setup, register
from wah_server.db.engine import transaction
from wah_server.db.types import utcnow
from wah_server.models import Offload, OffloadIssue, Role, TransferEvent
from wah_server.services.watchdog import run_watchdog

H = dict[str, str]


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    return make_setup(client, admin_headers)


@pytest.fixture
def copyd(client: TestClient, setup: Setup) -> Copyd:
    return Copyd(client, setup, register(client, setup)["offload"])


def _issues(client: TestClient, headers: H, copyd: Copyd) -> list[dict]:
    url = f"/api/v1/issues?offload={copyd.offload['uuid']}&open=true"
    return client.get(url, headers=headers).json()["items"]


def _fail_shuttle(copyd: Copyd) -> None:
    copyd.accept_and_run()
    failed = copyd.destinations("completed", **{"Shuttle 1": "failed"})
    copyd.event("job.completed", state="failed", destinations=failed)
    copyd.upload_log(copyd.log_lines(failed_labels=("Shuttle 1",), state="failed"))


def test_b_retry_fixes_the_failed_destination(client: TestClient, copyd: Copyd) -> None:
    _fail_shuttle(copyd)
    url = f"/api/v1/offloads/{copyd.offload['uuid']}/retry"
    retried = client.post(url, json={}, headers=copyd.headers).json()
    assert retried["status"] == "queued"
    attempts = sorted((d["label"], d["attempt"]) for d in retried["destinations"])
    assert attempts == [("NAS", 1), ("Shuttle 1", 1), ("Shuttle 1", 2)]

    # wah-copyd's `retry` reruns the same job; only the shuttle copies happen again.
    copyd.offload = retried
    copyd.event("job.state", state="running")
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    copyd.upload_log(copyd.log_lines())
    assert copyd.state()["status"] == "completed"
    assert copyd.roll()["status"] == "secured"
    assert _issues(client, copyd.headers, copyd) == []
    with transaction(write=False) as db:
        retried_issue = db.scalars(select(OffloadIssue)).one()
    assert retried_issue.resolution is not None and retried_issue.resolution.value == "retried"


def test_helper_retry_that_beats_post_retry(client: TestClient, copyd: Copyd) -> None:
    """wah-copyd's `retry` finishes and its log lands before the launcher's POST /retry."""
    _fail_shuttle(copyd)
    assert copyd.state()["status"] == "failed"
    copyd.event("job.state", state="running")
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    results = copyd.upload_log(copyd.log_lines())
    assert "duplicate" not in results and results[-1] == "reconciled"
    assert copyd.state()["status"] == "completed"
    assert copyd.roll()["status"] == "secured"
    assert _issues(client, copyd.headers, copyd) == []
    late = client.post(
        f"/api/v1/offloads/{copyd.offload['uuid']}/retry", json={}, headers=copyd.headers
    )
    assert late.json()["error"]["code"] == "not_retryable", "nothing left to retry"


def test_resent_log_pages_are_duplicates(copyd: Copyd) -> None:
    copyd.accept_and_run()
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    lines = copyd.log_lines()
    first = copyd.upload_log(lines)
    assert first[-1] == "reconciled"
    assert set(copyd.upload_log(lines)) == {"duplicate"}, "a resumed upload starts at page 1"


def test_cancel_from_wah_copyd(client: TestClient, copyd: Copyd) -> None:
    copyd.accept_and_run()
    copyd.event("job.state", state="cancelled")
    assert copyd.state()["status"] == "canceled"
    issues = _issues(client, copyd.headers, copyd)
    assert [(i["kind"], i["severity"]) for i in issues] == [("transfer_canceled", "warning")]


def test_accepting_an_unfixable_file(client: TestClient, setup: Setup, copyd: Copyd) -> None:
    copyd.accept_and_run()
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    copyd.upload_log(copyd.log_lines(size_of={"DCIM/IMG_0001.JPG": 3}))
    assert copyd.roll()["status"] == "has_issues"
    issue = _issues(client, copyd.headers, copyd)[0]
    accept = f"/api/v1/issues/{issue['uuid']}/accept"
    assert client.post(accept, json={"note": "x"}, headers=copyd.headers).status_code == 403
    assert client.post(accept, json={}, headers=setup.producer).status_code == 422
    accepted = client.post(accept, json={"note": "Corrupt in camera"}, headers=setup.producer)
    assert accepted.json()["resolution"] == "accepted"
    assert copyd.state()["status"] == "completed"
    assert copyd.roll()["status"] == "secured", "secured with an accepted exception"


def test_acknowledge_and_ignore(client: TestClient, admin_headers: H, copyd: Copyd) -> None:
    copyd.accept_and_run()
    copyd.event("file.failed", path="SOUND/T001.WAV", error="glitch")
    issue = _issues(client, copyd.headers, copyd)[0]
    acked = client.post(f"/api/v1/issues/{issue['uuid']}/acknowledge", headers=copyd.headers)
    assert acked.json()["acknowledged_at"] is not None
    assert acked.json()["resolved_at"] is None
    make_user("prod", Role.PRODUCER)
    ignore = f"/api/v1/issues/{issue['uuid']}/ignore"
    assert client.post(ignore, json={"note": "n"}, headers=login(client, "prod")).status_code == 403
    ignored = client.post(ignore, json={"note": "False alarm"}, headers=admin_headers)
    assert ignored.json()["resolution"] == "ignored"
    again = client.post(ignore, json={"note": "again"}, headers=admin_headers)
    assert again.json()["error"]["code"] == "issue_resolved"


def test_cancel(client: TestClient, copyd: Copyd) -> None:
    copyd.accept_and_run()
    url = f"/api/v1/offloads/{copyd.offload['uuid']}/cancel"
    assert client.post(url, headers=copyd.headers).json()["status"] == "canceled"
    assert client.post(url, headers=copyd.headers).json()["status"] == "canceled"
    retry = client.post(
        f"/api/v1/offloads/{copyd.offload['uuid']}/retry", json={}, headers=copyd.headers
    )
    assert retry.json()["error"]["code"] == "not_retryable"


def _age(offload_uuid: str, **columns: object) -> None:
    with transaction(write=True) as db:
        db.execute(update(Offload).where(Offload.uuid == offload_uuid).values(**columns))


def _watchdog() -> dict[str, int]:
    with transaction(write=True) as db:
        return run_watchdog(db)


def test_watchdog_not_started_and_stalled(copyd: Copyd) -> None:
    _age(copyd.offload["uuid"], committed_at=utcnow() - timedelta(minutes=3))
    assert _watchdog()["not_started"] == 1
    assert copyd.state()["status"] == "not_started"
    copyd.accept_and_run()  # late accept clears not_started
    _age(copyd.offload["uuid"], last_event_at=utcnow() - timedelta(minutes=11))
    assert _watchdog()["stalled"] == 1
    assert copyd.state()["status"] == "stalled"
    _age(copyd.offload["uuid"], last_event_at=utcnow() - timedelta(minutes=25))
    _watchdog()
    with transaction(write=False) as db:
        open_issues = {
            i.kind.value: i.severity.value
            for i in db.scalars(select(OffloadIssue).where(OffloadIssue.resolved_at.is_(None)))
        }
    assert open_issues == {"stalled": "error"}, "escalated after twice the limit"
    copyd.event("job.state", state="running")
    assert copyd.state()["status"] == "copying"
    with transaction(write=False) as db:
        assert (
            db.scalars(select(OffloadIssue).where(OffloadIssue.resolved_at.is_(None))).all() == []
        )


def test_watchdog_flags_missing_metadata_once(copyd: Copyd) -> None:
    copyd.accept_and_run()
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    copyd.upload_log(copyd.log_lines())
    _age(copyd.offload["uuid"], last_event_at=utcnow() - timedelta(minutes=31))
    assert _watchdog()["metadata_failed"] == 1
    assert _watchdog()["metadata_failed"] == 0


def test_unmatched_event_can_be_replayed(
    client: TestClient, admin_headers: H, copyd: Copyd
) -> None:
    real = copyd.offload["uuid"]
    copyd.offload = {**copyd.offload, "uuid": "not-yet"}
    copyd.event("job.accepted", spool_id="early", mode="offload", destinations=copyd.destinations())
    copyd.offload = {**copyd.offload, "uuid": real}
    unprocessed = client.get(
        "/api/v1/admin/transfer-events?unprocessed=true", headers=admin_headers
    )
    assert [e["spool_id"] for e in unprocessed.json()] == ["early"]
    # The admin fixes the payload's reference (as a support step would), then replays.
    with transaction(write=True) as db:
        row = db.scalars(select(TransferEvent)).one()
        row.payload_json = {**row.payload_json, "externalRef": real}
    replayed = client.post("/api/v1/admin/transfer-events/early/replay", headers=admin_headers)
    assert replayed.json() == {"result": "processed"}
    assert copyd.state()["status"] == "queued"
