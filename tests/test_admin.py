"""Users, API keys, workstations and the audit log, through the admin API."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.catalog_helpers import EVENTS, load
from wah_server.db.engine import transaction

H = dict[str, str]
NEW_USER = {
    "username": "sam",
    "display_name": "Sam",
    "role": "editor",
    "password": "blue-ferry-lantern-42",
}
WORKSTATION = {
    "hostname": "edit-bay-2",
    "display_name": "Edit Bay 2",
    "os": "macos",
    "mounts": {"video_server": "/Volumes/WAH-MEDIA"},
}


def _create_key(client: TestClient, headers: H, **extra: object) -> dict:
    body = {"name": "test key", "kind": "menubar", "scopes": ["admin:read"], **extra}
    response = client.post("/api/v1/admin/api-keys", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture(autouse=True)
def studio_schema() -> None:
    """The roles and the location these tests use."""
    load(EVENTS)


def test_create_user_is_audited(client: TestClient, admin_headers: H) -> None:
    user = client.post("/api/v1/admin/users", json=NEW_USER, headers=admin_headers).json()
    assert user["must_change_password"] is True
    audit = client.get(f"/api/v1/admin/audit?entity_uuid={user['uuid']}", headers=admin_headers)
    entry = audit.json()["items"][0]
    assert entry["action"] == "user.create"
    assert entry["actor_label"] == "user:admin"
    assert "password_hash" not in entry["after_json"]


def test_stale_version_is_409(client: TestClient, admin_headers: H) -> None:
    user = client.post("/api/v1/admin/users", json=NEW_USER, headers=admin_headers).json()
    url = f"/api/v1/admin/users/{user['uuid']}"
    ok = client.patch(
        url, json={"display_name": "Sammy"}, headers={**admin_headers, "If-Match": "1"}
    )
    assert ok.status_code == 200
    stale = client.patch(
        url, json={"display_name": "S"}, headers={**admin_headers, "If-Match": "1"}
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["details"]["current_version"] == 2


def test_cannot_demote_the_last_admin(client: TestClient, admin_headers: H) -> None:
    me = client.get("/api/v1/me", headers=admin_headers).json()
    url = f"/api/v1/admin/users/{me['user_uuid']}"
    response = client.patch(url, json={"role": "viewer"}, headers=admin_headers)
    assert response.json()["error"]["code"] == "last_admin"


def test_api_key_is_shown_once_and_works_within_its_scopes(
    client: TestClient, admin_headers: H
) -> None:
    created = _create_key(client, admin_headers)
    key_headers = {"Authorization": f"Bearer {created['key']}"}
    assert client.get("/api/v1/me", headers=key_headers).json()["scopes"] == ["admin:read"]
    assert client.get("/api/v1/admin/users", headers=key_headers).status_code == 403
    listed = client.get("/api/v1/admin/api-keys", headers=admin_headers).json()
    assert "key" not in listed[0] and "token_hash" not in listed[0]


def test_revoked_key_is_rejected(client: TestClient, admin_headers: H) -> None:
    created = _create_key(client, admin_headers)
    uuid = created["api_key"]["uuid"]
    client.post(f"/api/v1/admin/api-keys/{uuid}/revoke", headers=admin_headers)
    response = client.get("/api/v1/me", headers={"Authorization": f"Bearer {created['key']}"})
    assert response.status_code == 401


def test_bound_key_needs_its_workstation_header(client: TestClient, admin_headers: H) -> None:
    ws = client.post("/api/v1/admin/workstations", json=WORKSTATION, headers=admin_headers).json()
    created = _create_key(client, admin_headers, workstation_uuid=ws["uuid"])
    auth = {"Authorization": f"Bearer {created['key']}"}
    assert client.get("/api/v1/me", headers=auth).status_code == 401
    with_ws = {**auth, "X-WAH-Workstation": ws["uuid"]}
    assert client.get("/api/v1/me", headers=with_ws).status_code == 200


def test_unknown_scope_is_rejected(client: TestClient, admin_headers: H) -> None:
    body = {"name": "k", "kind": "script", "scopes": ["everything"]}
    response = client.post("/api/v1/admin/api-keys", json=body, headers=admin_headers)
    assert response.json()["error"]["code"] == "unknown_scope"


def test_audit_log_is_append_only(client: TestClient, admin_headers: H) -> None:
    client.post("/api/v1/admin/users", json=NEW_USER, headers=admin_headers)
    with pytest.raises(IntegrityError, match="append-only"), transaction(write=True) as db:
        db.execute(text("DELETE FROM audit_log"))
