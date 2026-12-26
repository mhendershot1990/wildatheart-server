"""What the user picks for one offload: skips, roll name and changes before the commit
(dev-docs/03 §2)."""

import pytest
from fastapi.testclient import TestClient

from tests.offload_helpers import (
    DROP,
    RED_CARD,
    Setup,
    add_path_template,
    commit,
    copy_row,
    job_body,
    make_setup,
    override_ocf,
    plan_lines,
    register,
    start_and_upload,
)

H = dict[str, str]
DRIVE = [
    ("Interviews/Ana/clip01.mov", 100),
    ("Interviews/Ana/clip01.xml", 5),
    ("Broll/clip02.mp4", 200),
    ("Docs/notes.pdf", 7),
    (".DS_Store", 1),
]
# A whole drive by hand: no camera or day, everything into one folder.
BY_HAND = {
    "jobs": [job_body(None)],
    "camera_uuid": None,
    "shoot_day_uuid": None,
    "roll_name": DROP,
    "volume_uuid": DROP,
    "tags": {name: {"asset_type": "ocf"} for name in ("Interviews", "Broll", "Docs")},
    "copy_rows": [copy_row("ocf", "whole")],
}
RMD = "A001_C001_0101XX.RDC/A001_C001_0101XX.RMD"


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    setup = make_setup(client, admin_headers)
    override_ocf(
        client, setup, "{project_path}/01_ORIGINALS/VIDEO/{session}/{roll}"
    )  # needs a shoot day
    add_path_template(client, setup, "whole", "{project_path}")
    add_path_template(client, setup, "archive", "{project_path}/Archive/{roll}")
    return setup


def _by_hand(client: TestClient, setup: Setup, **extra: object) -> dict:
    return start_and_upload(client, setup, DRIVE, **{**BY_HAND, **extra})


def test_a_drive_keeps_its_shape_in_the_project_folder(client: TestClient, setup: Setup) -> None:
    offload = register(client, setup, DRIVE, **BY_HAND, volume_name="Drive One!")["offload"]
    assert (offload["jobs"][0]["label"], offload["roll_name"]) == ("By hand", "Drive_One")
    plan = plan_lines(client, setup, offload["uuid"])
    clip = plan["Interviews/Ana/clip01.mov"]
    assert (clip["target"], clip["target_folder"]) == ("Interviews/Ana/clip01.mov", "")
    assert plan[".DS_Store"]["action"] == "skip", "two drives' .DS_Store would collide"


def test_roll_names_are_derived_and_unique(client: TestClient, setup: Setup) -> None:
    offloads = [
        _by_hand(client, setup, volume_name="DRIVE", volume_uuid="V1"),
        _by_hand(client, setup, volume_name="DRIVE", volume_uuid="V2"),
        _by_hand(client, setup, volume_name="Other", volume_uuid="V1"),
        _by_hand(client, setup, source_root="/x/Card 7/"),
        _by_hand(client, setup, roll_name="R9"),
    ]
    assert [o["roll_name"] for o in offloads] == [
        "DRIVE",
        "DRIVE_2",
        "DRIVE",  # the same card (volume uuid) is the same roll
        "Card_7",
        "R9",
    ]


def test_another_rolls_files_are_never_overwritten(client: TestClient, setup: Setup) -> None:
    register(client, setup, DRIVE, **BY_HAND, volume_name="ONE")
    offload = _by_hand(client, setup, volume_name="TWO")
    clash = commit(client, setup, offload["uuid"], DRIVE)
    assert clash.status_code == 409
    error = clash.json()["error"]
    assert error["code"] == "plan_target_conflict"
    assert "Broll/clip02.mp4" in error["details"]["paths"]
    url = f"/api/v1/offloads/{offload['uuid']}"
    elsewhere = {"copy_rows": [copy_row("ocf", "archive")]}
    assert client.patch(url, json=elsewhere, headers=setup.assistant).status_code == 200
    assert commit(client, setup, offload["uuid"], DRIVE).status_code == 200
    plan = plan_lines(client, setup, offload["uuid"])
    assert plan["Broll/clip02.mp4"]["target"] == "Archive/TWO/Broll/clip02.mp4"


def test_exclusions_skip_whole_clips_and_folders(client: TestClient, setup: Setup) -> None:
    committed = register(client, setup, exclude=[RMD, "DCIM"])
    assert committed["files_by_plan_state"] == {"planned": 1, "not_planned": 5}
    plan = plan_lines(client, setup, committed["offload"]["uuid"])
    assert {plan[p]["action"] for p, _ in RED_CARD[:3]} == {"skip"}, "the clip isn't split"
    assert plan["DCIM/IMG_0001.JPG"]["action"] == "skip"
    assert plan["SOUND/T001.WAV"]["target"] == "01_ORIGINALS/VIDEO/03/A001/SOUND/T001.WAV"
    assert committed["offload"]["exclude"] == [RMD, "DCIM"]


def test_unknown_exclusion_is_refused(client: TestClient, setup: Setup) -> None:
    offload = start_and_upload(client, setup, RED_CARD, exclude=["NOPE/x.mov", "SOUND"])
    refused = commit(client, setup, offload["uuid"], RED_CARD)
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "unknown_excluded_path"
    assert refused.json()["error"]["details"]["paths"] == ["NOPE/x.mov"]


def test_patch_fills_values_before_commit(client: TestClient, setup: Setup) -> None:
    offload = start_and_upload(client, setup, RED_CARD, shoot_day_uuid=None)
    url = f"/api/v1/offloads/{offload['uuid']}"
    refused = commit(client, setup, offload["uuid"], RED_CARD)
    assert refused.json()["error"]["code"] == "missing_variables"

    body = {"shoot_day_uuid": setup.day["uuid"], "roll_name": "B007"}
    patched = client.patch(url, json=body, headers=setup.assistant)
    assert patched.status_code == 200, patched.text
    assert patched.json()["roll_name"] == "B007"
    assert patched.json()["shoot_day_uuid"] == setup.day["uuid"]
    committed = commit(client, setup, offload["uuid"], RED_CARD)
    assert committed.status_code == 200, committed.text
    plan = plan_lines(client, setup, offload["uuid"])
    assert plan["SOUND/T001.WAV"]["target_folder"] == "01_ORIGINALS/VIDEO/03/B007"
    late = client.patch(url, json={"roll_name": "B008"}, headers=setup.assistant)
    assert late.json()["error"]["code"] == "offload_already_committed"


def test_patch_choices_and_roll_rules(client: TestClient, setup: Setup) -> None:
    register(client, setup)  # roll A001 exists with files
    offload = start_and_upload(client, setup, DRIVE, roll_name="B001", volume_uuid=DROP)
    url = f"/api/v1/offloads/{offload['uuid']}"
    taken = client.patch(url, json={"roll_name": "A001"}, headers=setup.assistant)
    assert taken.json()["error"]["code"] == "roll_name_taken"
    body = {
        "jobs": BY_HAND["jobs"],
        "tags": BY_HAND["tags"],
        "copy_rows": BY_HAND["copy_rows"],
        "exclude": ["Docs"],
    }
    patched = client.patch(url, json=body, headers=setup.assistant).json()
    assert ([j["workflow"] for j in patched["jobs"]], patched["exclude"]) == ([None], ["Docs"])
    assert patched["copy_rows"][0]["path_template"] == "whole"
    assert commit(client, setup, offload["uuid"], DRIVE).status_code == 200

    reoffload = start_and_upload(client, setup, RED_CARD, reoffload=True)
    shared = client.patch(
        f"/api/v1/offloads/{reoffload['uuid']}", json={"roll_name": "Z1"}, headers=setup.assistant
    )
    assert shared.json()["error"]["code"] == "roll_not_renamable"
