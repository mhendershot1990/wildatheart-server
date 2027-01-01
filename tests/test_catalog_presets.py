"""Path presets: one list of paths per type, and where a copy goes (dev-docs/17)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.catalog_helpers import EVENTS, Studio, load, studio
from tests.conftest import login, make_user
from tests.test_catalog_assets import clip
from tests.ui_helpers import post_form, ui_login
from wah_server.errors import AppError

FIELDS = {"day": "01", "camera": "A", "roll": "A001"}


def save(on: Studio, name: str, folder: str, **more: Any) -> Any:
    body = {"type": "ocf", "name": name, "folder": folder, **more}
    return on.client.put("/api/v2/paths", json=body, headers=on.headers)


def remove(on: Studio, name: str) -> Any:
    params = {"type": "ocf", "name": name}
    return on.client.delete("/api/v2/paths", params=params, headers=on.headers)


def place(on: Studio, home: str, name: str | None, **fields: str) -> Any:
    ask = {"type": "ocf", "belongs_to": home, "fields": FIELDS | fields, "path_name": name}
    return on.post("place", ask)


def offered(on: Studio, home: str) -> dict[str | None, Any]:
    ocf, *_ = on.get("choices", home=home)["types"]
    return {path["name"]: path for path in ocf["paths"]}


def error(response: Any) -> str:
    return response.json()["error"]["message"]


def test_every_project_can_use_every_path(events: Studio, project: dict[str, Any]) -> None:
    other = events.add(
        "project", project["belongs_to"], name="Camp", fields={"category": "01_EVENTS"}
    )
    assert save(events, "RET Multicam", "{project.folder}/CAMS/{camera}/{roll}").status_code == 204
    assert save(events, "Drone", "{project.folder}/DRONE/{day}/{roll}").status_code == 204
    for home in (project, other):
        assert list(offered(events, home["id"])) == [None, "RET Multicam", "Drone"]
        folder = place(events, home["id"], "drone").json()["folder"]
        assert folder == f"{home['folder']}/DRONE/01/A001"
    assert "no path called 'Nope'" in error(place(events, other["id"], "Nope"))


def test_what_each_path_needs(events: Studio, project: dict[str, Any]) -> None:
    save(events, "Multicam", "{project.folder}/{day}/{camera}/{roll}")
    save(events, "By camera", "{project.folder}/{camera}/{session?}")
    save(events, "Named", "{project.folder}/{name}")
    paths = offered(events, project["id"])
    assert paths[None]["folder"] == "{project.folder}/ORIGINALS/{day}/{session?}/{roll}"
    assert paths["Multicam"]["required"] == ["day", "camera", "roll"]
    assert [paths[name]["shared"] for name in ("Multicam", "By camera")] == [False, True]
    assert (paths["Multicam"]["plain"], paths["Named"]["plain"]) == (True, False)
    refused = place(events, project["id"], "Multicam", camera="")
    assert "needs a value for 'camera'" in error(refused)


def test_a_path_can_be_outside_the_project(events: Studio, project: dict[str, Any]) -> None:
    save(events, "Together", "MULTICAM/{project.code}/{roll}")
    folder = place(events, project["id"], "Together").json()["folder"]
    assert folder == "MULTICAM/RET_Mens-Retreat/A001"


@pytest.mark.parametrize(
    ("folder", "more", "message"),
    [
        ("VIDEO/{dya}", {}, "{dya} isn't one of its fields"),
        ("../Other/{roll}", {}, "isn't a usable folder"),
        ("/Volumes/NAS", {}, "isn't a usable folder"),
        ("{program.date}", {}, "{program.date} doesn't exist on program"),
        ("X", {"type": "nothing"}, "no type 'nothing'"),
        ("X", {"type": "sidecar"}, "can only use the standard path"),
        ("X", {"file": "a/b"}, "can't have a /"),
        ("X", {"name": "standard"}, "Choose another name"),
    ],
)
def test_a_path_that_cant_work_is_refused(
    events: Studio, project: dict[str, Any], folder: str, more: dict[str, str], message: str
) -> None:
    body = {"name": "New", **more}
    refused = save(events, body.pop("name"), folder, **body)
    assert refused.status_code == 422
    assert message in error(refused)
    assert list(offered(events, project["id"])) == [None]


def test_a_value_cant_lead_out_of_the_folder(events: Studio, project: dict[str, Any]) -> None:
    save(events, "By camera", "{project.folder}/{camera}/{roll}")
    assert place(events, project["id"], "By camera", camera="..").status_code == 422


def test_changing_or_removing_one_leaves_what_is_recorded(
    events: Studio, project: dict[str, Any]
) -> None:
    save(events, "Multicam", "{project.folder}/OLD/{roll}")
    folder = place(events, project["id"], "Multicam").json()["folder"]
    message = clip(project["id"], f"{folder}/A.braw", fields=FIELDS, path_name="Multicam")
    first = events.post("assets", message).json()
    assert (first["path_name"], first["files"][0]["outside_layout"]) == ("Multicam", False)

    new = "{project.folder}/NEW/{roll}"
    assert save(events, "multicam", new).status_code == 409
    assert save(events, "Many cameras", new, replaces="Multicam").status_code == 204
    assert list(offered(events, project["id"])) == [None, "Many cameras"]
    assert events.get(f"assets/{first['id']}")["files"] == first["files"]
    renamed = events.patch(first, fields={"camera": "B"})
    assert renamed.json()["folder"] == folder

    late = clip(project["id"], f"{folder}/B.braw", fields=FIELDS, path_name="Multicam")
    saved = events.post("assets", late)
    assert saved.status_code == 201, "the files are there, so they are always recorded"
    assert saved.json()["files"][0]["outside_layout"] is True
    assert remove(events, "Many cameras").status_code == 204
    assert remove(events, "Many cameras").status_code == 404


def test_a_copy_can_go_to_another_location(events: Studio, project: dict[str, Any]) -> None:
    station = events.headers["X-WAH-Workstation"]
    mounts = {"video_server": "/V/Drive", "podcast_storage": "/V/Pod"}
    for key, path in mounts.items():
        url = f"/api/v1/admin/workstations/{station}/mounts/{key}"
        sent = events.client.put(url, json={"mount_path": path}, headers=events.headers)
        assert sent.status_code == 200, sent.text
    choices = events.get("choices", home=project["id"])
    assert choices["types"][0]["location"] == "video_server"
    here = [location["key"] for location in choices["locations"] if location["on_this_mac"]]
    assert here == list(mounts)

    ask = {"type": "ocf", "belongs_to": project["id"], "fields": FIELDS}
    there = events.post("place", {**ask, "location": "podcast_storage"}).json()
    usual = events.post("place", ask).json()
    assert there["folder"] == usual["folder"]
    assert there["absolute_folder"] == f"/V/Pod/{there['folder']}"
    assert "can't go to 'moon'" in error(events.post("place", {**ask, "location": "moon"}))

    message = clip(project["id"], f"{there['folder']}/A.mxf", fields=FIELDS)
    message["location"] = message["files"][0]["location"] = "podcast_storage"
    message["files"].append(
        {**message["files"][0], "path": f"{there['folder']}/A.xml", "sidecar": True}
    )
    saved = events.post("assets", message).json()
    assert (saved["location"], saved["files"][0]["outside_layout"]) == ("podcast_storage", False)
    (sidecar,) = events.get("assets", type="sidecar")["items"]
    assert sidecar["location"] == "podcast_storage"


def test_sidecars_go_with_a_clip_on_its_own_path(events: Studio, project: dict[str, Any]) -> None:
    save(events, "Flat", "{project.folder}/FLAT/{roll}")
    path = f"{project['folder']}/FLAT/A001/C1"
    message = clip(project["id"], f"{path}.mxf", fields=FIELDS, path_name="Flat")
    message["files"].append({**message["files"][0], "path": f"{path}.xml", "sidecar": True})
    events.post("assets", message)
    (sidecar,) = events.get("assets", type="sidecar")["items"]
    assert sidecar["files"][0]["outside_layout"] is False


def test_exports_count_on_across_paths(events: Studio, project: dict[str, Any]) -> None:
    social = {"type": "review", "file": "{program.code}_{name}_{version:03}"}
    save(events, "Social", "{project.folder}/SOCIAL", **social)
    first = events.reserve("review", project["id"], "Trailer", "a.mov").json()
    second = events.reserve("review", project["id"], "Trailer", "a.mov", path_name="Social").json()
    assert first["files"][0]["path"].endswith("REVIEW/RET_Mens-Retreat_Trailer_v01.mov")
    assert second["files"][0]["path"] == f"{project['folder']}/SOCIAL/RET_Trailer_002.mov"


def test_only_an_admin_changes_paths(events: Studio, project: dict[str, Any]) -> None:
    save(events, "Flat", "{project.folder}/{roll}")
    make_user("ed", "editor")
    station = {"X-WAH-Workstation": events.headers["X-WAH-Workstation"]}
    editor = Studio(events.client, login(events.client, "ed") | station)
    for refused in (save(editor, "Mine", "MINE/{roll}"), remove(editor, "Flat")):
        assert refused.status_code == 403
        assert error(refused) == "Only an admin can change the paths."
    assert place(editor, project["id"], "Flat").status_code == 200
    can_edit = [s.get("choices", home=project["id"])["can_edit_paths"] for s in (events, editor)]
    assert can_edit == [True, False]


def test_a_preview_shows_what_is_still_blank(events: Studio, project: dict[str, Any]) -> None:
    ask = {"type": "ocf", "belongs_to": project["id"], "fields": {"day": "01"}}
    pattern = "{project.folder}/{program.code}/{day}/{session?}/{roll}"
    shown = events.post("path-preview", {**ask, "folder": pattern}).json()
    folder = f"{project['folder']}/RET/01/{{roll}}"
    assert shown == {"folder": folder, "file": None, "shared": False}
    wrong = events.post("path-preview", {**ask, "folder": "{dya}"})
    assert "{dya} isn't" in error(wrong)


def test_a_new_path_is_made_of_what_names_folders(events: Studio, project: dict[str, Any]) -> None:
    ocf, *_ = events.get("choices", home=project["id"])["types"]
    tokens = {v["token"]: v["label"] for v in ocf["variables"] if v["plain"]}
    assert list(tokens)[:4] == ["day", "session", "camera", "roll"]
    assert tokens["project.folder"] == "Project folder"
    assert {"project.code", "project.date", "program.name"} <= set(tokens)
    assert "project.published" not in tokens


def test_an_empty_asset_keeps_its_path_when_corrected(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    other = studio(client, admin_headers, "episodic-test.yml", "work")
    show = other.add("show", name="Northstar", fields={"code": "NS"})
    save(other, "Specials", "{show.folder}/SPECIALS/{code}", type="episode")
    special = {"fields": {"code": "E100"}, "path_name": "Specials"}
    made = other.add("episode", show["id"], name="Piolt", **special)
    fixed = other.patch(made, name="Pilot").json()
    assert (fixed["folder"], fixed["path_name"]) == ("NS/SPECIALS/E100", "Specials")
    standard = other.patch(fixed, path_name=None).json()
    assert standard["folder"] == "NS/E100"
    other.add("shot", made["id"], name="Opening", fields={"code": "SH010"})
    assert "already in use" in error(other.patch(standard, path_name="Specials"))


def test_the_schema_cant_drop_what_a_path_uses(events: Studio) -> None:
    save(events, "Multicam", "{project.folder}/{camera}/{roll}")
    with pytest.raises(AppError, match=r"ocf: the path 'Multicam': \{camera\} isn't one"):
        load(EVENTS.replace("fields: [day, session, camera, roll]", "fields: [day, session, roll]"))


def test_paths_in_admin(events: Studio) -> None:
    ui_login(events.client, "admin")
    page = "/admin/paths"

    def send(action: str = "", **typed: str) -> str:
        form = {"type": "ocf", "name": "Multicam", **typed}
        return post_form(events.client, page, f"{page}{action}", form).text

    assert "{project.folder}/ORIGINALS" in events.client.get(page).text
    assert "isn&#39;t one of its fields" in send(folder="{dya}")
    assert "Saved." in send(folder="A/{roll}")
    html = send(folder="B/{roll}", replaces="Multicam", name="Cameras")
    assert "B/{roll}" in html
    assert "A/{roll}" not in html
    assert "Removed." in send("/remove", name="Cameras")
