"""/api/v2 for a copying tool: what it can offer, and filing a clip's sidecars."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.catalog_helpers import EVENTS, Studio, load, studio
from tests.test_catalog_assets import ROLL, clip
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
    assert [key for key, field in fields.items() if field["required"]] == ["day", "roll"]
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
    assert [f["key"] for f in ocf["fields"] if f["required"]] == ["day", "camera", "roll"]
    ask = {"type": "ocf", "belongs_to": project["id"], "fields": ROLL}
    refused = events.post("place", ask)
    assert "needs a value for 'camera'" in refused.json()["error"]["message"]

    already_there = clip(project["id"], f"{project['folder']}/A.braw")
    assert events.post("assets", already_there).status_code == 201


def test_a_field_the_folder_needs_must_be_required() -> None:
    with pytest.raises(AppError, match="its folder needs 'roll'"):
        load(EVENTS.replace("required: [day, roll]", "required: [day]"))
