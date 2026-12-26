"""Offload layouts (rules / as_is), exclusions and editing before commit (dev-docs/03 §2)."""

import pytest
from fastapi.testclient import TestClient

from tests.offload_helpers import (
    DROP,
    RED_CARD,
    Setup,
    commit,
    make_setup,
    override_ocf,
    plan_lines,
    register,
    start_and_upload,
    start_body,
)

H = dict[str, str]
DRIVE = [
    ("Interviews/Ana/clip01.mov", 100),
    ("Interviews/Ana/clip01.xml", 5),
    ("Broll/clip02.mp4", 200),
    ("Docs/notes.pdf", 7),
    (".DS_Store", 1),
]
TAGS = {
    "Interviews": {"asset_type": "ocf"},
    "Broll": {"asset_type": "ocf"},
    "Docs": {"asset_type": "proxy"},
}
AS_IS = {"layout": "as_is", "camera_uuid": None, "shoot_day_uuid": None, "tags": TAGS}


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    setup = make_setup(client, admin_headers)
    override_ocf(
        client, setup, "{project_path}/01_ORIGINALS/VIDEO/{session}/{roll}"
    )  # needs a shoot day
    return setup


def _as_is(client: TestClient, setup: Setup, card=DRIVE, **extra: object) -> dict:
    body = {**AS_IS, "roll_name": DROP, "volume_uuid": DROP, **extra}
    return register(client, setup, card, **body)


def test_as_is_keeps_the_source_shape_without_a_shoot_day(client: TestClient, setup: Setup) -> None:
    committed = _as_is(client, setup, volume_name="Drive One!")
    offload = committed["offload"]
    assert offload["layout"] == "as_is"
    assert offload["roll_name"] == "Drive_One"
    assert committed["files_by_plan_state"] == {"planned": 4, "not_planned": 1}
    plan = plan_lines(client, setup, offload["uuid"])
    clip = plan["Interviews/Ana/clip01.mov"]
    assert clip["target"] == "Interviews/Ana/clip01.mov"
    assert clip["target_folder"] == ""
    assert clip["asset_type"] == "ocf"
    assert plan["Docs/notes.pdf"]["asset_type"] == "proxy"
    assert plan[".DS_Store"]["action"] == "skip", "two drives' .DS_Store would collide"


def test_as_is_folder(client: TestClient, setup: Setup) -> None:
    committed = _as_is(client, setup, as_is_folder="Archive/Drive1/")
    assert committed["offload"]["as_is_folder"] == "Archive/Drive1"
    plan = plan_lines(client, setup, committed["offload"]["uuid"])
    assert plan["Broll/clip02.mp4"]["target"] == "Archive/Drive1/Broll/clip02.mp4"
    assert plan["Broll/clip02.mp4"]["target_folder"] == "Archive/Drive1"


@pytest.mark.parametrize(
    "extra",
    [
        {**AS_IS, "as_is_folder": "../outside"},
        {**AS_IS, "as_is_folder": "/Volumes/RAID"},
        {**AS_IS, "as_is_folder": "a//b"},
        {"as_is_folder": "Archive"},  # rules layout
        {"roll_name": None},  # rules layout needs a roll name
    ],
)
def test_layout_fields_are_checked(client: TestClient, setup: Setup, extra: dict) -> None:
    body = {**start_body(setup, DRIVE), **extra}
    response = client.post("/api/v1/offloads", json=body, headers=setup.assistant)
    assert response.status_code == 422, response.text


def test_as_is_roll_names_are_derived_and_unique(client: TestClient, setup: Setup) -> None:
    first = start_and_upload(
        client, setup, DRIVE, **AS_IS, roll_name=DROP, volume_name="DRIVE", volume_uuid="V1"
    )
    second = start_and_upload(
        client, setup, DRIVE, **AS_IS, roll_name=DROP, volume_name="DRIVE", volume_uuid="V2"
    )
    again = start_and_upload(
        client, setup, DRIVE, **AS_IS, roll_name=DROP, volume_name="Other", volume_uuid="V1"
    )
    folder = start_and_upload(
        client, setup, DRIVE, **AS_IS, roll_name=DROP, volume_uuid=DROP, source_root="/x/Card 7/"
    )
    assert [o["roll_name"] for o in (first, second, again, folder)] == [
        "DRIVE",
        "DRIVE_2",
        "DRIVE",  # the same card (volume uuid) is the same roll
        "Card_7",
    ]
    named = start_and_upload(client, setup, DRIVE, **AS_IS, roll_name="R9", volume_uuid=DROP)
    assert named["roll_name"] == "R9"


def test_as_is_conflicts_with_another_rolls_files(client: TestClient, setup: Setup) -> None:
    _as_is(client, setup, volume_name="ONE")
    offload = start_and_upload(
        client, setup, DRIVE, **AS_IS, roll_name=DROP, volume_uuid=DROP, volume_name="TWO"
    )
    clash = commit(client, setup, offload["uuid"], DRIVE)
    assert clash.status_code == 409
    error = clash.json()["error"]
    assert error["code"] == "plan_target_conflict"
    assert "Broll/clip02.mp4" in error["details"]["paths"]
    other_folder = _as_is(client, setup, volume_name="THREE", as_is_folder="Drive3")
    assert other_folder["files_by_plan_state"]["planned"] == 4


def test_exclusions_skip_whole_clips_in_rules_layout(client: TestClient, setup: Setup) -> None:
    rmd = "A001_C001_0101XX.RDC/A001_C001_0101XX.RMD"
    committed = register(client, setup, exclude=[rmd, ".DS_Store"])
    assert committed["files_by_plan_state"] == {"planned": 2, "not_planned": 4}
    plan = plan_lines(client, setup, committed["offload"]["uuid"])
    assert {plan[p]["action"] for p, _ in RED_CARD[:3]} == {"skip"}, "the clip isn't split"
    assert plan[".DS_Store"]["action"] == "skip"
    assert plan["SOUND/T001.WAV"]["target"] == "01_ORIGINALS/VIDEO/03/A001/SOUND/T001.WAV"
    assert committed["offload"]["exclude"] == [rmd, ".DS_Store"]


def test_exclusions_take_folders_in_as_is_layout(client: TestClient, setup: Setup) -> None:
    rmd = "A001_C001_0101XX.RDC/A001_C001_0101XX.RMD"
    tags = {"SOUND": {"asset_type": "ocf"}}
    committed = _as_is(client, setup, RED_CARD, exclude=[rmd, "DCIM"], tags=tags)
    plan = plan_lines(client, setup, committed["offload"]["uuid"])
    assert {plan[p]["action"] for p, _ in RED_CARD[:3]} == {"skip"}, "the clip isn't split"
    assert plan["DCIM/IMG_0001.JPG"]["action"] == "skip"
    assert plan["SOUND/T001.WAV"]["target"] == "SOUND/T001.WAV"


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


def test_patch_layout_and_roll_rules(client: TestClient, setup: Setup) -> None:
    register(client, setup)  # roll A001 exists with files
    offload = start_and_upload(client, setup, DRIVE, roll_name="B001", volume_uuid=DROP)
    url = f"/api/v1/offloads/{offload['uuid']}"
    taken = client.patch(url, json={"roll_name": "A001"}, headers=setup.assistant)
    assert taken.json()["error"]["code"] == "roll_name_taken"
    folder_only = client.patch(url, json={"as_is_folder": "X"}, headers=setup.assistant)
    assert folder_only.json()["error"]["code"] == "as_is_folder_needs_as_is"
    body = {"layout": "as_is", "as_is_folder": "X", "exclude": ["Docs"], "tags": TAGS}
    patched = client.patch(url, json=body, headers=setup.assistant).json()
    assert (patched["layout"], patched["as_is_folder"], patched["exclude"]) == (
        "as_is",
        "X",
        ["Docs"],
    )
    assert commit(client, setup, offload["uuid"], DRIVE).status_code == 200

    reoffload = start_and_upload(client, setup, RED_CARD, reoffload=True)
    shared = client.patch(
        f"/api/v1/offloads/{reoffload['uuid']}", json={"roll_name": "Z1"}, headers=setup.assistant
    )
    assert shared.json()["error"]["code"] == "roll_not_renamable"
