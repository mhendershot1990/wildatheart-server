"""/api/v2 for a tool that finds files and makes new ones, such as the Resolve plugin."""

from typing import Any
from uuid import uuid7

from fastapi.testclient import TestClient

from tests.catalog_helpers import EVENTS, Studio, load, studio
from tests.conftest import login, make_user


def test_an_export_can_be_what_the_schema_names(events: Studio, project: dict[str, Any]) -> None:
    assert [h["name"] for h in events.get("export-choices")["homes"]] == ["Retreats"]
    program = events.get("export-choices", home=project["belongs_to"])
    assert [h["id"] for h in program["homes"]] == [project["id"]]

    inside = events.get("export-choices", home=project["id"])
    assert [t["key"] for t in inside["types"]] == ["review"]
    assert inside["location"] == "video_server"
    assert [p["folder"] for p in inside["types"][0]["paths"]] == ["{project.folder}/REVIEW"]


def test_another_studio_exports_its_own_types(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    other = studio(client, admin_headers, "episodic-test.yml", "work")
    show = other.add("show", name="Northstar", fields={"code": "NS"})
    steps = other.get("export-choices", home=show["id"])
    assert steps["homes_label"] == "Episode / Asset"
    build = other.add("build", show["id"], name="Robot", fields={"kind": "prop"})
    (version,) = other.get("export-choices", home=build["id"])["types"]
    assert (version["key"], version["paths"][0]["required"]) == ("version", ["step"])


def test_an_export_can_use_paths_people_made(events: Studio, project: dict[str, Any]) -> None:
    load(EVENTS.replace("    made_from: [edit]\n", "    made_from: [edit]\n    fields: [day]\n"))
    for name, file in (("Social", "{name}_{day}_v{version:02}"), ("Cut", "{source.name}")):
        body = {"type": "review", "name": name, "folder": "{project.folder}/SOCIAL", "file": file}
        saved = events.client.put("/api/v2/paths", json=body, headers=events.headers)
        assert saved.status_code == 204, saved.text
    (review,) = events.get("export-choices", home=project["id"])["types"]
    found = [(p["name"], p["required"]) for p in review["paths"]]
    assert found == [(None, []), ("Social", ["day"])], "one that needs a source isn't offered"


def test_browsing_offers_every_type_to_a_viewer(events: Studio, project: dict[str, Any]) -> None:
    make_user("guest", "viewer")
    guest = Studio(events.client, events.headers | login(events.client, "guest"))
    assert [h["name"] for h in guest.get("browse-choices")["homes"]] == ["Retreats"]
    types = guest.get("browse-choices", home=project["id"])["types"]
    assert [t["key"] for t in types] == ["ocf", "graphic", "edit", "review"]
    assert [f["label"] for f in types[0]["fields"]] == ["Day", "Session", "Camera", "Roll"]
    refused = guest.client.get("/api/v2/export-choices", headers=guest.headers)
    assert refused.status_code == 403


def test_a_preview_holds_nothing(events: Studio, project: dict[str, Any]) -> None:
    ask = {"id": str(uuid7()), "type": "review", "belongs_to": project["id"], "name": "Trailer"}
    ask["file_names"] = ["x.mov"]
    path = f"/V/Drive/{project['folder']}/REVIEW/RET_Mens-Retreat_Trailer_v01.mov"
    for _ in range(2):
        assert events.post("reserve-preview", ask).json() == {"paths": [path]}
    assert events.post("reserve", ask).json()["files"][0]["absolute_path"] == path
    assert events.post("reserve-preview", ask).json()["paths"][0].endswith("_v02.mov")
    blank = events.post("reserve-preview", {**ask, "fields": {"day": "1"}})
    assert blank.status_code == 422
