"""Login, lockout, forced password change, logout."""

from fastapi.testclient import TestClient

from tests.conftest import PASSWORD, login, make_user
from wah_server.models import Role

NEW_PASSWORD = "a-brand-new-long-password"


def test_health_is_public_and_reports_schema(client: TestClient) -> None:
    body = client.get("/api/v1/health").json()
    assert body["status"] == "ok"
    assert body["db_ok"] is True
    assert body["schema_revision"]


def test_login_and_me(client: TestClient) -> None:
    make_user("dana", Role.EDITOR)
    me = client.get("/api/v1/me", headers=login(client, "dana")).json()
    assert me["actor"] == "user:dana"
    assert me["role"] == "editor"


def test_wrong_password_is_401_with_error_shape(client: TestClient) -> None:
    make_user("dana")
    response = client.post("/api/v1/auth/login", json={"username": "dana", "password": "nope"})
    assert response.status_code == 401
    error = response.json()["error"]
    assert error["code"] == "invalid_credentials"
    assert error["request_id"] == response.headers["x-request-id"]


def test_ten_failures_lock_the_account(client: TestClient) -> None:
    make_user("dana")
    for _ in range(10):
        client.post("/api/v1/auth/login", json={"username": "dana", "password": "nope"})
    response = client.post("/api/v1/auth/login", json={"username": "dana", "password": PASSWORD})
    assert response.status_code in {423, 429}


def test_missing_token_is_401(client: TestClient) -> None:
    assert client.get("/api/v1/me").status_code == 401


def test_must_change_password_blocks_everything_else(client: TestClient) -> None:
    make_user("newadmin", Role.ADMIN, must_change=True)
    headers = login(client, "newadmin")
    blocked = client.get("/api/v1/admin/users", headers=headers)
    assert blocked.json()["error"]["code"] == "password_change_required"
    change = {"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    assert (
        client.post("/api/v1/auth/change-password", json=change, headers=headers).status_code == 200
    )
    assert client.get("/api/v1/admin/users", headers=headers).status_code == 200


def test_weak_new_password_is_rejected(client: TestClient) -> None:
    make_user("dana")
    headers = login(client, "dana")
    change = {"current_password": PASSWORD, "new_password": "short"}
    response = client.post("/api/v1/auth/change-password", json=change, headers=headers)
    assert response.json()["error"]["code"] == "weak_password"


def test_logout_revokes_the_session(client: TestClient) -> None:
    make_user("dana")
    headers = login(client, "dana")
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/v1/me", headers=headers).status_code == 401


def test_non_admin_cannot_manage_users(client: TestClient) -> None:
    make_user("dana", Role.PRODUCER)
    response = client.get("/api/v1/admin/users", headers=login(client, "dana"))
    assert response.status_code == 403
    assert response.json()["error"]["details"] == {"required": "users.manage"}
