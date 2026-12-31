"""Admin pages of the generic asset system."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.catalog_helpers import EVENTS, Studio, load, studio
from tests.conftest import make_user
from tests.ui_helpers import post_form, ui_login
from wah_server.models import Role

PAGE = "/admin/assets"


@pytest.fixture
def admin(events: Studio) -> TestClient:
    assert ui_login(events.client, "admin").status_code == 303
    return events.client


def add(admin: TestClient, page: str, **fields: str) -> Any:
    return post_form(admin, page, PAGE, fields)


def test_add_a_program_and_a_project_and_see_every_folder(admin: TestClient) -> None:
    programs = f"{PAGE}?type=program"
    program = add(admin, programs, type="program", name="Retreats", **{"field-code": "RET"})
    page = program.headers["location"]
    form = {"type": "project", "home": page.rpartition("/")[2], "name": "Men's Retreat"}
    values = {"field-category": "01_EVENTS", "field-date": "2026-03-14"}
    made = add(admin, PAGE, on_drive_page="1", **form, **values)
    assert made.status_code == 303
    html = admin.get(made.headers["location"]).text
    folder = "01_EVENTS/RET/2026/2026-03-14_RET_Mens-Retreat"
    assert f"<code>{folder}</code>" in html, "the project's folder is the top of the tree"
    assert "<code>ORIGINALS/{day}/{session}/{roll}</code>" in html
    assert "RET_Mens-Retreat_{name}_v{version}" in html

    close = add(admin, page, **{**form, "name": "Mens Retreat"}, **values)
    assert close.status_code == 409
    assert "nearly the same name" in close.text
    again = add(admin, page, **form, **values, add_anyway="1")
    assert "already has the same code" in again.text


def test_the_first_page_looks_like_the_drives(admin: TestClient, project: dict[str, Any]) -> None:
    html = admin.get(PAGE).text
    order = ["Video server", "01_EVENTS", "RET", "2026", "Men&#39;s Retreat</a>", "Podcast storage"]
    places = [html.index(text, html.index("<section")) for text in order]
    assert places == sorted(places)
    assert "Nothing yet." in html[places[-1] :]

    form = {"type": "project", "home": project["belongs_to"], "name": "Mens Retreat"}
    close = add(admin, PAGE, on_drive_page="1", **form)
    assert "nearly the same name" in close.text
    assert f'value="{project["belongs_to"]}" selected' in close.text
    assert "<h1>Folders</h1>" in close.text


def test_the_first_page_of_another_studio(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    other = studio(client, admin_headers, "episodic-test.yml", "work")
    show = other.add("show", name="Northstar", fields={"code": "NS"})
    episode = other.add("episode", show["id"], name="Pilot", fields={"code": "E101"})
    other.add("shot", episode["id"], name="Opening", fields={"code": "SH010"})
    ui_login(client, "admin")
    html = client.get(PAGE).text
    assert "New Shot" in html
    assert "Northstar / Pilot</option>" in html
    assert html.index("Pilot</a>") < html.index("Opening</a>")


def test_correct_and_remove(admin: TestClient, project: dict[str, Any]) -> None:
    page = f"{PAGE}/{project['id']}"
    form = {"name": "Retreat", "field-category": "02_PODCASTS", "version": "1"}
    saved = post_form(admin, page, page, form)
    assert "Saved." in saved.text
    assert "podcast_storage: 02_PODCASTS/RET/" in saved.text
    assert "changed by someone else" in post_form(admin, page, page, form).text
    home = f"{PAGE}/{project['belongs_to']}"
    refused = post_form(admin, home, f"{home}/remove", {"version": "1"})
    assert "there are things in it" in refused.text
    version = {"version": str(int(form["version"]) + 1)}
    assert post_form(admin, page, f"{page}/remove", version).headers["location"] == home
    assert "Retreat</a>" not in admin.get(home).text.partition("<table>")[2]


def test_switch_a_project_to_the_new_layout(
    admin: TestClient, events: Studio, project: dict[str, Any]
) -> None:
    page = f"{PAGE}/{project['id']}"
    load(EVENTS.replace("label: Asset library", "label: Library"))
    assert "keeps its earlier folders" not in admin.get(page).text, "its folders didn't change"
    load(EVENTS.replace('"{parent.folder}/REVIEW"', '"{parent.folder}/CUTS"'))
    assert "<code>REVIEW</code>" in admin.get(page).text
    moved = post_form(admin, page, f"{page}/new-layout", {"version": str(project["version"])})
    assert "<code>CUTS</code>" in moved.text
    assert "keeps its earlier folders" not in moved.text


def test_settle_files(admin: TestClient, events: Studio, project: dict[str, Any]) -> None:
    page = "/admin/files-to-check"
    for name in ("A", "B"):
        file = {"location": "video_server", "path": "Dump/A.braw", "size": 1}
        events.add("ocf", project["id"], name=name, files=[file])
    events.reserve("review", project["id"], "Trailer", "e.mov")
    html = admin.get(page).text
    assert "also claims it" in html
    assert "Trailer_v01.mov" in html
    assert "Settled." in post_form(admin, page, f"{page}/2/give", {}).text
    assert "Settled." in post_form(admin, page, f"{page}/2/accept", {}).text
    assert post_form(admin, page, f"{page}/3/release", {}).text.count("<p>None.</p>") == 3
    assert "already settled" in post_form(admin, page, f"{page}/3/release", {}).text


def test_the_schema_page_shows_what_is_loaded(admin: TestClient) -> None:
    html = admin.get("/admin/schema").text
    assert "{parent.folder}/ORIGINALS/{day}/{session?}/{roll}" in html
    assert '<form method="post" action="/admin/schema' not in html


def test_without_a_schema_and_for_others(client: TestClient) -> None:
    make_user("root", Role.ADMIN)
    make_user("viewer", Role.VIEWER)
    ui_login(client, "root")
    assert "No schema is loaded yet" in client.get(PAGE).text
    assert "No schema is loaded yet" in client.get("/admin/schema").text
    ui_login(client, "viewer")
    assert client.get(PAGE).status_code == 403
