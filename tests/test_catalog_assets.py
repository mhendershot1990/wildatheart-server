"""/api/v2: recording assets and asking where files go, for two different studios."""

from pathlib import Path
from typing import Any
from uuid import uuid7

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.test_catalog_schema import SCHEMAS, load
from wah_server.models import Role


class Studio:
    """A signed-in Mac that has the studio's drives."""

    def __init__(self, client: TestClient, headers: dict[str, str]) -> None:
        self.client, self.headers = client, headers

    def post(self, path: str, body: dict[str, Any]) -> Any:
        return self.client.post(f"/api/v2/{path}", json=body, headers=self.headers)

    def add(self, type_key: str, home: str | None = None, **body: Any) -> dict[str, Any]:
        response = self.post(
            "assets", {"id": str(uuid7()), "type": type_key, "belongs_to": home, **body}
        )
        assert response.status_code == 201, response.text
        return response.json()


def studio(client: TestClient, headers: dict[str, str], schema: str, drive: str) -> Studio:
    load((SCHEMAS / schema).read_text(encoding="utf-8"))
    body = {"hostname": "mac", "display_name": "Mac", "os": "macos", "mounts": {drive: "/V/Drive"}}
    station = client.post("/api/v1/admin/workstations", json=body, headers=headers)
    assert station.status_code == 201, station.text
    return Studio(client, headers | {"X-WAH-Workstation": station.json()["uuid"]})


@pytest.fixture
def events(client: TestClient, admin_headers: dict[str, str]) -> Studio:
    return studio(client, admin_headers, "events-studio.yml", "video_server")


@pytest.fixture
def project(events: Studio) -> dict[str, Any]:
    program = events.add("program", name="Retreats", fields={"code": "RET"})
    fields = {"category": "01_EVENTS", "date": "2026-03-14"}
    return events.add("project", program["id"], name="Men's Retreat", fields=fields)


ROLL = {"day": "01", "session": "S01", "roll": "A002"}


def clip(home: str, path: str, **extra: Any) -> dict[str, Any]:
    file = {"location": "video_server", "path": path, "size": 5, "checksum": "xxh64:aa"}
    return {
        "id": str(uuid7()),
        "type": "ocf",
        "belongs_to": home,
        "name": Path(path).stem,
        "files": [file],
        "fields": ROLL,
        "metadata": {"fps": 23.976},
        **extra,
    }


def test_a_clip_goes_in_its_projects_folder(events: Studio, project: dict[str, Any]) -> None:
    folder = "01_EVENTS/RET/2026/2026-03-14_RET_Mens-Retreat"
    assert (project["name"], project["folder"]) == ("Men's Retreat", folder)

    place = events.post(
        "place", {"type": "ocf", "belongs_to": project["id"], "fields": ROLL}
    ).json()
    roll = f"{folder}/ORIGINALS/01/S01/A002"
    assert place == {
        "location": "video_server",
        "folder": roll,
        "absolute_folder": f"/V/Drive/{roll}",
    }

    message = clip(project["id"], f"{roll}/A002_C001.braw")
    assert events.post("assets", message).status_code == 201
    listed = events.client.get(
        "/api/v2/assets",
        params={"type": "ocf", "belongs_to": project["id"]},
        headers=events.headers,
    ).json()["items"]
    assert [a["name"] for a in listed] == ["A002_C001"]
    assert listed[0]["metadata"] == {"fps": 23.976}
    file = listed[0]["files"][0]
    assert file["absolute_path"] == f"/V/Drive/{roll}/A002_C001.braw"
    assert (file["status"], file["outside_layout"]) == ("present", False)


def test_sending_again_adds_nothing_and_keeps_the_servers_fields(
    events: Studio, project: dict[str, Any]
) -> None:
    message = clip(project["id"], f"{project['folder']}/A.braw")
    events.post("assets", message)
    again = {**message, "name": "Other", "fields": {"day": "02"}, "metadata": {"fps": 25}}
    response = events.post("assets", again)
    assert response.status_code == 200
    saved = response.json()
    assert (saved["name"], saved["fields"], saved["metadata"]) == ("A", ROLL, {"fps": 25})
    assert len(saved["files"]) == 1


def test_a_file_that_exists_is_recorded_and_flagged(
    events: Studio, project: dict[str, Any]
) -> None:
    events.post("assets", clip(project["id"], f"{project['folder']}/Trailer.braw"))
    second = events.post("assets", clip(project["id"], f"{project['folder']}/trailer.braw"))
    assert second.json()["files"][0]["status"] == "disputed"
    stray = events.post("assets", clip(project["id"], "Desktop dump/B.braw", fields={}))
    assert stray.status_code == 201
    assert stray.json()["files"][0]["outside_layout"] is True


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"type": "clip"}, "no type 'clip'"),
        ({"belongs_to": None}, "must belong to"),
        ({"belongs_to": str(uuid7())}, "doesn't have"),
        ({"fields": {"rol": "A001"}}, "no field 'rol'"),
        ({"files": [], "fields": {"day": "01"}}, "needs a value for 'roll'"),
        ({"files": [], "fields": {**ROLL, "roll": "A/1"}}, "because of the /"),
        ({"files": [], "fields": {**ROLL, "roll": ".."}}, "usable folder"),
    ],
)
def test_what_cant_be_recorded_says_why(
    events: Studio, project: dict[str, Any], change: dict[str, Any], message: str
) -> None:
    response = events.post("assets", {**clip(project["id"], "A.braw"), **change})
    assert response.status_code == 422
    assert message in response.json()["error"]["message"]


def test_a_clip_cant_belong_to_a_program(events: Studio, project: dict[str, Any]) -> None:
    response = events.post("assets", clip(project["belongs_to"], "A.braw"))
    assert response.status_code == 422


def test_a_code_is_used_once(events: Studio, project: dict[str, Any]) -> None:
    body = {"id": str(uuid7()), "type": "program", "name": "Copy", "fields": {"code": "ret"}}
    response = events.post("assets", body)
    assert response.json()["error"]["code"] == "not_unique"


def test_a_drive_this_mac_doesnt_have_is_refused(events: Studio, project: dict[str, Any]) -> None:
    fields = {"category": "02_PODCASTS"}
    podcast = events.add("project", project["belongs_to"], name="E134", fields=fields)
    response = events.post("place", {"type": "ocf", "belongs_to": podcast["id"], "fields": ROLL})
    assert response.json()["error"]["code"] == "root_not_mounted"


def test_a_viewer_only_reads(events: Studio) -> None:
    make_user("viewer", Role.VIEWER)
    headers = login(events.client, "viewer")
    assert events.client.get("/api/v2/assets", headers=headers).status_code == 200
    body = {"id": str(uuid7()), "type": "library", "name": "Logos"}
    assert events.client.post("/api/v2/assets", json=body, headers=headers).status_code == 403


def test_a_studio_with_shows_and_shots(client: TestClient, admin_headers: dict[str, str]) -> None:
    other = studio(client, admin_headers, "episodic-test.yml", "work")
    show = other.add("show", name="Northstar", fields={"code": "NORTHSTAR"})
    episode = other.add("episode", show["id"], name="Pilot", fields={"code": "E101"})
    shot = other.add("shot", episode["id"], name="Opening", fields={"code": "SH010"})
    plate = other.add("plate", shot["id"], name="A_plate")
    assert plate["folder"] == "NORTHSTAR/E101/SH010/plates/A_plate"
