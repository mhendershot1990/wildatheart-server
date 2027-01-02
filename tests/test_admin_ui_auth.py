"""Admin pages: cookie sessions, CSRF, access control and security headers."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import PASSWORD, login, make_user
from tests.ui_helpers import csrf_from, post_form, ui_login
from wah_server.app import create_app
from wah_server.auth.ratelimit import login_limiter
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.models import ADMIN_ROLE, AccessToken, AuditLog, User

PAGES = ["/admin", "/admin/users", "/admin/api-keys", "/admin/workstations", "/admin/audit"]


@pytest.fixture
def prod_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("WAH_ENV", "production")
    get_settings.cache_clear()
    with TestClient(create_app(), base_url="https://testserver") as client:
        yield client


def _user_count() -> int:
    with transaction(write=False) as db:
        return len(list(db.scalars(select(User))))


def test_login_sets_a_strict_http_only_cookie(client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE)
    response = ui_login(client, "admin")
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/assets"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("wah_session=")
    for flag in ("HttpOnly", "SameSite=strict", "Path=/"):
        assert flag.lower() in cookie.lower()
    assert "secure" not in cookie.lower()
    assert client.get("/admin").status_code == 200


def test_cookie_is_secure_in_production(prod_client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE)
    response = ui_login(prod_client, "admin")
    assert response.status_code == 303
    assert "; secure" in response.headers["set-cookie"].lower()


def test_login_is_audited_with_the_user_as_actor(client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE)
    ui_login(client, "admin")
    with transaction(write=False) as db:
        entry = db.scalars(select(AuditLog).where(AuditLog.action == "auth.login")).one()
    assert entry.actor_label == "user:admin"


def test_wrong_password_shows_the_form_again(client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE)
    response = ui_login(client, "admin", "wrong-password-xyz")
    assert response.status_code == 401
    assert "Wrong username or password." in response.text
    assert "wah_session" not in client.cookies
    assert client.get("/admin", follow_redirects=False).headers["location"] == "/admin/login"


def test_lockout_still_applies(client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE)
    for _ in range(10):
        ui_login(client, "admin", "wrong-password-xyz")
    login_limiter.reset()  # the per-IP limit would answer 429 before the lockout check
    response = ui_login(client, "admin")
    assert response.status_code == 423
    assert "Account locked" in response.text


def test_login_is_rate_limited_per_ip(client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE)
    for _ in range(10):
        ui_login(client, "admin", "wrong-password-xyz")
    assert ui_login(client, "admin").status_code == 429


def test_login_without_its_csrf_token_is_refused(client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE)
    client.get("/admin/login")
    form = {"username": "admin", "password": PASSWORD, "csrf_token": "forged"}
    response = client.post("/admin/login", data=form, follow_redirects=False)
    assert response.status_code == 403
    assert "wah_session" not in client.cookies


@pytest.mark.parametrize("page", PAGES)
def test_pages_redirect_to_login_when_signed_out(client: TestClient, page: str) -> None:
    response = client.get(page, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/login"


def test_non_admin_gets_a_403_page(client: TestClient) -> None:
    make_user("ed", "editor")
    ui_login(client, "ed")
    for page in PAGES:
        response = client.get(page)
        assert response.status_code == 403
        assert "text/html" in response.headers["content-type"]
        assert "access" in response.text


def test_must_change_password_redirects_and_blocks_everything(client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE, must_change=True)
    ui_login(client, "admin")
    response = client.get("/admin/users", follow_redirects=False)
    assert response.headers["location"] == "/admin/password"
    token = csrf_from(client.get("/admin/password").text)
    form = {"username": "x1", "display_name": "X", "role": "viewer", "password": PASSWORD + "!"}
    response = client.post("/admin/users", data={**form, "csrf_token": token})
    assert response.url.path == "/admin/password"
    assert _user_count() == 1


def test_changing_the_password_unlocks_the_pages(client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE, must_change=True)
    ui_login(client, "admin")
    new = "a-brand-new-passphrase"
    form = {"current_password": PASSWORD, "new_password": new, "repeat_password": new}
    response = post_form(client, "/admin/password", "/admin/password", form)
    assert response.status_code == 303
    assert client.get("/admin").status_code == 200


def test_password_mismatch_is_shown_inline(client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE, must_change=True)
    ui_login(client, "admin")
    form = {"current_password": PASSWORD, "new_password": "a" * 20, "repeat_password": "b" * 20}
    response = post_form(client, "/admin/password", "/admin/password", form)
    assert response.status_code == 422
    assert "don&#39;t match" in response.text


def test_logout_needs_csrf_then_ends_the_session(client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE)
    ui_login(client, "admin")
    refused = client.post("/admin/logout", data={"csrf_token": "nope"}, follow_redirects=False)
    assert refused.status_code == 403
    assert client.get("/admin").status_code == 200
    response = post_form(client, "/admin", "/admin/logout", {})
    assert response.headers["location"] == "/admin/login"
    with transaction(write=False) as db:
        assert db.scalars(select(AccessToken)).one().revoked_at is not None
    client.cookies.clear()
    assert client.get("/admin", follow_redirects=False).status_code == 303


def test_revoked_session_cookie_sends_you_to_login(client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE)
    ui_login(client, "admin")
    with transaction(write=True) as db:
        db.scalars(select(AccessToken)).one().revoked_at = db.scalars(select(User)).one().created_at
    response = client.get("/admin", follow_redirects=False)
    assert response.headers["location"] == "/admin/login"


def test_an_api_key_is_never_accepted_as_a_cookie(client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE)
    headers = login(client, "admin")
    body = {"name": "m", "kind": "menubar", "scopes": ["admin:read"]}
    key = client.post("/api/v1/admin/api-keys", json=body, headers=headers).json()["key"]
    client.cookies.set("wah_session", key)
    assert client.get("/admin", follow_redirects=False).status_code == 303


def test_pages_send_strict_security_headers(client: TestClient) -> None:
    response = client.get("/admin/login")
    csp = response.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "unsafe-inline" not in csp
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/admin/static/admin.css").status_code == 200


def test_json_api_is_unchanged(client: TestClient) -> None:
    make_user("admin", ADMIN_ROLE)
    ui_login(client, "admin")
    response = client.get("/api/v1/admin/users")  # the cookie is not an API credential
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"
    assert "content-security-policy" not in response.headers
    headers = login(client, "admin")
    missing = client.patch("/api/v1/admin/users/nope", json={}, headers=headers)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
