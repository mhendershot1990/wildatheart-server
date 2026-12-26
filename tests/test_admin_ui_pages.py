"""Admin pages: what an admin sees and does (users, keys, workstations, audit, backups)."""

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import PASSWORD, make_user
from tests.ui_helpers import csrf_from, post_form, ui_login
from wah_server.admin_ui import pages_audit
from wah_server.db.engine import transaction
from wah_server.models import AccessToken, AuditLog, Role, User, Workstation
from wah_server.services import backups

NEW_USER = {
    "username": "dana",
    "display_name": "Dana",
    "email": "",
    "role": "editor",
    "password": "a-long-initial-pass",
}
STATION = {
    "hostname": "edit-01.local",
    "display_name": "Edit 1",
    "os": "macos",
    "primary_mount": "/Volumes/Media",
}
KEY_PATTERN = re.compile(r"wah_[0-9a-f]{8}_[A-Za-z0-9_-]{20,}")


@pytest.fixture
def admin(client: TestClient) -> TestClient:
    make_user("admin", Role.ADMIN)
    assert ui_login(client, "admin").status_code == 303
    return client


def _one[T](model: type[T], **where: object) -> T:
    with transaction(write=False) as db:
        stmt = select(model).filter_by(**where)
        return db.scalars(stmt).one()


def _audit_actors(action: str) -> list[str]:
    """Who did `action`, ignoring the test setup's own system:test entries."""
    with transaction(write=False) as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == action))
        return [row.actor_label for row in rows if row.actor_label != "system:test"]


def _version_on(html: str) -> str:
    match = re.search(r'name="version" value="(\d+)"', html)
    assert match is not None
    return match.group(1)


def _create_station(admin: TestClient) -> Workstation:
    post_form(admin, "/admin/workstations", "/admin/workstations", STATION)
    return _one(Workstation, hostname="edit-01.local")


def test_every_page_renders_for_an_admin(admin: TestClient) -> None:
    station = _create_station(admin)
    user = _one(User, username="admin")
    pages = ["/admin", "/admin/users", "/admin/api-keys", "/admin/workstations", "/admin/audit"]
    pages += [f"/admin/users/{user.uuid}", f"/admin/workstations/{station.uuid}"]
    for page in pages:
        response = admin.get(page)
        assert response.status_code == 200, page
        assert 'action="/admin/logout"' in response.text


def test_create_user_says_they_must_change_the_password(admin: TestClient) -> None:
    response = post_form(admin, "/admin/users", "/admin/users", NEW_USER)
    assert response.status_code == 200
    assert "must change this password" in response.text
    assert _one(User, username="dana").must_change_password
    assert _audit_actors("user.create") == ["user:admin"]


def test_create_user_errors_are_shown_inline(admin: TestClient) -> None:
    response = post_form(admin, "/admin/users", "/admin/users", {**NEW_USER, "username": "A B"})
    assert response.status_code == 422
    assert 'class="message error"' in response.text
    assert 'value="Dana"' in response.text  # the form is refilled


@pytest.mark.parametrize("token", [None, "wrong"])
def test_forms_without_a_valid_csrf_token_change_nothing(
    admin: TestClient, token: str | None
) -> None:
    form = {**NEW_USER, **({"csrf_token": token} if token else {})}
    response = admin.post("/admin/users", data=form)
    assert response.status_code == 403
    assert "form has expired" in response.text
    with transaction(write=False) as db:
        assert db.scalar(select(User).where(User.username == "dana")) is None


def test_edit_user_with_a_stale_version_shows_a_conflict(admin: TestClient) -> None:
    make_user("dana", Role.EDITOR)
    page = f"/admin/users/{_one(User, username='dana').uuid}"
    html = admin.get(page).text
    version = _version_on(html)
    form = {"display_name": "Dana B", "role": "editor", "is_active": "1", "version": version}
    form["csrf_token"] = csrf_from(html)
    assert admin.post(page, data=form).status_code == 200
    stale = admin.post(page, data={**form, "display_name": "Other"})
    assert stale.status_code == 409
    assert "changed by someone else" in stale.text
    assert _one(User, username="dana").display_name == "Dana B"
    assert _audit_actors("user.update") == ["user:admin"]


def test_last_admin_cannot_be_demoted(admin: TestClient) -> None:
    page = f"/admin/users/{_one(User, username='admin').uuid}"
    version = _version_on(admin.get(page).text)
    form = {"display_name": "Admin", "role": "viewer", "is_active": "1", "version": version}
    response = post_form(admin, page, page, form)
    assert response.status_code == 409
    assert "last active admin" in response.text
    assert _one(User, username="admin").role is Role.ADMIN


def test_reset_password_shows_the_temporary_password_once(admin: TestClient) -> None:
    make_user("dana", Role.EDITOR)
    page = f"/admin/users/{_one(User, username='dana').uuid}"
    response = post_form(admin, page, f"{page}/reset-password", {})
    temporary = re.search(r'<p class="secret"><code>([^<]+)</code>', response.text)
    assert temporary is not None
    assert temporary.group(1) not in admin.get(page).text
    assert ui_login(TestClient(admin.app), "dana", temporary.group(1)).status_code == 303


def test_create_key_shows_it_once_then_never(admin: TestClient) -> None:
    form = {"name": "hook", "kind": "copy_agent", "scopes": ["hooks:transfer"]}
    token = csrf_from(admin.get("/admin/api-keys").text)
    response = admin.post("/admin/api-keys", data={**form, "csrf_token": token})
    assert response.status_code == 200
    assert "Copy this key now" in response.text
    full_key = KEY_PATTERN.search(response.text)
    assert full_key is not None
    listing = admin.get("/admin/api-keys").text
    key = _one(AccessToken, name="hook")
    assert full_key.group(0) not in listing
    assert key.token_hash not in listing
    assert key.key_prefix and key.key_prefix in listing
    assert _audit_actors("api_key.create") == ["user:admin"]


def test_key_create_with_workstation_and_expiry(admin: TestClient) -> None:
    station = _create_station(admin)
    form = {
        "name": "worker",
        "kind": "resolve_worker",
        "scopes": ["proxy:work", "projects:read"],
        "workstation_uuid": station.uuid,
        "expires_on": "2030-01-31",
    }
    token = csrf_from(admin.get("/admin/api-keys").text)
    assert admin.post("/admin/api-keys", data={**form, "csrf_token": token}).status_code == 200
    key = _one(AccessToken, name="worker")
    assert key.workstation_id == station.id
    assert key.expires_at is not None and key.expires_at.isoformat() == "2030-01-31T00:00:00+00:00"


def test_key_without_scopes_is_an_inline_error(admin: TestClient) -> None:
    response = post_form(
        admin, "/admin/api-keys", "/admin/api-keys", {"name": "x", "kind": "script"}
    )
    assert response.status_code == 422
    assert 'class="message error"' in response.text


def test_revoke_key_asks_first_then_revokes(admin: TestClient) -> None:
    form = {"name": "old", "kind": "script", "scopes": ["admin:read"]}
    token = csrf_from(admin.get("/admin/api-keys").text)
    full_key = KEY_PATTERN.search(
        admin.post("/admin/api-keys", data={**form, "csrf_token": token}).text
    )
    assert full_key is not None
    key = _one(AccessToken, name="old")
    confirm = f"/admin/api-keys/{key.uuid}/revoke"
    assert "Revoke key" in admin.get(confirm).text
    assert _one(AccessToken, name="old").revoked_at is None  # the GET changed nothing
    response = post_form(admin, confirm, confirm, {})
    assert "Revoked key" in response.text
    assert _one(AccessToken, name="old").revoked_at is not None
    api = admin.get(
        "/api/v1/admin/summary", headers={"Authorization": f"Bearer {full_key.group(0)}"}
    )
    assert api.status_code == 401


def test_workstation_create_and_edit(admin: TestClient) -> None:
    station = _create_station(admin)
    page = f"/admin/workstations/{station.uuid}"
    form = {"display_name": "Edit One", "is_render_node": "1"}
    response = post_form(admin, page, page, {**form, "version": "1"})
    assert "Saved." in response.text
    assert _one(Workstation, uuid=station.uuid).is_render_node
    stale = post_form(admin, page, page, {**form, "version": "1"})
    assert stale.status_code == 409
    assert _audit_actors("workstation.create") == ["user:admin"]


def test_duplicate_hostname_is_an_inline_error(admin: TestClient) -> None:
    _create_station(admin)
    response = post_form(admin, "/admin/workstations", "/admin/workstations", STATION)
    assert response.status_code == 409
    assert "hostname exists" in response.text


def test_unknown_record_is_an_html_404(admin: TestClient) -> None:
    response = admin.get("/admin/users/not-a-real-id")
    assert response.status_code == 404
    assert "text/html" in response.headers["content-type"]


def test_audit_log_filters_and_pages(admin: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pages_audit, "PAGE_SIZE", 3)  # 4 entries: admin + 3
    for name in ("u1", "u2", "u3"):
        post_form(admin, "/admin/users", "/admin/users", {**NEW_USER, "username": name})
    first = admin.get("/admin/audit?entity_type=users&action=user.create")
    assert first.text.count("<td>user.create</td>") == 3
    older = re.search(r'href="(/admin/audit\?[^"]+)">Older', first.text)
    assert older is not None
    second = admin.get(older.group(1).replace("&amp;", "&"))
    assert second.text.count("<td>user.create</td>") == 1
    assert "Older" not in second.text


def test_back_up_now(admin: TestClient) -> None:
    response = post_form(admin, "/admin", "/admin/backups", {})
    assert "Backup started" in response.text
    assert _audit_actors("backup.completed") == ["user:admin"]
    assert "manual" in admin.get("/admin").text  # the new backup is listed


def test_back_up_now_while_one_runs(admin: TestClient) -> None:
    token = csrf_from(admin.get("/admin").text)
    with backups.backup_running:
        response = admin.post("/admin/backups", data={"csrf_token": token})
    assert response.status_code == 200
    assert "already running" in response.text


def test_login_page_password_is_never_echoed(client: TestClient) -> None:
    make_user("admin", Role.ADMIN)
    response = ui_login(client, "admin", "wrong-" + PASSWORD)
    assert PASSWORD not in response.text
