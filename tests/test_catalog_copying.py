"""/api/v2 for a copying tool: what it can offer, and filing a clip's sidecars."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.catalog_helpers import EVENTS, Studio, load, studio
from tests.test_catalog_assets import ROLL, clip
from wah_server.admin_ui.rendering import format_frames
from wah_server.errors import AppError


def test_it_offers_one_step_at_a_time(events: Studio, project: dict[str, Any]) -> None:
    top = events.get("copy-choices")
    assert (top["homes_label"], [h["name"] for h in top["homes"]]) == ("Program", ["Retreats"])
    assert top["types"] == []

    program = events.get("copy-choices", home=project["belongs_to"])
    assert program["homes_label"] == "Project"
    assert [h["id"] for h in program["homes"]] == [project["id"]]

    events.post("assets", clip(project["id"], f"{project['folder']}/A.braw"))
    inside = events.get("copy-choices", home=project["id"])
    assert (inside["homes_label"], inside["homes"]) == (None, [])
    assert [t["key"] for t in inside["types"]] == ["ocf", "graphic"]
    fields = {f["key"]: f for f in inside["types"][0]["fields"]}
    (standard,) = inside["types"][0]["paths"]
    assert (standard["name"], standard["required"]) == (None, ["day", "roll"])
    assert (standard["folder"], standard["shared"]) == (
        "{project.folder}/ORIGINALS/{day}/{session?}/{roll}",
        False,
    )
    assert inside["types"][1]["paths"][0]["shared"] is True
    assert [key for key, field in fields.items() if field["names_folder"]] == ["roll"]
    assert fields["day"]["known"] == ["01"]
    assert fields["camera"]["known"] == []


def test_another_studio_gets_its_own_steps(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    other = studio(client, admin_headers, "episodic-test.yml", "work")
    show = other.add("show", name="Northstar", fields={"code": "NORTHSTAR"})
    other.add("episode", show["id"], name="Pilot", fields={"code": "E101"})
    assert other.get("copy-choices")["homes_label"] == "Show"
    assert [h["name"] for h in other.get("copy-choices", home=show["id"])["homes"]] == ["Pilot"]


def test_sidecars_become_their_own_asset(events: Studio, project: dict[str, Any]) -> None:
    folder = f"{project['folder']}/ORIGINALS/01/S01/A002"
    message = clip(project["id"], f"{folder}/A002_C001.mxf")
    xml = {"location": "video_server", "path": f"{folder}/A002_C001.xml", "size": 1}
    message["files"].append({**xml, "sidecar": True})
    saved = events.post("assets", message).json()
    assert [f["path"] for f in saved["files"]] == [f"{folder}/A002_C001.mxf"]
    assert events.post("assets", message).status_code == 200

    (sidecar,) = events.get("assets", type="sidecar")["items"]
    assert sidecar["made_from"] == [saved["id"]]
    assert sidecar["fields"] == {"roll": "A002"}
    assert [(f["path"], f["outside_layout"]) for f in sidecar["files"]] == [(xml["path"], False)]


def test_a_cards_own_files_belong_to_the_project(events: Studio, project: dict[str, Any]) -> None:
    folder = f"{project['folder']}/ORIGINALS/01/S01/A002"
    message = clip(project["id"], f"{folder}/MEDIAPRO.XML")
    message["files"][0]["sidecar"] = True
    saved = events.post("assets", message).json()
    assert (saved["type"], saved["made_from"]) == ("sidecar", [])
    assert (saved["folder"], saved["files"][0]["outside_layout"]) == (folder, False)
    assert events.get("assets", type="ocf")["items"] == []


def test_a_required_field_is_asked_for_before_copying(
    events: Studio, project: dict[str, Any]
) -> None:
    load(EVENTS.replace("required: [day, roll]", "required: [day, roll, camera]"))
    (ocf, _) = events.get("copy-choices", home=project["id"])["types"]
    assert ocf["paths"][0]["required"] == ["day", "camera", "roll"]
    ask = {"type": "ocf", "belongs_to": project["id"], "fields": ROLL}
    refused = events.post("place", ask)
    assert "needs a value for 'camera'" in refused.json()["error"]["message"]

    already_there = clip(project["id"], f"{project['folder']}/A.braw")
    assert events.post("assets", already_there).status_code == 201


def test_a_field_the_folder_needs_must_be_required() -> None:
    with pytest.raises(AppError, match="its folder needs 'roll'"):
        load(EVENTS.replace("required: [day, roll]", "required: [day]"))


def test_an_image_sequence_is_one_file(events: Studio, project: dict[str, Any]) -> None:
    path = f"{project['folder']}/ORIGINALS/01/S01/A002/C001.####.arx"
    message = clip(project["id"], path)
    message["files"][0]["frames"] = "1001-1098"
    events.post("assets", message)
    message["files"][0]["frames"] = "1001-1098,1100"  # the last one arrived later
    (file,) = events.post("assets", message).json()["files"]
    assert (file["path"], file["frames"]) == (path, "1001-1098,1100")
    message["files"][0]["frames"] = "1001..1100"
    assert events.post("assets", message).status_code == 422


@pytest.mark.parametrize(
    ("frames", "shown"),
    [
        ("1001-3000", "2,000 frames, 1001 to 3000"),
        ("1-5,7,10-11", "8 frames, 1 to 11, missing 6, 8 to 9"),
        ("1,3,5,7,9,11,13", "7 frames, 1 to 13, missing 2, 4, 6, 8, 10 and more"),
    ],
)
def test_admin_says_which_frames_are_missing(frames: str, shown: str) -> None:
    assert format_frames(frames) == shown
