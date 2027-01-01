"""/api/v2 for a tool that finds files and makes new ones, such as the Resolve plugin."""

from typing import Any
from uuid import uuid7

from fastapi.testclient import TestClient
from sqlalchemy import event

from tests.catalog_helpers import EVENTS, Studio, load, studio
from tests.conftest import login, make_user
from tests.test_catalog_assets import clip
from wah_server.db.engine import get_engine


def test_every_tool_gets_the_same_answer(events: Studio, project: dict[str, Any]) -> None:
    inside = events.get("choices", home=project["id"])
    types = {t["key"]: t for t in inside["types"]}
    assert list(types) == ["ocf", "graphic", "edit", "review"]
    # A copying tool keeps to the plain ones: the files have their names already.
    plain = {key: [p["plain"] for p in t["paths"]] for key, t in types.items()}
    assert plain == {"ocf": [True], "graphic": [True], "edit": [], "review": [False]}
    review = types["review"]
    assert review["location"] == "video_server"
    (standard,) = review["paths"]
    assert standard["folder"] == "{project.folder}/REVIEW"
    assert standard["file"] == "{project.code}_{name}_v{version:02}"
    tokens = {v["token"]: v["plain"] for v in review["variables"]}
    assert list(tokens)[:3] == ["name", "version:02", "project.folder"]
    assert [tokens[t] for t in ("name", "version:02", "project.folder")] == [False, False, True]


def test_another_studio_exports_its_own_types(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    other = studio(client, admin_headers, "episodic-test.yml", "work")
    show = other.add("show", name="Northstar", fields={"code": "NS"})
    steps = other.get("choices", home=show["id"])
    assert steps["homes_label"] == "Episode / Asset"
    build = other.add("build", show["id"], name="Robot", fields={"kind": "prop"})
    (version,) = other.get("choices", home=build["id"])["types"]
    assert version["made_from"] == ["plate", "version"]
    assert (version["key"], version["paths"][0]["required"]) == ("version", ["step"])


def test_an_export_can_use_paths_people_made(events: Studio, project: dict[str, Any]) -> None:
    load(EVENTS.replace("    made_from: [edit]\n", "    made_from: [edit]\n    fields: [day]\n"))
    for name, file in (("Social", "{name}_{day}_v{version:02}"), ("Cut", "{source.name}")):
        body = {"type": "review", "name": name, "folder": "{project.folder}/SOCIAL", "file": file}
        saved = events.client.put("/api/v2/paths", json=body, headers=events.headers)
        assert saved.status_code == 204, saved.text
    *_, review = events.get("choices", home=project["id"])["types"]
    found = [(p["name"], p["required"], p["needs_source"]) for p in review["paths"]]
    assert found == [(None, [], False), ("Social", ["day"], False), ("Cut", [], True)]


def test_a_viewer_sees_it_all_but_cant_write(events: Studio, project: dict[str, Any]) -> None:
    make_user("guest", "viewer")
    guest = Studio(events.client, events.headers | login(events.client, "guest"))
    mine, theirs = (s.get("choices", home=project["id"]) for s in (events, guest))
    assert (mine["can_write"], theirs["can_write"]) == (True, False)
    assert theirs["types"] == mine["types"]
    assert [f["label"] for f in theirs["types"][0]["fields"]] == [
        "Day",
        "Session",
        "Camera",
        "Roll",
    ]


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


PROXIES = EVENTS.replace(
    "  edit:\n    label: Edit",
    "  proxy:\n    label: Proxies\n    belongs_to: [project]\n    made_from: [ocf]\n"
    "  edit:\n    label: Edit",
).replace(
    "  review:\n    location",
    "  proxy:\n    location: video_server\n"
    '    folder: "PROXIES/{parent.folder}/{source.day}/{source.roll}"\n'
    "  review:\n    location",
)


def test_a_proxy_goes_where_its_clip_says(events: Studio, project: dict[str, Any]) -> None:
    load(PROXIES)
    fresh = events.add(
        "project", project["belongs_to"], name="Camp", fields={"category": "01_EVENTS"}
    )
    offered = events.get("choices", home=fresh["id"])["types"]
    proxy = next(t for t in offered if t["key"] == "proxy")
    assert (proxy["made_from"], proxy["paths"][0]["needs_source"]) == (["ocf"], True)
    assert {"token": "source.roll", "label": "Source roll", "plain": False} in proxy["variables"]
    made = clip(fresh["id"], f"{fresh['folder']}/A.braw")
    events.post("assets", made)
    alone = events.reserve("proxy", fresh["id"], "A", "A.mov")
    assert "needs a value for 'source.day'" in alone.json()["error"]["message"]
    linked = events.reserve("proxy", fresh["id"], "A", "A.mov", made_from=[made["id"]]).json()
    assert linked["files"][0]["path"] == f"PROXIES/{fresh['folder']}/01/A002/A.mov"


def test_a_file_can_keep_its_name(events: Studio, project: dict[str, Any]) -> None:
    def ask() -> Any:
        return events.reserve("review", project["id"], "Cut", "My cut.mov", keep_names=True)

    first = ask().json()
    assert first["files"][0]["path"] == f"{project['folder']}/REVIEW/My cut.mov"
    assert first["number"] is None
    assert ask().json()["error"]["code"] == "path_taken"


def test_a_new_path_shows_its_file_name(events: Studio, project: dict[str, Any]) -> None:
    ask = {"type": "review", "belongs_to": project["id"], "name": "Cut"}
    ask |= {"folder": "{project.folder}/SOCIAL", "file": "{name}_v{version:02}"}
    shown = events.post("path-preview", ask).json()
    assert (shown["folder"], shown["file"]) == (f"{project['folder']}/SOCIAL", "Cut_v{version}")


def test_checking_a_path_uses_the_index(events: Studio, project: dict[str, Any]) -> None:
    """Without it every file is read, and with a million of them saving fails."""
    plans: list[str] = []

    def explain(_: Any, cursor: Any, sql: str, params: Any, *__: Any) -> None:
        if sql.startswith("SELECT") and "catalog_files.path_key" in sql.partition("WHERE")[2]:
            rows = cursor.connection.execute(f"EXPLAIN QUERY PLAN {sql}", params)
            plans.extend(row[3] for row in rows if "catalog_files" in row[3])

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", explain)
    try:
        assert events.reserve("review", project["id"], "Cut", "a.mov").status_code == 200
        events.post("assets", clip(project["id"], f"{project['folder']}/A.braw"))
    finally:
        event.remove(engine, "before_cursor_execute", explain)
    assert len(plans) >= 2
    assert all("USING" in plan and "uq_catalog_files_live_path" in plan for plan in plans), plans
