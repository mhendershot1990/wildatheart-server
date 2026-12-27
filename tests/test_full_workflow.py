"""One workflow from card to proxies: its Resolve part waits for its own verified copy."""

import pytest
from fastapi.testclient import TestClient

from tests.copyd_sim import Copyd
from tests.offload_helpers import (
    H,
    Setup,
    copy_row,
    job_body,
    make_setup,
    register,
    start_body,
    steps,
    tag_row,
)
from tests.resolve_helpers import IMPORT, OPEN, PRESET, RENDER
from wah_server.db.engine import transaction
from wah_server.services.watchdog import run_watchdog

ANY_NODE = {"target": {"kind": "any_render_node"}}


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    """The setup's workflow goes on to import and render proxies."""
    setup = make_setup(client, admin_headers)
    base = f"/api/v1/projects/{setup.project['uuid']}"
    local = {"key": "edit", "label": "Edit", "kind": "local", "db_type": "disk", "db_name": "WAH"}
    client.post(f"{base}/resolve-projects", json=local, headers=setup.producer)
    client.post("/api/v1/render-presets", json=PRESET, headers=setup.producer)
    copying = steps([tag_row("**/*.wav", "ocf"), tag_row("**/*.jpg", "ocf")], [_ocf()])
    url = f"/api/v1/workflows/{setup.workflow['uuid']}"
    body = {"steps": [*copying, OPEN, IMPORT, RENDER]}
    changed = client.patch(url, json=body, headers=setup.producer)
    assert changed.json()["kind"] == "full", changed.text
    return setup


def _ocf() -> dict:
    return copy_row("ocf", "ocf")


def _start(client: TestClient, setup: Setup) -> Copyd:
    jobs = [job_body(setup.workflow, resolve=ANY_NODE)]
    return Copyd(client, setup, register(client, setup, jobs=jobs)["offload"])


def _copy(copyd: Copyd, failed: tuple[str, ...] = ()) -> None:
    copyd.accept_and_run()
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    assert copyd.upload_log(copyd.log_lines(failed_labels=failed))[-1] == "reconciled"


def _clip_details(copyd: Copyd) -> None:
    header = {"schema": "wah-metadata/1", "jobId": copyd.job, "probedAt": "2026-12-10T10:00:00Z"}
    body = {"page": 1, "lines": [header, {"summary": {"extracted": 0}}]}
    url = f"/api/v1/copy-jobs/{copyd.copy_job['uuid']}/clip-metadata"
    assert copyd.client.post(url, json=body, headers=copyd.headers).status_code == 200


def _watchdog() -> None:
    with transaction(write=True) as db:
        run_watchdog(db)


def _get(copyd: Copyd, path: str) -> list[dict]:
    return copyd.client.get(f"/api/v1/resolve-jobs/{path}", headers=copyd.headers).json()


def test_resolve_waits_for_the_copy_then_joins_its_queue(client: TestClient, setup: Setup) -> None:
    copyd = _start(client, setup)
    _watchdog()
    [waiting] = _get(copyd, "waiting")
    assert (waiting["roll"], waiting["copy_job_uuid"]) == ("A001", copyd.copy_job["uuid"])
    _copy(copyd)
    _watchdog()
    assert _get(copyd, "queue") == [], "the clips' timecode isn't in yet"
    _clip_details(copyd)
    _watchdog()
    _watchdog()
    [job] = _get(copyd, "queue")
    assert job["workflow_uuid"] == setup.workflow["uuid"]
    assert job["item_counts"]["queued"] > 0
    assert _get(copyd, "waiting") == []
    assert copyd.state()["jobs"][0]["resolve_part"] == "sent"


def test_a_failed_copy_sends_nothing(client: TestClient, setup: Setup) -> None:
    copyd = _start(client, setup)
    _copy(copyd, failed=("NAS",))
    _clip_details(copyd)
    _watchdog()
    assert _get(copyd, "queue") == []
    assert len(_get(copyd, "waiting")) == 1, "a retry can still finish the copy"


def test_a_refused_send_leaves_the_copy_good(client: TestClient, setup: Setup) -> None:
    copyd = _start(client, setup)
    url = f"/api/v1/workflows/{setup.workflow['uuid']}/archive"
    assert client.post(url, headers=setup.producer).status_code == 200
    _copy(copyd)
    _clip_details(copyd)
    _watchdog()
    [job] = copyd.state()["jobs"]
    assert (job["status"], job["resolve_part"]) == ("completed", "not_sent")
    assert "archived" in job["resolve_error"]
    part = f"/api/v1/copy-jobs/{job['uuid']}/resolve"
    again = client.post(part, json={"send": True}, headers=setup.assistant).json()
    assert (again["resolve_part"], again["resolve_error"]) == ("waiting", None)
    dropped = client.post(part, json={"send": False}, headers=setup.assistant).json()
    assert dropped["resolve_part"] is None
    assert client.post(part, json={"send": True}, headers=setup.assistant).status_code == 409


def test_canceling_the_copy_drops_the_resolve_part(client: TestClient, setup: Setup) -> None:
    copyd = _start(client, setup)
    url = f"/api/v1/copy-jobs/{copyd.copy_job['uuid']}/cancel"
    canceled = client.post(url, headers=setup.assistant).json()
    assert canceled["resolve_part"] is None
    assert _get(copyd, "waiting") == []


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"verify_mode": "none"}, "verified_copy_needed"),
        ({"workflow": None}, "wrong_workflow_kind"),
        ({"resolve": {"resolve_project": "nope"}}, "no_resolve_project"),
        ({"resolve": {"target": {"kind": "workstation"}}}, "not_a_render_node"),
    ],
)
def test_what_cannot_work_is_refused_before_copying(
    client: TestClient, setup: Setup, change: dict, code: str
) -> None:
    job = {**job_body(setup.workflow, resolve=ANY_NODE), **change}
    body = start_body(setup, [], jobs=[job])
    refused = client.post("/api/v1/offloads", json=body, headers=setup.assistant)
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, code)
