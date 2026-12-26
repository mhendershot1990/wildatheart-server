"""Admin pages for asset types and path templates (producers and admins)."""

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import make_asset_types, make_user
from tests.ui_helpers import post_form, ui_login
from wah_server.db.engine import transaction
from wah_server.models import AssetType, PathTemplate, PathType, Role


@pytest.fixture
def producer(client: TestClient) -> TestClient:
    make_asset_types("final")
    make_user("pat", Role.PRODUCER)
    assert ui_login(client, "pat").status_code == 303
    return client


def _one[T](model: type[T], **where: object) -> T:
    with transaction(write=False) as db:
        return db.scalars(select(model).filter_by(**where)).one()


def _version_on(html: str) -> str:
    match = re.search(r'name="version" value="(\d+)"', html)
    assert match is not None
    return match.group(1)


def test_pages_render_and_list_the_seeded_rows(producer: TestClient) -> None:
    types_page = producer.get("/admin/asset-types")
    assert types_page.status_code == 200
    assert "final" in types_page.text
    templates_page = producer.get("/admin/path-templates")
    assert templates_page.status_code == 200
    assert "Footage/D{day:02}/{camera}/{roll}" in templates_page.text


def test_viewers_are_turned_away(client: TestClient) -> None:
    make_user("vic", Role.VIEWER)
    ui_login(client, "vic")
    assert client.get("/admin/asset-types").status_code == 403
    assert client.get("/admin/path-templates").status_code == 403


def test_add_edit_and_archive_an_asset_type(producer: TestClient) -> None:
    form = {"key": "sfx", "label": "Sound effects", "description": ""}
    added = post_form(producer, "/admin/asset-types", "/admin/asset-types", form)
    assert added.status_code == 200
    assert "Added sfx." in added.text
    sfx = _one(AssetType, key="sfx")
    assert sfx.description is None

    page = f"/admin/asset-types/{sfx.uuid}"
    edit = {
        "label": "SFX",
        "description": "Foley and effects",
        "version": _version_on(producer.get(page).text),
    }
    assert "Saved." in post_form(producer, page, page, edit).text
    archive = post_form(
        producer, page, f"{page}/archive", {"version": _version_on(producer.get(page).text)}
    )
    assert "Archived." in archive.text
    assert _one(AssetType, key="sfx").archived_at is not None


def test_add_and_edit_a_path_template(producer: TestClient) -> None:
    form = {
        "key": "finals",
        "label": "Finals",
        "type": "render",
        "asset_type": "final",
        "storage_root": "primary",
        "folder": "{project_path}/Deliverables/{date}",
        "file_name": "{project_code}_final_v{version:02}.{ext}",
    }
    added = post_form(producer, "/admin/path-templates", "/admin/path-templates", form)
    assert "Added finals." in added.text
    path_template = _one(PathTemplate, key="finals")
    assert path_template.type is PathType.RENDER

    bad = {**form, "key": "broken", "folder": "/abs/{date}"}
    refused = post_form(producer, "/admin/path-templates", "/admin/path-templates", bad)
    assert refused.status_code == 422
    assert "relative" in refused.text

    page = f"/admin/path-templates/{path_template.uuid}"
    edit = {
        "label": "Finals",
        "storage_root": "primary",
        "folder": "{project_path}/Deliverables/Masters",
        "file_name": "",
        "version": _version_on(producer.get(page).text),
    }
    assert "Saved." in post_form(producer, page, page, edit).text
    updated = _one(PathTemplate, key="finals")
    assert updated.folder == "{project_path}/Deliverables/Masters"
    assert updated.file_name is None


def test_choose_what_names_new_project_folders(producer: TestClient) -> None:
    page = "/admin/path-templates"
    form = {"key": "by_code", "label": "By code", "type": "folder", "storage_root": "primary"}
    post_form(producer, page, page, {**form, "folder": "Jobs/{project_code}"})
    edit_page = f"{page}/{_one(PathTemplate, key='by_code').uuid}"
    assert "Archive by_code" in producer.get(edit_page).text

    choice = {"path_template": "by_code", "version": _version_on(producer.get(page).text)}
    chosen = post_form(producer, page, f"{page}/project-folder", choice)
    assert "New project folders are named by by_code." in chosen.text
    assert "Archive by_code" not in producer.get(edit_page).text
    stale = post_form(producer, page, f"{page}/project-folder", choice)
    assert stale.status_code == 409
