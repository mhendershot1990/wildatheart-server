"""Sending clips to Resolve: per-day jobs, audio matching, validation, rights, cancel."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.resolve_helpers import ClipSpec, Studio, add_clip, add_roll, make_studio
from wah_server.models import AssetStatus, CopyStatus
from wah_server.services.project_variables import today

H = dict[str, str]
AUDIO = "audio_original"


@pytest.fixture
def studio(client: TestClient, admin_headers: H) -> Studio:
    made = make_studio(client, admin_headers)
    add_roll(made, "A001", 1, "A")
    add_roll(made, "B001", 1, "B")
    add_roll(made, "A002", 2, "A")
    add_roll(made, "SND01", 1, "SND")
    add_roll(made, "ZM01", 1, "ZOOM")
    return made


def _ids(studio: Studio, job: dict) -> dict[str, list[str]]:
    detail = studio.client.get(f"/api/v1/resolve-jobs/{job['uuid']}", headers=studio.editor)
    by_role: dict[str, list[str]] = {"video": [], "audio": []}
    for item in detail.json()["items"]:
        by_role[item["role"]].append(item["clip_name"])
    return by_role


def test_one_job_per_shoot_day(studio: Studio) -> None:
    add_clip(ClipSpec("A001", "A001C001"))
    add_clip(ClipSpec("B001", "B001C001"))
    add_clip(ClipSpec("A002", "A002C001"))
    add_clip(ClipSpec("SND01", "T001", AUDIO))
    add_roll(studio, "SND02", 2, "SND")
    add_clip(ClipSpec("SND02", "T101", AUDIO))
    sent = studio.send(rolls=[_roll(studio, "A001"), _roll(studio, "B001"), _roll(studio, "A002")])
    assert sent["status"] == 201, sent
    jobs = sent["jobs"]
    assert [(j["day_number"], j["status"], j["target"]) for j in jobs] == [
        (1, "queued", "workstation"),
        (2, "queued", "workstation"),
    ]
    assert jobs[0]["target_workstation_uuid"] == studio.station["uuid"]
    assert _ids(studio, jobs[0]) == {"video": ["A001C001", "B001C001"], "audio": ["T001"]}
    assert _ids(studio, jobs[1]) == {"video": ["A002C001"], "audio": ["T101"]}
    timeline = jobs[0]["steps"][3]
    assert timeline["options"] == {"name": "01_2026-03-01", "bin": "Timelines/01"}
    render = jobs[0]["steps"][4]["options"]
    assert render["resolve_preset_name"] == "WAH Proxy" and render["link_as_proxy"] is True
    assert all(step["status"] == "pending" for step in jobs[0]["steps"])


def test_the_first_send_makes_the_resolve_project(studio: Studio, client: TestClient) -> None:
    url = f"/api/v1/projects/{studio.project['uuid']}/resolve-projects"
    old = client.get(url, headers=studio.producer).json()[0]
    archive = f"/api/v1/resolve-projects/{old['uuid']}/archive"
    client.post(archive, headers=studio.producer | {"If-Match": str(old["version"])})
    clip = add_clip(ClipSpec("A001", "A001C001"))
    for _ in range(2):
        assert studio.send(clips=[clip], workflow="proxies")["status"] == 201
    made = client.get(url, headers=studio.producer).json()
    assert [(r["key"], r["is_main"], r["db_name"]) for r in made] == [
        ("renders", True, "Local Database")
    ]


def test_timeline_dates(studio: Studio, client: TestClient) -> None:
    """{date} is today; {day_date} (in the default name) needs a shoot day with a date."""
    days = f"/api/v1/projects/{studio.project['uuid']}/shoot-days"
    undated = client.post(days, json={"day_number": 3}, headers=studio.producer).json()
    studio.days[3] = undated["uuid"]
    add_roll(studio, "A003", 3, "A")
    clip = add_clip(ClipSpec("A003", "A003C001"))
    dated = {"type": "build_timeline", "name": "{session}_{date}"}
    sent = studio.send(clips=[clip], workflow=None, steps=[dated])
    assert sent["jobs"][0]["steps"][2]["options"]["name"] == f"03_{today()}"
    refused = studio.send(clips=[clip], workflow=None, steps=[{"type": "build_timeline"}])
    assert refused["error"]["code"] == "missing_variables"


def _roll(studio: Studio, name: str) -> str:
    url = f"/api/v1/projects/{studio.project['uuid']}/rolls"
    rolls = studio.client.get(url, headers=studio.producer).json()["items"]
    return next(r["uuid"] for r in rolls if r["name"] == name)


def test_audio_sources_all_or_primary(studio: Studio) -> None:
    video = add_clip(ClipSpec("A001", "A001C001"))
    add_clip(ClipSpec("SND01", "T001", AUDIO))
    add_clip(ClipSpec("ZM01", "ZOOM0001", AUDIO))
    everything = studio.send(clips=[video])
    assert _ids(studio, everything["jobs"][0])["audio"] == ["T001", "ZOOM0001"]
    assert everything["jobs"][0]["audio_sources"] == "all"
    unsure = studio.send(clips=[video], audio_sources="primary")
    assert unsure["error"]["code"] == "primary_recorder_required"
    assert unsure["error"]["details"]["recorders"] == ["SND", "ZOOM"]
    wrong = studio.send(clips=[video], audio_sources="primary", primary_recorder="X")
    assert wrong["error"]["code"] == "unknown_recorder"
    zoom = studio.send(clips=[video], audio_sources="primary", primary_recorder="ZOOM")
    job = zoom["jobs"][0]
    assert _ids(studio, job)["audio"] == ["ZOOM0001"]
    assert job["primary_recorder"] == "ZOOM"
    assert job["steps"][2]["options"]["audio_sources"] == "primary"
    assert job["steps"][2]["options"]["primary_recorder"] == "ZOOM"


def test_no_audio_is_refused_when_the_workflow_syncs(studio: Studio) -> None:
    video = add_clip(ClipSpec("A002", "A002C001"))
    refused = studio.send(clips=[video])
    assert refused["status"] == 422
    assert refused["error"]["code"] == "no_audio_for_sync"
    assert refused["error"]["details"]["day_number"] == 2
    proxies = studio.send(clips=[video], workflow="proxies")
    assert proxies["status"] == 201
    assert proxies["jobs"][0]["audio_sources"] is None


def test_timecode_flags(studio: Studio) -> None:
    add_clip(ClipSpec("SND01", "T001", AUDIO, start_tc="10:00:00:00", frames=25 * 600))
    synced = add_clip(ClipSpec("A001", "A001C001", start_tc="10:05:00:00"))
    phone = add_clip(ClipSpec("A001", "IMG_0001", start_tc=None))
    later = add_clip(ClipSpec("B001", "B001C009", start_tc="14:00:00:00"))
    job = studio.send(clips=[synced, phone, later])["jobs"][0]
    detail = studio.client.get(f"/api/v1/resolve-jobs/{job['uuid']}", headers=studio.editor).json()
    flags = {i["clip_name"]: i["flags"] for i in detail["items"]}
    assert flags == {
        "A001C001": [],
        "IMG_0001": ["no_timecode"],
        "B001C009": ["no_audio_match"],
        "T001": [],
    }
    item = next(i for i in detail["items"] if i["clip_name"] == "A001C001")
    assert item["bin"] == "01_ORIGINALS/A001"
    assert item["files"] == ["/Volumes/WAH/Projects/CAP-1/01_ORIGINALS/A001/A001C001.mov"]
    assert detail["project_folder"] == "/Volumes/WAH/Projects/CAP-1"
    assert detail["resolve_project"]["project_name"] == "CAP-1_renders"


def test_only_renderable_clips(studio: Studio) -> None:
    add_clip(ClipSpec("SND01", "T001", AUDIO))
    copying = add_clip(
        ClipSpec("A001", "C1", status=AssetStatus.COPYING, copy_status=CopyStatus.EXPECTED)
    )
    partial = add_clip(
        ClipSpec("A001", "C2", status=AssetStatus.PARTIAL, copy_status=CopyStatus.COPIED)
    )
    refused = studio.send(clips=[copying, partial])
    assert refused["error"]["code"] == "clips_not_renderable"
    assert [c["status"] for c in refused["error"]["details"]["clips"]] == ["copying"]
    assert studio.send(clips=[partial])["status"] == 201


def test_rights_and_targets(studio: Studio, client: TestClient, admin_headers: H) -> None:
    video = add_clip(ClipSpec("A001", "A001C001"))
    add_clip(ClipSpec("SND01", "T001", AUDIO))
    make_user("vic")
    viewer = studio.send(headers=login(client, "vic"), clips=[video])
    assert viewer["status"] == 403
    me = studio.send(clips=[video], target={"kind": "session"})
    assert me["status"] == 201 and me["jobs"][0]["target"] == "session"
    pat = client.get("/api/v1/me", headers=studio.producer).json()["user_uuid"]
    for_pat = studio.send(clips=[video], target={"kind": "session", "user": pat})
    assert for_pat["status"] == 403, "editors only send to their own Resolve"
    assert (
        studio.send(studio.producer, clips=[video], target={"kind": "session", "user": pat})[
            "status"
        ]
        == 201
    )
    plain = {"hostname": "bay", "display_name": "Bay", "os": "macos", "mounts": {"primary": "/V"}}
    bay = client.post("/api/v1/admin/workstations", json=plain, headers=admin_headers).json()
    target = {"kind": "workstation", "workstation": bay["uuid"]}
    assert studio.send(clips=[video], target=target)["error"]["code"] == "not_a_render_node"


def test_idempotency_key(studio: Studio) -> None:
    video = add_clip(ClipSpec("A001", "A001C001"))
    add_clip(ClipSpec("SND01", "T001", AUDIO))
    headers = {**studio.editor, "Idempotency-Key": "send-1"}
    first = studio.send(headers, clips=[video])
    again = studio.send(headers, clips=[video])
    assert (first["status"], again["status"]) == (201, 200)
    assert [j["uuid"] for j in again["jobs"]] == [j["uuid"] for j in first["jobs"]]
    reused = studio.send(headers, clips=[video], resolve_project="edit")
    assert reused["error"]["code"] == "idempotency_key_reused"


def test_list_and_cancel(studio: Studio) -> None:
    video = add_clip(ClipSpec("A001", "A001C001"))
    add_clip(ClipSpec("SND01", "T001", AUDIO))
    job = studio.send(clips=[video])["jobs"][0]
    url = "/api/v1/resolve-jobs"
    listed = studio.client.get(url, params={"status": "queued"}, headers=studio.producer).json()
    assert [j["uuid"] for j in listed["items"]] == [job["uuid"]]
    canceled = studio.client.post(f"{url}/{job['uuid']}/cancel", headers=studio.editor).json()
    assert canceled["status"] == "canceled"
    assert canceled["item_counts"] == {"skipped": 2}
    again = studio.client.post(f"{url}/{job['uuid']}/cancel", headers=studio.editor)
    assert again.status_code == 200, "cancelling twice is a no-op"
