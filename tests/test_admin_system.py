"""GET /admin/summary, GET/POST /admin/backups."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from wah_server.backup import manifest, runner
from wah_server.backup.manifest import BackupRecord
from wah_server.config import get_settings
from wah_server.models import Role
from wah_server.services import backups

H = dict[str, str]


def _key_headers(client: TestClient, admin_headers: H, scopes: list[str]) -> H:
    body = {"name": "menubar", "kind": "menubar", "scopes": scopes}
    created = client.post("/api/v1/admin/api-keys", json=body, headers=admin_headers).json()
    return {"Authorization": f"Bearer {created['key']}"}


def _record(minutes_ago: int) -> BackupRecord:
    created = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    return BackupRecord(
        file=f"2026/12/wah-{minutes_ago}.db.zst",
        sha256="0" * 64,
        bytes=1000 + minutes_ago,
        schema_rev="abc",
        server_version="0.1.0",
        created_at=created.isoformat(),
        kind="hourly",
    )


def _audit_actions(client: TestClient, headers: H) -> list[str]:
    items = client.get("/api/v1/admin/audit?entity_type=backup", headers=headers).json()["items"]
    return [item["action"] for item in items]


def test_summary_for_admin(client: TestClient, admin_headers: H) -> None:
    make_user("dana")
    _key_headers(client, admin_headers, ["admin:read"])
    body = client.get("/api/v1/admin/summary", headers=admin_headers).json()
    assert body["db_ok"] is True
    assert body["schema_revision"] is not None
    assert body["last_backup_at"] is None
    assert (body["active_users"], body["active_api_keys"], body["workstations"]) == (2, 1, 0)


def test_summary_counts_only_unrevoked_unexpired_keys(client: TestClient, admin_headers: H) -> None:
    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    expired = {"name": "old", "kind": "script", "scopes": ["admin:read"], "expires_at": past}
    response = client.post("/api/v1/admin/api-keys", json=expired, headers=admin_headers)
    assert response.status_code == 201
    revoked = client.post(
        "/api/v1/admin/api-keys",
        json={"name": "gone", "kind": "script", "scopes": ["admin:read"]},
        headers=admin_headers,
    ).json()["api_key"]
    client.post(f"/api/v1/admin/api-keys/{revoked['uuid']}/revoke", headers=admin_headers)
    body = client.get("/api/v1/admin/summary", headers=admin_headers).json()
    assert body["active_api_keys"] == 0


def test_summary_with_admin_read_key(client: TestClient, admin_headers: H) -> None:
    headers = _key_headers(client, admin_headers, ["admin:read"])
    response = client.get("/api/v1/admin/summary", headers=headers)
    assert response.status_code == 200
    assert response.json()["active_api_keys"] == 1


def test_summary_forbidden_for_other_roles_and_scopes(client: TestClient, admin_headers: H) -> None:
    make_user("ed", Role.EDITOR)
    editor = login(client, "ed")
    key = _key_headers(client, admin_headers, ["projects:read"])
    for headers in (editor, key):
        assert client.get("/api/v1/admin/summary", headers=headers).status_code == 403
        assert client.get("/api/v1/admin/backups", headers=headers).status_code == 403
    assert client.get("/api/v1/admin/summary").status_code == 401


def test_backups_lists_newest_first_with_limit(client: TestClient, admin_headers: H) -> None:
    for minutes_ago in (90, 30, 60):
        manifest.append_record(get_settings().backup_dir, _record(minutes_ago))
    response = client.get("/api/v1/admin/backups?limit=2", headers=admin_headers)
    assert [b["bytes"] for b in response.json()] == [1030, 1060]


def test_backup_now_runs_in_background_and_is_audited(client: TestClient, admin_headers: H) -> None:
    response = client.post("/api/v1/admin/backups", headers=admin_headers)
    assert response.status_code == 202
    assert len(manifest.read_manifest(get_settings().backup_dir)) == 1
    assert client.get("/api/v1/health").json()["last_backup_ok"] is True
    assert _audit_actions(client, admin_headers) == ["backup.completed", "backup.requested"]
    assert not backups.backup_running.locked()


def test_backup_now_needs_admin_backup_scope(client: TestClient, admin_headers: H) -> None:
    reader = _key_headers(client, admin_headers, ["admin:read"])
    assert client.post("/api/v1/admin/backups", headers=reader).status_code == 403
    writer = _key_headers(client, admin_headers, ["admin:backup"])
    assert client.post("/api/v1/admin/backups", headers=writer).status_code == 202


def test_backup_now_is_409_while_one_runs(client: TestClient, admin_headers: H) -> None:
    with backups.backup_running:
        response = client.post("/api/v1/admin/backups", headers=admin_headers)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "backup_running"
    assert _audit_actions(client, admin_headers) == []


def test_failed_backup_is_audited_and_frees_the_slot(
    client: TestClient, admin_headers: H, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(runner, "run_backup", broken)
    assert client.post("/api/v1/admin/backups", headers=admin_headers).status_code == 202
    assert _audit_actions(client, admin_headers) == ["backup.failed", "backup.requested"]
    assert not backups.backup_running.locked()
