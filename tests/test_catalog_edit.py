"""Correcting assets, links, close matches, and settling files."""

from datetime import date
from typing import Any
from uuid import uuid7

import pytest

from tests.catalog_helpers import EVENTS, Studio, load, studio
from wah_server.auth.principal import Actor
from wah_server.db.engine import transaction
from wah_server.services.catalog import files, patterns

ACTOR = Actor.system("test")


def file_at(path: str) -> list[dict[str, Any]]:
    return [{"location": "video_server", "path": path, "size": 1}]


def test_renaming_a_project_later_keeps_its_date_and_folder(
    events: Studio, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    class Later(date):
        @classmethod
        def today(cls) -> date:
            return date(2030, 1, 8)

    made = events.add(
        "project", project["belongs_to"], name="Camp", fields={"category": "01_EVENTS"}
    )
    monkeypatch.setattr(patterns, "date", Later)
    renamed = events.patch(made, name="Summer Camp").json()
    assert renamed["name"] == "Summer Camp"
    assert (renamed["fields"], renamed["folder"]) == (made["fields"], made["folder"])

    # Nothing is in it yet, so its code can still change, and its folder follows.
    recoded = events.patch(renamed, fields={"code": "RET_Camp-Summer"}).json()
    assert recoded["folder"].endswith("_RET_Camp-Summer")
    events.add("ocf", made["id"], name="A", files=file_at(f"{recoded['folder']}/A.braw"))
    locked = events.patch(recoded, fields={"code": "RET_Other"})
    assert locked.json()["error"]["code"] == "field_locked"
    assert events.patch(recoded, name="Camp 2").json()["folder"] == recoded["folder"]


def test_an_edit_from_an_old_copy_is_refused(events: Studio, project: dict[str, Any]) -> None:
    assert events.patch(project, name="One").status_code == 200
    assert events.patch(project, name="Two").json()["error"]["code"] == "stale_version"


def test_links_and_what_cant_be_made_from_itself(client: Any, admin_headers: Any) -> None:

    other = studio(client, admin_headers, "episodic-test.yml", "work")
    show = other.add("show", name="N", fields={"code": "NS"})
    episode = other.add("episode", show["id"], name="Pilot", fields={"code": "E1"})
    shot = other.add("shot", episode["id"], name="S", fields={"code": "S1"})
    first, second = (
        other.reserve("version", shot["id"], "S", "x.exr", fields={"step": step}).json()
        for step in ("anim", "comp")
    )
    linked = other.patch(second, made_from=[first["id"]]).json()
    assert linked["made_from"] == [first["id"]]
    looped = other.patch(first, made_from=[second["id"]])
    assert "can't be made from itself" in looped.json()["error"]["message"]
    assert "something else was made from it" in other.remove(first).text
    assert other.patch(linked, made_from=[]).json()["made_from"] == []


def test_a_thing_is_used_in_many_places(events: Studio, project: dict[str, Any]) -> None:
    load(
        EVENTS.replace(
            "    belongs_to: [project]\n    made_from: [ocf]",
            """\
    belongs_to: [project]
    used_in: [project]
    made_from: [ocf]""",
        )
    )
    edit = events.add("edit", project["id"], name="Cut", used_in=[project["id"]])
    assert edit["used_in"] == [project["id"]]
    assert events.get(f"assets/{edit['id']}")["used_in"] == [project["id"]]


def test_only_what_nothing_depends_on_can_be_removed(
    events: Studio, project: dict[str, Any]
) -> None:
    program = events.get(f"assets/{project['belongs_to']}")
    assert "there are things in it" in events.remove(program).text
    assert events.remove(project).status_code == 204
    assert [a["id"] for a in events.get("assets")["items"]] == [program["id"]]
    assert [a["id"] for a in events.get("assets", status="deleted")["items"]] == [project["id"]]
    again = events.add("project", program["id"], name="Men's Retreat", fields=project["fields"])
    assert again["fields"]["code"] == project["fields"]["code"], "its code can be used again"


def test_close_names_are_found(events: Studio, project: dict[str, Any]) -> None:
    def names(name: str) -> list[str]:
        found = events.get(
            "assets/similar", type="project", belongs_to=project["belongs_to"], name=name
        )
        return [asset["name"] for asset in found]

    assert names("mens retreet") == ["Men's Retreat"]
    assert names("Mens Retreat 2") == [], "a different number is a different thing"
    assert names("Family Camp") == []


def test_a_person_settles_a_disputed_and_a_stray_file(
    events: Studio, project: dict[str, Any]
) -> None:
    path = f"{project['folder']}/ORIGINALS/01/A1/A.braw"
    roll = {"day": "01", "roll": "A1"}
    loser = events.add("ocf", project["id"], name="A", fields=roll, files=file_at(path))
    winner = events.add("ocf", project["id"], name="B", fields=roll, files=file_at(path))
    stray = events.add("ocf", project["id"], name="C", files=file_at("Dump/C.braw"))
    with transaction(write=True) as db:
        held, claimed, outside = sorted(files.files_to_check(db), key=lambda f: f.id)
        assert (held.asset.name, claimed.asset.name, outside.asset.name) == ("A", "B", "C")
        files.give_path(db, ACTOR, claimed.id)
        files.accept_outside(db, ACTOR, outside.id)
        assert files.files_to_check(db) == []

    def status(asset: dict[str, Any]) -> str:
        return events.get(f"assets/{asset['id']}")["files"][0]["status"]

    assert (status(loser), status(winner), status(stray)) == ("deleted", "present", "present")
    events.post("assets", {"id": loser["id"], "type": "ocf", "files": file_at(path)})
    assert status(loser) == "deleted", "sending again doesn't undo it"


def test_an_asset_has_exactly_one_home(events: Studio, project: dict[str, Any]) -> None:
    body = {"id": str(uuid7()), "type": "ocf", "name": "A"}
    assert "must belong to" in events.post("assets", body).text
    two = {**body, "belongs_to": [project["id"], project["belongs_to"]]}
    assert events.post("assets", two).status_code == 422
    inside = events.post("assets", {**body, "type": "library", "belongs_to": project["id"]})
    assert inside.status_code == 422, "a library belongs to nothing"
