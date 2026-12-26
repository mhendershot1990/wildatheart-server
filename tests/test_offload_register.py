"""Registering offloads: manifest pages, commit, copy plan (dev-docs/03 §2, Copy plans)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import make_asset_types
from tests.offload_helpers import (
    RED_CARD,
    Setup,
    add_path_template,
    copy_row,
    make_setup,
    override_ocf,
    plan_lines,
    register,
    set_steps,
    start_body,
    tag_row,
)
from wah_server.db.engine import transaction
from wah_server.models import AssetFile

H = dict[str, str]


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    make_asset_types("podcast_audio")
    return make_setup(client, admin_headers)


def test_a_camera_card_is_copied_whole(client: TestClient, setup: Setup) -> None:
    committed = register(client, setup)
    offload = committed["offload"]
    assert committed["card_format"] == "red"
    assert committed["clip_count"] == 3  # RED clip, WAV, JPG
    assert committed["files_by_plan_state"] == {"planned": 5, "not_planned": 1}  # .DS_Store
    assert offload["status"] == "pending"
    assert offload["planned_file_count"] == 5
    nas, shuttle = offload["jobs"][0]["destinations"]
    assert nas["absolute_destination_path"] == "/Volumes/WAH-RAID/Projects/WAH-7"
    assert shuttle["absolute_destination_path"] == "/Volumes/SHUTTLE1/WAH-7"
    assert shuttle["destination_path"] == "shuttle:SHUTTLE1/WAH-7"

    plan = plan_lines(client, setup, offload["uuid"])
    r3d = plan["A001_C001_0101XX.RDC/A001_C001_0101XX_001.R3D"]
    assert r3d == {
        "path": "A001_C001_0101XX.RDC/A001_C001_0101XX_001.R3D",
        "clip": None,
        "action": "copy",
        "asset_type": "ocf",
        "target_folder": "Footage/D03/A/A001",
        "target": "Footage/D03/A/A001/A001_C001_0101XX.RDC/A001_C001_0101XX_001.R3D",
    }
    roll = client.get(f"/api/v1/rolls/{offload['roll_uuid']}", headers=setup.producer).json()
    assert roll["card_format"] == "red"
    assert roll["status"] == "offloading"


def test_a_workflow_distributes_whole_clips(client: TestClient, setup: Setup) -> None:
    """WAVs go to a podcast path; stills and any clip with an RMD are skipped."""
    add_path_template(client, setup, "podcast_audio", "{project_path}/Audio/Podcast/D{day:02}")
    tags = [
        tag_row("**/*.wav", "podcast_audio"),
        {"match": {"role": "still"}, "skip": True},
        tag_row("**/*.RMD"),
    ]
    set_steps(client, setup, tags, [copy_row("podcast_audio", "podcast_audio")])
    committed = register(client, setup)
    assert committed["files_by_plan_state"] == {"planned": 1, "not_planned": 5}
    plan = plan_lines(client, setup, committed["offload"]["uuid"])
    assert plan["SOUND/T001.WAV"]["target_folder"] == "Audio/Podcast/D03"
    assert plan["SOUND/T001.WAV"]["target"] == "Audio/Podcast/D03/SOUND/T001.WAV"
    assert plan["DCIM/IMG_0001.JPG"]["target"] is None
    assert plan["SOUND/T001.WAV"]["asset_type"] == "podcast_audio"
    assert plan["DCIM/IMG_0001.JPG"]["action"] == "skip"
    # Rows match whole clips: the RED clip is skipped with its RMD.
    assert {plan[p]["action"] for p, _ in RED_CARD[:3]} == {"skip"}
    with transaction(write=False) as db:
        jpg = db.scalar(
            select(AssetFile).where(AssetFile.card_relative_path == "DCIM/IMG_0001.JPG")
        )
        assert jpg is not None and jpg.copy_status == "not_planned"
        assert jpg.relative_path is None


def test_manifest_pages_are_idempotent_and_checked(client: TestClient, setup: Setup) -> None:
    started = client.post(
        "/api/v1/offloads", json=start_body(setup, RED_CARD), headers=setup.assistant
    )
    url = f"/api/v1/offloads/{started.json()['uuid']}"
    first = [{"path": p, "size": s} for p, s in RED_CARD[:3]]
    for _ in range(2):  # resending a page is a no-op
        staged = client.post(
            f"{url}/manifest", json={"page": 1, "lines": first}, headers=setup.assistant
        )
        assert staged.json() == {"staged": 3}
    repeat = client.post(
        f"{url}/manifest", json={"page": 2, "lines": first[:1]}, headers=setup.assistant
    )
    assert repeat.json()["error"]["code"] == "duplicate_manifest_path"

    short = {"pages": 1, "file_count": 6, "bytes": 2561}
    incomplete = client.post(f"{url}/manifest/commit", json=short, headers=setup.assistant)
    assert incomplete.json()["error"]["code"] == "manifest_incomplete"
    escape = [{"path": "../etc/passwd", "size": 1}]
    assert (
        client.post(
            f"{url}/manifest", json={"page": 3, "lines": escape}, headers=setup.assistant
        ).status_code
        == 422
    )


def test_roll_rules_on_start(client: TestClient, setup: Setup) -> None:
    body = start_body(setup, RED_CARD)
    no_station = {k: v for k, v in setup.assistant.items() if k != "X-WAH-Workstation"}
    missing = client.post("/api/v1/offloads", json=body, headers=no_station)
    assert missing.json()["error"]["code"] == "workstation_required"

    other_name = client.post(
        "/api/v1/offloads", json={**body, "roll_name": "A001"}, headers=setup.assistant
    )
    assert other_name.status_code == 201
    same_card = client.post(
        "/api/v1/offloads", json={**body, "roll_name": "A002"}, headers=setup.assistant
    )
    assert same_card.json()["error"]["code"] == "card_already_registered_as"


def test_the_folder_can_name_who_offloads(client: TestClient, setup: Setup) -> None:
    override_ocf(client, setup, "{project_path}/{user}/{roll}")
    offload = register(client, setup)["offload"]
    plan = plan_lines(client, setup, offload["uuid"])
    assert plan["SOUND/T001.WAV"]["target_folder"] == "ash/A001"


def test_missing_camera_blocks_a_plan_that_needs_it(client: TestClient, setup: Setup) -> None:
    with pytest.raises(AssertionError, match="missing_variables"):
        register(client, setup, camera_uuid=None)
