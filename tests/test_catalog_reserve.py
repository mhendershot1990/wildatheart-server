"""Asking for a path before writing: numbers, what is refused, and giving it back."""

from typing import Any
from uuid import uuid7

import pytest

from tests.catalog_helpers import EVENTS, Studio, load, studio
from tests.conftest import login, make_user

GRAPHICS = EVENTS.replace(
    "counters:\n",
    """  graphic:
    label: Graphics
    belongs_to: [project]

counters:
""",
).replace(
    "  review:\n    location",
    """  graphic:
    location: parent
    folder: "{parent.folder}/GRAPHICS"
  review:
    location""",
)


def report(asset: dict[str, Any]) -> dict[str, Any]:
    """What a tool sends once it has written the files it reserved."""
    files = [{"location": f["location"], "path": f["path"], "size": 9} for f in asset["files"]]
    return {"id": asset["id"], "type": asset["type"], "files": files}


def test_versions_count_up_and_are_never_used_twice(
    events: Studio, project: dict[str, Any]
) -> None:
    first = events.reserve("review", project["id"], "Trailer", "export.mov").json()
    path = f"{project['folder']}/REVIEW/RET_Mens-Retreat_Trailer_v01.mov"
    assert first["files"][0]["absolute_path"] == f"/V/Drive/{path}"
    assert (first["status"], first["number"]) == ("reserved", 1)
    assert events.get("assets", type="review")["items"] == [], "not there until it is written"

    # The drives can't tell Trailer from trailer, so both count together.
    second = events.reserve("review", project["id"], "trailer", "export.mov").json()
    assert second["files"][0]["path"].endswith("_trailer_v02.mov")

    assert events.remove(second).status_code == 204  # the export failed
    third = events.reserve("review", project["id"], "Trailer", "export.mov").json()
    assert third["number"] == 3
    assert events.reserve("review", project["id"], "Teaser", "e.mov").json()["number"] == 1

    written = events.post("assets", report(first)).json()
    assert (written["status"], written["files"][0]["status"]) == ("active", "present")
    assert [a["number"] for a in events.get("assets", type="review")["items"]] == [1]


def test_a_number_whose_file_already_exists_is_skipped(
    events: Studio, project: dict[str, Any]
) -> None:
    old = f"{project['folder']}/REVIEW/ret_mens-retreat_trailer_V01.mov"
    file = {"location": "video_server", "path": old, "size": 1}
    events.add("review", project["id"], name="Found", files=[file])
    assert events.reserve("review", project["id"], "Trailer", "e.mov").json()["number"] == 2


def test_two_assets_cant_take_one_path(events: Studio, project: dict[str, Any]) -> None:
    load(GRAPHICS)
    fresh = events.add(
        "project", project["belongs_to"], name="Camp", fields={"category": "01_EVENTS"}
    )
    first = events.reserve("graphic", fresh["id"], "Trailer", "Trailer.png").json()
    refused = events.reserve("graphic", fresh["id"], "trailer", "trailer.png")
    assert refused.json()["error"]["code"] == "path_taken"
    events.remove(first)
    assert events.reserve("graphic", fresh["id"], "trailer", "trailer.png").status_code == 200

    # A file that is really there is still recorded, beside the reservation.
    stray = {"location": "video_server", "path": first["files"][0]["path"], "size": 1}
    found = events.add("graphic", fresh["id"], name="Found", files=[stray])
    assert found["files"][0]["status"] == "disputed"


def test_asking_again_gives_the_same_path(events: Studio, project: dict[str, Any]) -> None:
    first = events.reserve("review", project["id"], "Trailer", "e.mov").json()
    again = events.reserve("review", project["id"], "Trailer", "e.mov", id=first["id"]).json()
    assert (again["number"], again["files"]) == (1, first["files"])
    events.remove(first)
    released = events.reserve("review", project["id"], "Trailer", "e.mov", id=first["id"])
    assert released.json()["error"]["code"] == "released"
    # Written anyway: the file exists, so it is recorded.
    assert events.post("assets", report(first)).json()["files"][0]["status"] == "present"


@pytest.mark.parametrize(
    ("type_key", "files", "message"),
    [
        ("review", ["a.mov", "b.mov"], "the same name"),
        ("review", ["export"], "needs an ending"),
        ("ocf", ["../A.braw"], "usable file name"),
        ("edit", ["cut.drp"], "no folder of its own"),
    ],
)
def test_what_cant_be_reserved_says_why(
    events: Studio, project: dict[str, Any], type_key: str, files: list[str], message: str
) -> None:
    fields = {"day": "01", "roll": "A1"} if type_key == "ocf" else {}
    response = events.reserve(type_key, project["id"], "Cut", *files, fields=fields)
    assert response.status_code == 422
    assert message in response.json()["error"]["message"]


def test_another_studios_versions_and_roles(client: Any, admin_headers: dict[str, str]) -> None:
    other = studio(client, admin_headers, "episodic-test.yml", "work")
    show = other.add("show", name="Northstar", fields={"code": "NS"})
    episode = other.add("episode", show["id"], name="Pilot", fields={"code": "E101"})
    make_user("artist", "artist")
    artist = Studio(client, other.headers | login(client, "artist"))
    body = {"type": "shot", "name": "Opening", "fields": {"code": "SH010"}}
    refused = artist.post("assets", {"id": str(uuid7()), "belongs_to": episode["id"], **body})
    assert refused.status_code == 403
    assert "Only coordinator" in refused.json()["error"]["message"]

    shot = other.add("shot", episode["id"], name="Opening", fields={"code": "SH010"})
    comp = {"fields": {"step": "comp"}}
    paths = [
        artist.reserve("version", shot["id"], name, "x.exr", **comp).json()["files"][0]["path"]
        for name in ("SH010", "SH010")
    ]
    folder = "NS/E101/SH010/versions/comp"
    assert paths == [f"{folder}/v00{n}/SH010_comp_v00{n}.exr" for n in (1, 2)]
    assert (
        "needs a value for 'step'" in artist.reserve("version", shot["id"], "SH010", "x.exr").text
    )
