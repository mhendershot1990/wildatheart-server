"""The Resolve worker protocol: claiming, leases, reports, outputs and cloud first loads."""

import threading
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.resolve_helpers import ClipSpec, Studio, add_clip, add_roll, make_studio
from wah_server.auth.principal import Actor, Principal
from wah_server.db.engine import transaction
from wah_server.db.types import utcnow
from wah_server.models import AccessToken, ResolveJob, TokenKind, WorkerKind
from wah_server.schemas.resolve_worker import ClaimRequest
from wah_server.services.resolve_claim import claim_next
from wah_server.services.watchdog import run_watchdog

H = dict[str, str]
URL = "/api/v1/resolve-jobs"
HEADLESS = {"worker_kind": "headless", "resolve_version": "20.2", "cloud_ready": False}


@pytest.fixture
def studio(client: TestClient, admin_headers: H) -> Studio:
    made = make_studio(client, admin_headers)
    add_roll(made, "A001", 1, "A")
    add_roll(made, "SND01", 1, "SND")
    add_clip(ClipSpec("SND01", "T001", "audio_original"))
    return made


def worker_key(client: TestClient, admin_headers: H, station: dict) -> H:
    body = {
        "name": "dit worker",
        "kind": "resolve_worker",
        "scopes": ["resolve:work", "projects:read"],
    }
    body["workstation_uuid"] = station["uuid"]
    created = client.post("/api/v1/admin/api-keys", json=body, headers=admin_headers).json()
    return {"Authorization": f"Bearer {created['key']}", "X-WAH-Workstation": station["uuid"]}


@pytest.fixture
def worker(client: TestClient, admin_headers: H, studio: Studio) -> H:
    return worker_key(client, admin_headers, studio.station)


def _send(studio: Studio, clip: str | None = None, **body: Any) -> dict:
    clip = clip or add_clip(ClipSpec("A001", "A001C001"))
    sent = studio.send(clips=[clip], **body)
    assert sent["status"] == 201, sent
    return sent["jobs"][0]


def _claim(client: TestClient, headers: H, **body: object):
    return client.post(f"{URL}/claim", json={**HEADLESS, **body}, headers=headers)


def test_claim_race_gives_the_job_to_one_worker(studio: Studio, worker: H) -> None:
    job = _send(studio, target={"kind": "any_render_node"})
    with transaction(write=False) as db:
        key = db.scalars(select(AccessToken).where(AccessToken.kind != TokenKind.SESSION)).one()
        principal = Principal(
            Actor("key:dit", api_key_id=key.id, workstation_id=key.workstation_id)
        )
    request = ClaimRequest.model_validate(HEADLESS)
    results: list[str | None] = []
    start = threading.Barrier(2)

    def run() -> None:
        start.wait()
        with transaction(write=True) as db:
            claimed = claim_next(db, principal, request).job
            results.append(claimed.uuid if claimed else None)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results, key=str) == sorted([job["uuid"], None], key=str)
    assert _claim(studio.client, worker).status_code == 204


def test_headless_and_headed_claim_rules(studio: Studio, worker: H, client: TestClient) -> None:
    for_station = _send(studio)
    for_eve = _send(studio, add_clip(ClipSpec("A001", "A001C002")), target={"kind": "session"})
    headed = {"worker_kind": "headed", "resolve_version": "20.2"}
    pat = {**studio.producer, "X-WAH-Workstation": studio.station["uuid"]}
    assert _claim(client, pat, **headed).status_code == 204, "not pat's session job"
    eve = _claim(client, studio.editor, **headed)
    assert eve.status_code == 200 and eve.json()["uuid"] == for_eve["uuid"]
    assert eve.json()["worker_kind"] == "headed"
    claimed = _claim(client, worker)
    assert claimed.json()["uuid"] == for_station["uuid"]
    detail = claimed.json()
    assert detail["status"] == "claimed" and detail["attempts"] == 1
    assert detail["project_folder"] == "/Volumes/WAH/Projects/CAP-1"
    assert detail["resolve_project"]["db_type"] == "disk"
    assert _claim(client, worker).status_code == 204
    headed_by_key = _claim(client, worker, **headed)
    assert headed_by_key.status_code == 403, "a headed worker is a signed-in user"


def _cloud_project(studio: Studio) -> None:
    url = f"/api/v1/projects/{studio.project['uuid']}/resolve-projects"
    cloud = {"key": "cloud", "label": "Cloud", "kind": "cloud", "cloud_media_template": "ocf"}
    response = studio.client.post(url, json=cloud, headers=studio.producer)
    assert response.status_code == 201, response.text


def test_only_cloud_ready_workers_claim_cloud_jobs(studio: Studio, worker: H) -> None:
    _cloud_project(studio)
    job = _send(studio, resolve_project="cloud")
    assert _claim(studio.client, worker).status_code == 204
    claimed = _claim(studio.client, worker, cloud_ready=True)
    assert claimed.json()["uuid"] == job["uuid"]
    cloud = claimed.json()["resolve_project"]
    assert cloud["kind"] == "cloud" and cloud["cloud_sync_mode"] == "none"
    assert cloud["cloud_media_path"] == "/Volumes/WAH/Projects/CAP-1/Footage"
    assert cloud["cloud_first_load_media_path"] is None


def _sweep(minutes: int) -> dict[str, int]:
    with transaction(write=True) as db:
        return run_watchdog(db, utcnow() + timedelta(minutes=minutes))


def test_lease_expiry_requeues_then_fails(studio: Studio, worker: H) -> None:
    job = _send(studio)
    for attempt in (1, 2, 3):
        claimed = _claim(studio.client, worker).json()
        assert claimed["attempts"] == attempt
        url = f"{URL}/{job['uuid']}"
        studio.client.post(f"{url}/steps/0", json={"status": "completed"}, headers=worker)
        assert _sweep(1)["resolve_leases_expired"] == 0, "the lease is still good"
        assert _sweep(10)["resolve_leases_expired"] == 1
        after = studio.client.get(url, headers=studio.producer).json()
        if attempt < 3:
            assert after["status"] == "queued"
            assert {s["status"] for s in after["steps"]} == {"pending"}
            assert after["claimed_by_workstation_uuid"] is None
    assert after["status"] == "failed"
    assert after["error"] == "lease expired after 3 attempts"
    assert after["item_counts"] == {"failed": 2}


def _versioned_dailies(client: TestClient, studio: Studio) -> None:
    """A preset naming its files `{clip}_v{version:03}`, and a recipe rendering it."""
    path_template = {
        "key": "dailies",
        "label": "Dailies",
        "type": "render",
        "asset_type": "proxy",
        "folder": "{project_path}/DAILIES/{session}",
        "file_name": "{clip}_v{version:03}.{ext}",
    }
    preset = {"key": "dailies", "label": "D", "resolve_preset_name": "H264", "asset_type": "proxy"}
    steps = [{"type": "open_project"}, {"type": "import"}, {"type": "render", "preset": "dailies"}]
    for url, body in [
        ("/api/v1/path-templates", path_template),
        ("/api/v1/render-presets", {**preset, "path_template": "dailies"}),
        ("/api/v1/job-recipes", {"key": "dailies", "label": "Dailies", "steps": steps}),
    ]:
        assert client.post(url, json=body, headers=studio.producer).status_code == 201


def test_reports_outputs_and_completion(studio: Studio, worker: H, client: TestClient) -> None:
    _versioned_dailies(client, studio)
    job = _send(studio, recipe="dailies")
    claimed = _claim(client, worker).json()
    item = claimed["items"][0]
    url = f"{URL}/{job['uuid']}"
    assert client.post(f"{url}/heartbeat", headers=worker).json()["status"] == "running"
    out = {"step": 2, "item": item["uuid"], "ext": "mov"}
    first = client.post(f"{url}/outputs", json=out, headers=worker).json()
    second = client.post(f"{url}/outputs", json=out, headers=worker).json()
    assert first["relative_path"] == "DAILIES/01/A001C001_v001.mov"
    assert second["version_number"] == 2
    assert first["absolute_path"] == "/Volumes/WAH/Projects/CAP-1/DAILIES/01/A001C001_v001.mov"
    done = {"asset": second["asset_uuid"], "step": 2, "size_bytes": 42}
    report = {"status": "completed", "flags": ["no_audio_match"], "outputs": [done]}
    patched = client.patch(f"{url}/items/{item['uuid']}", json=report, headers=worker)
    assert patched.json()["status"] == "completed" and patched.json()["flags"] == ["no_audio_match"]
    asset = client.get(f"/api/v1/assets/{second['asset_uuid']}", headers=studio.producer).json()
    assert [asset["status"], asset["size_bytes"]] == ["written", 42]
    finished = client.post(f"{url}/complete", json={}, headers=worker).json()
    assert finished["status"] == "completed"
    assert (
        client.post(f"{url}/heartbeat", headers=worker).json()["error"]["code"] == "job_not_active"
    )
    renders = client.get(
        f"/api/v1/assets?source={item['clip_uuid']}", headers=studio.producer
    ).json()["items"]
    assert [(a["version_number"], a["project_day"]) for a in renders] == [(2, 1), (1, 1)]


def test_proxy_outputs_are_linked(studio: Studio, worker: H, client: TestClient) -> None:
    job = _send(studio, recipe="proxies")
    item = _claim(client, worker).json()["items"][0]
    url = f"{URL}/{job['uuid']}"
    out = client.post(
        f"{url}/outputs", json={"step": 2, "item": item["uuid"], "ext": "mov"}, headers=worker
    ).json()
    assert out["relative_path"] == "Proxies/proxy_nas/D01/A001/A001C001.mov"
    again = client.post(
        f"{url}/outputs", json={"step": 2, "item": item["uuid"], "ext": "mov"}, headers=worker
    ).json()
    assert again["asset_uuid"] == out["asset_uuid"], "re-rendering reuses the unversioned asset"
    done = {"asset": out["asset_uuid"], "step": 2, "size_bytes": 7, "linked_in_resolve": True}
    client.patch(
        f"{url}/items/{item['uuid']}",
        json={"status": "completed", "outputs": [done]},
        headers=worker,
    )
    clip = client.get(f"/api/v1/clips/{item['clip_uuid']}", headers=worker).json()
    [proxy] = clip["proxies"]
    assert proxy["asset_uuid"] == out["asset_uuid"] and proxy["linked_in_resolve_at"]
    other = client.post(
        f"/api/v1/projects/{studio.project['uuid']}/assets",
        json={"asset_type": "proxy", "relative_path": "Elsewhere/x.mov"},
        headers=studio.producer,
    ).json()
    stray = {"status": "completed", "outputs": [{"asset": other["uuid"], "step": 2}]}
    refused = client.patch(f"{url}/items/{item['uuid']}", json=stray, headers=worker)
    assert refused.json()["error"]["code"] == "not_a_job_output"
    wrong = client.post(f"{url}/outputs", json={"step": 1, "ext": "mov"}, headers=worker)
    assert wrong.json()["error"]["code"] == "not_a_render_step"


def test_cloud_first_load_mismatch(
    studio: Studio, worker: H, client: TestClient, admin_headers: H
) -> None:
    _cloud_project(studio)
    first = _send(studio, resolve_project="cloud")
    _claim(client, worker, cloud_ready=True)
    url = f"{URL}/{first['uuid']}"
    client.post(f"{url}/steps/0", json={"status": "completed"}, headers=worker)
    client.post(f"{url}/complete", json={}, headers=worker)
    station = studio.station["uuid"]
    mount = f"/api/v1/admin/workstations/{station}/mounts/primary"
    client.put(mount, json={"mount_path": "/Volumes/MOVED"}, headers=admin_headers)
    second = _send(studio, add_clip(ClipSpec("A001", "A001C002")), resolve_project="cloud")
    refused = _claim(client, worker, cloud_ready=True)
    assert refused.status_code == 409
    error = refused.json()["error"]
    assert error["code"] == "cloud_media_path_mismatch"
    assert error["details"]["first_load"] == "/Volumes/WAH/Projects/CAP-1/Footage"
    assert error["details"]["needed"] == "/Volumes/MOVED/Projects/CAP-1/Footage"
    failed = client.get(f"{URL}/{second['uuid']}", headers=studio.producer).json()
    assert failed["status"] == "failed" and "first loaded" in failed["error"]
    reference = client.get(
        f"/api/v1/projects/{studio.project['uuid']}/resolve-projects", headers=studio.producer
    ).json()
    cloud_uuid = next(r["uuid"] for r in reference if r["key"] == "cloud")
    forget = client.delete(
        f"/api/v1/admin/workstations/{station}/cloud-loads/{cloud_uuid}", headers=admin_headers
    )
    assert forget.status_code == 204
    third = _send(studio, add_clip(ClipSpec("A001", "A001C003")), resolve_project="cloud")
    assert _claim(client, worker, cloud_ready=True).json()["uuid"] == third["uuid"]


def test_cancel_and_other_workers(
    studio: Studio, worker: H, client: TestClient, admin_headers: H
) -> None:
    job = _send(studio, target={"kind": "any_render_node"})
    _claim(client, worker)
    node = {
        "hostname": "n2",
        "display_name": "N2",
        "os": "macos",
        "mounts": {"primary": "/V"},
        "is_render_node": True,
    }
    other = client.post("/api/v1/admin/workstations", json=node, headers=admin_headers).json()
    intruder = worker_key(client, admin_headers, other)
    url = f"{URL}/{job['uuid']}"
    assert (
        client.post(f"{url}/heartbeat", headers=intruder).json()["error"]["code"] == "not_your_job"
    )
    client.post(f"{url}/cancel", headers=studio.editor)
    assert client.post(f"{url}/heartbeat", headers=worker).json()["error"]["code"] == "job_canceled"
    with transaction(write=False) as db:
        assert db.query(ResolveJob).one().worker_kind is WorkerKind.HEADLESS
