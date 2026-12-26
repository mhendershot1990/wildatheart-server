"""Registering offloads: manifest pages, commit, copy plan (dev-docs/03 §2, Copy plans)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import make_asset_types
from tests.offload_helpers import (
    RED_CARD,
    Setup,
    copy_rule,
    make_setup,
    override_ocf,
    plan_lines,
    register,
    set_rules,
    start_body,
)
from wah_server.db.engine import transaction
from wah_server.models import AssetFile

H = dict[str, str]


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    make_asset_types("podcast_audio")
    return make_setup(client, admin_headers)


def test_default_plan_copies_the_whole_card_as_ocf(client: TestClient, setup: Setup) -> None:
    committed = register(client, setup)
    offload = committed["offload"]
    assert committed["card_format"] == "red"
    assert committed["clip_count"] == 3  # RED clip, WAV, JPG
    assert committed["files_by_plan_state"] == {"planned": 6}
    assert offload["status"] == "pending"
    assert offload["planned_file_count"] == 6
    nas, shuttle = offload["destinations"]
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


def _add_distribution_rules(client: TestClient, setup: Setup) -> None:
    """A podcast path template, and rules: WAVs to it, skip stills and any clip with an RMD."""
    path_template = {
        "key": "podcast_audio",
        "label": "Podcast audio",
        "type": "copy",
        "asset_type": "podcast_audio",
        "folder": "{project_path}/Audio/Podcast/D{day:02}",
    }
    assert (
        client.post(
            "/api/v1/path-templates", json=path_template, headers=setup.producer
        ).status_code
        == 201
    )
    rules = [
        copy_rule("**/*.wav", "podcast_audio"),
        {"match_role": "still", "action": "skip"},
        {"match_glob": "**/*.RMD", "action": "skip"},
    ]
    set_rules(client, setup, rules)


def test_rules_distribute_whole_clips(client: TestClient, setup: Setup) -> None:
    _add_distribution_rules(client, setup)
    committed = register(client, setup)
    # WAV + .DS_Store planned; the JPG and the whole RED clip (its RMD matched rule 3) skipped.
    assert committed["files_by_plan_state"] == {"planned": 2, "not_planned": 4}
    plan = plan_lines(client, setup, committed["offload"]["uuid"])
    assert plan["SOUND/T001.WAV"]["target_folder"] == "Audio/Podcast/D03"
    assert plan["SOUND/T001.WAV"]["target"] == "Audio/Podcast/D03/SOUND/T001.WAV"
    assert plan["DCIM/IMG_0001.JPG"]["target"] is None
    assert plan["SOUND/T001.WAV"]["asset_type"] == "podcast_audio"
    assert plan["DCIM/IMG_0001.JPG"]["action"] == "skip"
    # Rules match whole clips: the RMD rides along with its RED clip (glob matched a member).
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
