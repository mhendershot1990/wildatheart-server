"""Files that go to several locations, a drive with its own path, and two jobs for one file."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.copyd_sim import Copyd
from tests.offload_helpers import (
    H,
    Setup,
    add_path_template,
    add_workflow,
    commit,
    copy_row,
    job_body,
    make_setup,
    register,
    start_and_upload,
)
from wah_server.db.engine import transaction
from wah_server.models import Asset, AssetFile
from wah_server.services.resolve_clips import describe

CLIP, LOGO = "Footage/A001_0001.braw", "GFX/logo.png"
DRIVE = [(CLIP, 100), (LOGO, 5)]
NAS, CLOUD, SHUTTLE = "/Volumes/WAH-RAID", "/Volumes/CLOUD", "/Volumes/SHUTTLE1"
IN_PROJECT = "Projects/WAH-7/VIDEO/A001_0001.braw"
GRAPHICS = {"asset_type": "graphics", "path_templates": ["stock"]}
FOOTAGE = {"asset_type": "ocf", "path_templates": ["video", "stock"]}
DRIVE_WITH_PATH = {"kind": "shuttle", "label": "Shuttle 1", "volume_path": SHUTTLE}


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    """A second location, `Cloud drive`, with a path outside any project folder."""
    setup = make_setup(client, admin_headers)
    root = {"key": "cloud", "label": "Cloud drive"}
    added = client.post("/api/v1/storage-roots", json=root, headers=setup.producer)
    assert added.status_code == 201, added.text
    _mount(client, setup, admin_headers)
    client.post(
        "/api/v1/asset-types", json={"key": "graphics", "label": "GFX"}, headers=setup.producer
    )
    add_path_template(client, setup, "video", "{project_path}/VIDEO")
    add_path_template(client, setup, "stock", "Stock/{roll}", storage_root="cloud")
    add_path_template(client, setup, "by_roll", "{roll}")
    return setup


def _mount(client: TestClient, setup: Setup, admin_headers: H) -> None:
    station = setup.assistant["X-WAH-Workstation"]
    url = f"/api/v1/admin/workstations/{station}/mounts/cloud"
    assert client.put(url, json={"mount_path": CLOUD}, headers=admin_headers).status_code == 200


def _targets(client: TestClient, setup: Setup, job: dict) -> dict[str, dict[str, str]]:
    url = f"/api/v1/copy-jobs/{job['uuid']}/plan"
    lines = client.get(url, headers=setup.assistant).json()["lines"]
    return {line["path"]: line["targets"] for line in lines if line["action"] == "copy"}


def _finish(copyd: Copyd) -> None:
    copyd.accept_and_run()
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    lines = copyd.log_lines(size_of=dict(DRIVE))
    assert copyd.upload_log(lines)[-1] == "reconciled"


def _by_hand(client: TestClient, setup: Setup, **job: object) -> dict:
    tags = {"Footage": FOOTAGE, "GFX": GRAPHICS}
    return register(client, setup, DRIVE, jobs=[job_body(None, **job)], tags=tags)["offload"]


def test_one_job_sends_each_file_to_its_own_locations(client: TestClient, setup: Setup) -> None:
    offload = _by_hand(client, setup)
    [job] = offload["jobs"]
    assert {d["label"] for d in job["destinations"]} == {"NAS", "Cloud drive", "Shuttle 1"}
    assert _targets(client, setup, job) == {
        CLIP: {
            NAS: IN_PROJECT,
            CLOUD: "Stock/A001/A001_0001.braw",
            SHUTTLE: f"NAS/{IN_PROJECT}",  # once, under its first path
        },
        LOGO: {CLOUD: "Stock/A001/logo.png", SHUTTLE: "Cloud_drive/Stock/A001/logo.png"},
    }
    copyd = Copyd(client, setup, offload)
    _finish(copyd)
    assert copyd.state()["status"] == "completed"
    assert copyd.roll()["status"] == "secured", "two copies each, wherever they are"


def test_a_shuttle_drive_can_have_its_own_path(client: TestClient, setup: Setup) -> None:
    drive = {**DRIVE_WITH_PATH, "path_template": "by_roll"}
    offload = _by_hand(client, setup, destinations=[{"kind": "locations"}, drive])
    targets = _targets(client, setup, offload["jobs"][0])
    assert targets[CLIP][SHUTTLE] == "A001/A001_0001.braw"
    assert targets[LOGO][SHUTTLE] == "A001/logo.png"


def test_the_same_file_can_go_to_two_jobs(client: TestClient, setup: Setup) -> None:
    footage, stock = (
        add_workflow(client, setup.producer, key, [], [copy_row("ocf", key)])
        for key in ("video", "stock")
    )
    jobs = [
        job_body(footage, destinations=[{"kind": "locations"}]),
        job_body(stock, destinations=[{"kind": "locations"}]),
    ]
    tags = {"Footage": {"workflows": [footage["uuid"], stock["uuid"]]}}
    body = {"jobs": jobs, "exclude": ["GFX"]}
    unsettled = start_and_upload(client, setup, DRIVE, **body)
    refused = commit(client, setup, unsettled["uuid"], DRIVE)
    assert refused.json()["error"]["code"] == "workflow_clash"

    offload = register(client, setup, DRIVE, tags=tags, **body)["offload"]
    first, second = (Copyd(client, setup, offload, job=f"JOB-{n}", number=n) for n in (0, 1))
    _finish(first)
    assert first.roll()["status"] == "offloading"
    _finish(second)
    assert second.roll()["status"] == "secured"


def test_a_canceled_job_keeps_what_the_other_one_still_copies(
    client: TestClient, setup: Setup
) -> None:
    workflows = [
        add_workflow(client, setup.producer, key, [], [copy_row("ocf", key)])
        for key in ("video", "stock")
    ]
    offload = register(
        client,
        setup,
        DRIVE,
        jobs=[job_body(w) for w in workflows],
        tags={"Footage": {"workflows": [w["uuid"] for w in workflows]}},
        exclude=["GFX"],
    )["offload"]
    first = Copyd(client, setup, offload)
    url = f"/api/v1/copy-jobs/{offload['jobs'][1]['uuid']}/cancel"
    assert client.post(url, headers=setup.assistant).status_code == 200
    assert first.state()["waiting_file_count"] == 0
    _finish(first)
    assert first.roll()["status"] == "secured"


def test_two_projects_cannot_take_the_same_place(client: TestClient, setup: Setup) -> None:
    _by_hand(client, setup)
    other = client.post(
        "/api/v1/projects", json={"code": "WAH-8", "name": "Eight"}, headers=setup.producer
    ).json()
    there = Setup(other, setup.camera, setup.day, setup.workflow, setup.producer, setup.assistant)
    add_path_template(client, there, "stock", "Stock/{roll}", storage_root="cloud")
    body = {"camera_uuid": None, "shoot_day_uuid": None, "volume_uuid": "OTHER"}
    tags = {"Footage": {**FOOTAGE, "path_templates": ["stock"]}, "GFX": GRAPHICS}
    started = start_and_upload(client, there, DRIVE, jobs=[job_body(None)], tags=tags, **body)
    refused = commit(client, there, started["uuid"], DRIVE).json()["error"]
    assert refused["code"] == "plan_target_conflict"
    assert refused["details"]["paths"][0] == "Cloud drive/Stock/A001/A001_0001.braw"


def test_an_unmounted_location_is_named_before_and_at_the_commit(
    client: TestClient, admin_headers: H, setup: Setup
) -> None:
    station = setup.assistant["X-WAH-Workstation"]
    url = f"/api/v1/admin/workstations/{station}/mounts/cloud"
    assert client.delete(url, headers=admin_headers).status_code == 204
    tags = {"GFX": GRAPHICS}
    started = start_and_upload(client, setup, DRIVE, jobs=[job_body(None)], tags=tags)
    preview = client.post(
        f"/api/v1/projects/{setup.project['uuid']}/copy-plan/preview",
        json={"offload": started["uuid"]},
        headers=setup.assistant,
    ).json()
    assert preview["unmounted"] == ["Cloud drive"]
    refused = commit(client, setup, started["uuid"], DRIVE)
    assert refused.json()["error"]["code"] == "root_not_mounted"


def test_clips_outside_the_project_folder_get_the_locations_bin(
    client: TestClient, setup: Setup
) -> None:
    tags = {"Footage": {"asset_type": "ocf", "path_templates": ["stock"]}, "GFX": GRAPHICS}
    offload = register(client, setup, DRIVE, jobs=[job_body(None)], tags=tags)["offload"]
    _finish(Copyd(client, setup, offload))
    with transaction(write=False) as db:
        clip = db.scalars(select(Asset).where(Asset.name == "A001_0001")).one()
        [info] = describe(db, [clip])
        assert (info.bin, info.renderable) == ("Cloud_drive/Stock/A001", True)
        copies = db.scalars(select(AssetFile.path).where(AssetFile.source_file_id.is_not(None)))
        assert "Stock/A001/A001_0001.braw" in set(copies)
