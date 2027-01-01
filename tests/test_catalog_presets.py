"""Path presets: folders people make for what is in a program or project (dev-docs/17)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.catalog_helpers import EVENTS, Studio, load, studio
from tests.conftest import login, make_user
from tests.test_catalog_assets import clip
from tests.ui_helpers import post_form, ui_login
from wah_server.errors import AppError

FIELDS = {"day": "01", "camera": "A", "roll": "A001"}


def save(on: Studio, holder: str, name: str, folder: str, **more: Any) -> Any:
    body = {"type": "ocf", "name": name, "folder": folder, **more}
    return on.client.put(f"/api/v2/assets/{holder}/paths", json=body, headers=on.headers)


def remove(on: Studio, holder: str, name: str) -> Any:
    params = {"type": "ocf", "name": name}
    url = f"/api/v2/assets/{holder}/paths"
    return on.client.delete(url, params=params, headers=on.headers)


def place(on: Studio, home: str, name: str | None, **fields: str) -> Any:
    ask = {"type": "ocf", "belongs_to": home, "fields": FIELDS | fields, "path_name": name}
    return on.post("place", ask)


def offered(on: Studio, home: str) -> dict[str | None, Any]:
    (ocf, _) = on.get("copy-choices", home=home)["types"]
    return {path["name"]: path for path in ocf["paths"]}


def error(response: Any) -> str:
    return response.json()["error"]["message"]


def test_a_project_offers_its_own_and_its_programs(events: Studio, project: dict[str, Any]) -> None:
    program = project["belongs_to"]
    for name in ("Multicam", "Interviews", "Drone"):
        assert save(events, project["id"], name, f"{name}/{{day}}/{{roll}}").status_code == 204
    save(events, program, "Long days", "DAYS/{day}/{roll}")
    save(events, program, "drone", "PROGRAM DRONE/{roll}")
    other = events.add("project", program, name="Camp", fields={"category": "01_EVENTS"})

    assert list(offered(events, project["id"])) == [
        *(None, "Multicam", "Interviews", "Drone"),
        "Long days",
    ], "of two with the same name, the closest counts"
    assert list(offered(events, other["id"])) == [None, "Long days", "drone"]
    assert place(events, project["id"], "drone").json()["folder"].endswith("/Drone/01/A001")
    assert "no path called 'Multicam'" in error(place(events, other["id"], "Multicam"))


def test_what_each_path_needs(events: Studio, project: dict[str, Any]) -> None:
    save(events, project["id"], "Multicam", "VIDEO/{day}/{camera}/{roll}")
    save(events, project["id"], "By camera", "VIDEO/{camera}/{session?}")
    save(events, project["id"], "Named", "VIDEO/{name}")
    paths = offered(events, project["id"])
    assert paths["Multicam"]["required"] == ["day", "camera", "roll"]
    assert [paths[name]["shared"] for name in ("Multicam", "By camera")] == [False, True]
    assert "Named" not in paths, "a copy asks for its folder before there are names"
    refused = place(events, project["id"], "Multicam", camera="")
    assert "needs a value for 'camera'" in error(refused)


@pytest.mark.parametrize(
    ("folder", "more", "message"),
    [
        ("VIDEO/{dya}", {}, "{dya} isn't one of its fields"),
        ("../Other/{roll}", {}, "isn't a usable folder"),
        ("/Volumes/NAS", {}, "isn't a usable folder"),
        ("{program.folder}/X", {}, "leave out"),
        ("{program.date}", {}, "{program.date} doesn't exist on program"),
        ("X", {"type": "program"}, "no 'program' in a Project"),
        ("X", {"type": "sidecar"}, "can only use the standard path"),
        ("X", {"file": "a/b"}, "can't have a /"),
        ("X", {"name": "standard"}, "Choose another name"),
    ],
)
def test_a_path_that_cant_work_is_refused(
    events: Studio, project: dict[str, Any], folder: str, more: dict[str, str], message: str
) -> None:
    body = {"name": "New", **more}
    refused = save(events, project["id"], body.pop("name"), folder, **body)
    assert refused.status_code == 422
    assert message in error(refused)
    assert list(offered(events, project["id"])) == [None]


def test_a_value_cant_lead_out_of_the_home(events: Studio, project: dict[str, Any]) -> None:
    save(events, project["id"], "By camera", "{camera}/{roll}")
    assert place(events, project["id"], "By camera", camera="..").status_code == 422


def test_changing_or_removing_one_leaves_what_is_recorded(
    events: Studio, project: dict[str, Any]
) -> None:
    save(events, project["id"], "Multicam", "OLD/{roll}")
    folder = place(events, project["id"], "Multicam").json()["folder"]
    message = clip(project["id"], f"{folder}/A.braw", fields=FIELDS, path_name="Multicam")
    first = events.post("assets", message).json()
    assert (first["path_name"], first["files"][0]["outside_layout"]) == ("Multicam", False)

    assert save(events, project["id"], "multicam", "NEW/{roll}").status_code == 409
    changed = save(events, project["id"], "Many cameras", "NEW/{roll}", replaces="Multicam")
    assert changed.status_code == 204
    assert list(offered(events, project["id"])) == [None, "Many cameras"]
    assert events.get(f"assets/{first['id']}")["files"] == first["files"]
    renamed = events.patch(first, fields={"camera": "B"})
    assert renamed.json()["folder"] == folder

    late = clip(project["id"], f"{folder}/B.braw", fields=FIELDS, path_name="Multicam")
    saved = events.post("assets", late)
    assert saved.status_code == 201, "the files are there, so they are always recorded"
    assert saved.json()["files"][0]["outside_layout"] is True
    assert remove(events, project["id"], "Many cameras").status_code == 204
    assert remove(events, project["id"], "Many cameras").status_code == 404


def test_sidecars_go_with_a_clip_on_its_own_path(events: Studio, project: dict[str, Any]) -> None:
    save(events, project["id"], "Flat", "FLAT/{roll}")
    path = f"{project['folder']}/FLAT/A001/C1"
    message = clip(project["id"], f"{path}.mxf", fields=FIELDS, path_name="Flat")
    message["files"].append({**message["files"][0], "path": f"{path}.xml", "sidecar": True})
    events.post("assets", message)
    (sidecar,) = events.get("assets", type="sidecar")["items"]
    assert sidecar["files"][0]["outside_layout"] is False


def test_exports_count_on_across_paths(events: Studio, project: dict[str, Any]) -> None:
    social = {"type": "review", "file": "{program.code}_{name}_{version:03}"}
    save(events, project["id"], "Social", "SOCIAL", **social)
    first = events.reserve("review", project["id"], "Trailer", "a.mov").json()
    second = events.reserve("review", project["id"], "Trailer", "a.mov", path_name="Social").json()
    assert first["files"][0]["path"].endswith("REVIEW/RET_Mens-Retreat_Trailer_v01.mov")
    assert second["files"][0]["path"] == f"{project['folder']}/SOCIAL/RET_Trailer_002.mov"


def test_only_who_may_add_a_program_changes_its_paths(
    events: Studio, project: dict[str, Any]
) -> None:
    make_user("ed", "editor")
    station = {"X-WAH-Workstation": events.headers["X-WAH-Workstation"]}
    editor = Studio(events.client, login(events.client, "ed") | station)
    assert save(editor, project["id"], "Mine", "MINE/{roll}").status_code == 204
    refused = save(editor, project["belongs_to"], "Mine", "MINE/{roll}")
    assert (refused.status_code, error(refused)) == (
        403,
        "Only admin can change the paths of a Program.",
    )
    choices = editor.get("copy-choices", home=project["id"])
    assert [place["label"] for place in choices["save_on"]] == ["Project"]


def test_a_preview_shows_what_is_still_blank(events: Studio, project: dict[str, Any]) -> None:
    ask = {"type": "ocf", "belongs_to": project["id"], "fields": {"day": "01"}}
    pattern = "{program.code}/{day}/{session?}/{roll}"
    shown = events.post("path-preview", {**ask, "folder": pattern}).json()
    assert shown == {"folder": f"{project['folder']}/RET/01/{{roll}}", "shared": False}
    wrong = events.post("path-preview", {**ask, "folder": "{dya}"})
    assert "{dya} isn't" in error(wrong)
    tokens = [
        v["token"] for v in events.get("copy-choices", home=project["id"])["types"][0]["variables"]
    ]
    assert {"day", "program.code", "project.date"} <= set(tokens)


def test_an_empty_asset_keeps_its_path_when_corrected(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    other = studio(client, admin_headers, "episodic-test.yml", "work")
    show = other.add("show", name="Northstar", fields={"code": "NS"})
    save(other, show["id"], "Specials", "SPECIALS/{code}", type="episode")
    special = {"fields": {"code": "E100"}, "path_name": "Specials"}
    made = other.add("episode", show["id"], name="Piolt", **special)
    fixed = other.patch(made, name="Pilot").json()
    assert (fixed["folder"], fixed["path_name"]) == ("NS/SPECIALS/E100", "Specials")
    standard = other.patch(fixed, path_name=None).json()
    assert standard["folder"] == "NS/E100"
    other.add("shot", made["id"], name="Opening", fields={"code": "SH010"})
    assert "already in use" in error(other.patch(standard, path_name="Specials"))


def test_the_schema_cant_drop_what_a_path_uses(events: Studio, project: dict[str, Any]) -> None:
    save(events, project["id"], "Multicam", "{camera}/{roll}")
    with pytest.raises(AppError, match=r"'Multicam' of 'Men's Retreat': \{camera\} isn't one"):
        load(EVENTS.replace("fields: [day, session, camera, roll]", "fields: [day, session, roll]"))


def test_paths_in_admin(events: Studio, project: dict[str, Any]) -> None:
    ui_login(events.client, "admin")
    page = f"/admin/assets/{project['id']}"

    def send(action: str = "", **typed: str) -> str:
        form = {"type": "ocf", "name": "Multicam", **typed}
        return post_form(events.client, page, f"{page}/paths{action}", form).text

    assert "isn&#39;t one of its fields" in send(folder="{dya}")
    assert "Saved." in send(folder="A/{roll}")
    html = send(folder="B/{roll}", replaces="Multicam", name="Cameras")
    assert "B/{roll}" in html
    assert "A/{roll}" not in html
    assert "Removed." in send("/remove", name="Cameras")
