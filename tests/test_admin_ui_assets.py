"""Admin pages of the generic asset system."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.catalog_helpers import EVENTS, Studio, load, studio
from tests.conftest import make_user
from tests.ui_helpers import post_form, ui_login
from wah_server.models import ADMIN_ROLE

PAGE = "/admin/assets"


@pytest.fixture
def admin(events: Studio) -> TestClient:
    assert ui_login(events.client, "admin").status_code == 303
    return events.client


def add(admin: TestClient, page: str, **fields: str) -> Any:
    return post_form(admin, page, PAGE, fields)


def test_add_a_program_then_a_project(admin: TestClient) -> None:
    assert "Add one first" in admin.get(PAGE).text
    program = add(
        admin, f"{PAGE}?type=program", type="program", name="Retreats", **{"field-code": "RET"}
    )
    home = program.headers["location"].rpartition("/")[2]
    form = {"type": "project", "home": home, "name": "Men's Retreat"}
    values = {"field-category": "01_EVENTS", "field-date": "2026-03-14"}
    made = add(admin, PAGE, **form, **values)
    assert made.status_code == 303
    html = admin.get(made.headers["location"]).text
    assert "video_server: 01_EVENTS/RET/2026/2026-03-14_RET_Mens-Retreat" in html

    close = add(admin, PAGE, **{**form, "name": "Mens Retreat"}, **values)
    assert close.status_code == 409
    assert "nearly the same name" in close.text
    assert f'value="{home}" selected' in close.text
    again = add(admin, PAGE, **form, **values, add_anyway="1")
    assert "already has the same code" in again.text


def test_the_first_page_lists_projects(
    admin: TestClient, events: Studio, project: dict[str, Any]
) -> None:
    clip = events.add("ocf", project["id"], name="A001_C001", fields={"day": "01", "roll": "A001"})
    html = admin.get(PAGE).text
    assert "<h1>Projects</h1>" in html
    row = html.partition("<tbody>")[2]
    for text in ("Men&#39;s Retreat</a>", "Retreats", "Mar 14, 2026", '<td class="num">1</td>'):
        assert text in row
    assert clip["name"] not in html
    assert clip["name"] in admin.get(f"{PAGE}/{project['id']}").text


def test_the_first_page_of_another_studio(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    other = studio(client, admin_headers, "episodic-test.yml", "work")
    show = other.add("show", name="Northstar", fields={"code": "NS"})
    ui_login(client, "admin")
    html = client.get(PAGE).text
    assert "<h1>Shows</h1>" in html
    assert "Northstar</a>" in html
    page = f"{PAGE}/{show['id']}"
    episode = {"type": "episode", "home": show["id"], "name": "Pilot", "field-code": "E101"}
    assert add(client, page, **episode).status_code == 303
    assert "Pilot</a>" in client.get(page).text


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
    assert "keeps its earlier folders" in admin.get(page).text
    moved = post_form(admin, page, f"{page}/new-layout", {"version": str(project["version"])})
    assert "keeps its earlier folders" not in moved.text
    place = events.reserve("review", project["id"], "Trailer", "e.mov").json()
    assert "/CUTS/" in place["files"][0]["path"]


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
    make_user("root", ADMIN_ROLE)
    ui_login(client, "root")
    assert "No schema is loaded yet" in client.get(PAGE).text
    assert "No schema is loaded yet" in client.get("/admin/schema").text
    make_user("viewer", "viewer")
    ui_login(client, "viewer")
    assert client.get(PAGE).status_code == 403
