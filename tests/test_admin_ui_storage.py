"""Admin pages for storage roots and workstation mounts."""

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import make_user
from tests.ui_helpers import post_form, ui_login
from wah_server.db.engine import transaction
from wah_server.models import ProjectField, Role, StorageRoot, Workstation


@pytest.fixture
def admin(client: TestClient) -> TestClient:
    make_user("root", Role.ADMIN)
    assert ui_login(client, "root").status_code == 303
    return client


def _version_on(html: str) -> str:
    match = re.search(r'name="version" value="(\d+)"', html)
    assert match is not None
    return match.group(1)


def _root(key: str) -> StorageRoot:
    with transaction(write=False) as db:
        return db.scalars(select(StorageRoot).where(StorageRoot.key == key)).one()


def test_add_edit_and_archive_a_root(admin: TestClient) -> None:
    page = "/admin/storage-roots"
    assert "primary" in admin.get(page).text
    added = post_form(admin, page, page, {"key": "lucid", "label": "LucidLink"})
    assert "Added lucid." in added.text
    edit_page = f"{page}/{_root('lucid').uuid}"
    form = {"label": "Lucid", "description": "", "version": _version_on(admin.get(edit_page).text)}
    assert "Saved." in post_form(admin, edit_page, edit_page, form).text
    version = _version_on(admin.get(edit_page).text)
    archived = post_form(admin, edit_page, f"{edit_page}/archive", {"version": version})
    assert "Archived." in archived.text
    primary_page = admin.get(f"{page}/{_root('primary').uuid}").text
    assert "Archive primary" not in primary_page


def test_set_and_remove_a_mount(admin: TestClient) -> None:
    form = {"hostname": "bay", "display_name": "Bay", "os": "macos", "nas_mount_path": "/V/N"}
    post_form(admin, "/admin/workstations", "/admin/workstations", form)
    post_form(admin, "/admin/storage-roots", "/admin/storage-roots", {"key": "arc", "label": "A"})
    with transaction(write=False) as db:
        station = db.scalars(select(Workstation)).one()
    page = f"/admin/workstations/{station.uuid}"
    assert 'value="/V/N"' in admin.get(page).text, "the primary mount is shown"
    saved = post_form(admin, page, f"{page}/mounts/arc", {"mount_path": "/V/Archive"})
    assert "Saved the arc mount." in saved.text
    assert 'value="/V/Archive"' in saved.text
    removed = post_form(admin, page, f"{page}/mounts/arc", {"mount_path": ""})
    assert 'value="/V/Archive"' not in removed.text
    unknown = post_form(admin, page, f"{page}/mounts/nope", {"mount_path": "/x"})
    assert unknown.status_code == 404


def test_project_fields_and_options_pages(admin: TestClient) -> None:
    page = "/admin/project-fields"
    form = {"key": "program", "label": "Program", "field_type": "choice", "sort_order": "1"}
    assert "Added program." in post_form(admin, page, page, {**form, "required": "1"}).text
    bad = post_form(admin, page, page, {**form, "key": "day"})
    assert bad.status_code == 422
    with transaction(write=False) as db:
        field = db.scalars(select(ProjectField)).one()
    field_page = f"{page}/{field.uuid}"
    option = {"value": "CAP", "label": "Podcast", "attributes": "category=02_PODCASTS; tag=x"}
    added = post_form(admin, field_page, f"{field_page}/options", option)
    assert "Added CAP." in added.text
    assert "category=02_PODCASTS; tag=x" in added.text
    malformed = post_form(admin, field_page, f"{field_page}/options", {**option, "attributes": "x"})
    assert malformed.status_code == 422
    with transaction(write=False) as db:
        stored = db.scalars(select(ProjectField)).one().options[0]
    assert stored.attributes == {"category": "02_PODCASTS", "tag": "x"}
    action = f"{field_page}/options/{stored.uuid}"
    edit = {"label": "Cap", "sort_order": "2", "attributes": "", "version": str(stored.version)}
    assert "Saved the option." in post_form(admin, field_page, action, edit).text
    archived = post_form(admin, field_page, f"{action}/archive", {"version": "2"})
    assert "Archived the option." in archived.text
    with transaction(write=False) as db:  # its options are part of the field's row
        version = db.scalars(select(ProjectField.version)).one()
    edit_field = {"label": "Show", "sort_order": "3", "version": str(version)}
    assert "Saved." in post_form(admin, field_page, field_page, edit_field).text
    archive = post_form(admin, field_page, f"{field_page}/archive", {"version": str(version + 1)})
    assert "Archived." in archive.text


def test_folder_only_skeleton_profile_from_the_page(admin: TestClient) -> None:
    page = "/admin/path-profiles"
    form = {
        "key": "docs",
        "label": "Documents",
        "asset_type": "",
        "folder_template": "02_OTHER ASSETS/DOCUMENTS",
        "version_padding": "2",
        "app": "any",
        "storage_root": "primary",
        "scope": "project",
        "create_on_project_start": "1",
    }
    added = post_form(admin, page, page, form)
    assert "Added docs." in added.text
    assert "made with every new project" in added.text
    named = post_form(admin, page, page, {**form, "key": "named", "filename_template": "{ext}"})
    assert named.status_code == 422, "file names need an asset type"
