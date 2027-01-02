"""Admin pages for locations (storage roots) and workstation mounts."""

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import make_user
from tests.ui_helpers import post_form, ui_login
from wah_server.db.engine import transaction
from wah_server.models import ADMIN_ROLE, StorageRoot, Workstation


@pytest.fixture
def admin(client: TestClient) -> TestClient:
    make_user("root", ADMIN_ROLE)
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
    added = post_form(admin, page, page, {"label": "Lucid"})
    assert "Added Lucid." in added.text
    edit_page = f"{page}/{_root('lucid').uuid}"
    form = {"label": "Lucid", "description": "", "version": _version_on(admin.get(edit_page).text)}
    assert "Saved." in post_form(admin, edit_page, edit_page, form).text
    version = _version_on(admin.get(edit_page).text)
    archived = post_form(admin, edit_page, f"{edit_page}/archive", {"version": version})
    assert "Archived." in archived.text


def test_set_and_remove_a_mount(admin: TestClient) -> None:
    form = {"hostname": "bay", "display_name": "Bay", "os": "macos"}
    post_form(admin, "/admin/workstations", "/admin/workstations", form)
    post_form(admin, "/admin/storage-roots", "/admin/storage-roots", {"label": "Arc"})
    with transaction(write=False) as db:
        station = db.scalars(select(Workstation)).one()
    page = f"/admin/workstations/{station.uuid}"
    saved = post_form(admin, page, f"{page}/mounts/arc", {"mount_path": "/V/Archive"})
    assert "Saved the arc mount." in saved.text
    assert 'value="/V/Archive"' in saved.text
    removed = post_form(admin, page, f"{page}/mounts/arc", {"mount_path": ""})
    assert 'value="/V/Archive"' not in removed.text
    unknown = post_form(admin, page, f"{page}/mounts/nope", {"mount_path": "/x"})
    assert unknown.status_code == 404
