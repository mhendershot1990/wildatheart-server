"""Sessions and API keys share a table; neither may ever pass as the other (dev-docs/05)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from tests.conftest import PASSWORD, login
from wah_server.auth.tokens import sha256_hex
from wah_server.db.engine import transaction
from wah_server.db.types import utcnow
from wah_server.models import AccessToken, TokenKind, User

H = dict[str, str]
KEYS = "/api/v1/admin/api-keys"
SESSIONS = select(AccessToken).where(AccessToken.kind == TokenKind.SESSION)


@pytest.fixture
def key(client: TestClient, admin_headers: H) -> dict:
    body = {"name": "k", "kind": "script", "scopes": ["admin:read"]}
    return client.post(KEYS, json=body, headers=admin_headers).json()


def _me(client: TestClient, token: str) -> int:
    return client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code


def test_a_key_row_is_never_a_session(client: TestClient, key: dict) -> None:
    """Even if a key's stored hash matched a bare token, that token can't log in."""
    with transaction(write=True) as db:
        row = db.scalars(select(AccessToken).where(AccessToken.kind == TokenKind.SCRIPT)).one()
        row.token_hash = sha256_hex("bare-token")
        row.expires_at = utcnow().replace(year=2999)
    assert _me(client, "bare-token") == 401
    client.cookies.set("wah_session", "bare-token")
    assert client.get("/admin", follow_redirects=False).status_code == 303


def test_a_session_row_is_never_a_key(client: TestClient, admin_headers: H) -> None:
    """Even if a session's token looked like a key, it can't be used as one."""
    token = "wah_12345678_secret"
    with transaction(write=True) as db:
        db.scalars(SESSIONS).one().token_hash = sha256_hex(token)
    assert _me(client, token) == 401


def test_a_session_cannot_be_given_a_key_prefix(client: TestClient, admin_headers: H) -> None:
    with (
        pytest.raises(IntegrityError, match="only_keys_are_named"),
        transaction(write=True) as db,
    ):
        db.scalars(SESSIONS).one().key_prefix = "12345678"


def test_key_endpoints_ignore_sessions(client: TestClient, admin_headers: H, key: dict) -> None:
    listed = client.get(KEYS, headers=admin_headers).json()
    assert [k["uuid"] for k in listed] == [key["api_key"]["uuid"]]
    with transaction(write=False) as db:
        session_uuid = db.scalars(SESSIONS).one().uuid
    refused = client.post(f"{KEYS}/{session_uuid}/revoke", headers=admin_headers)
    assert refused.status_code == 404
    login_kind = {"name": "k", "kind": "session", "scopes": ["admin:read"]}
    assert client.post(KEYS, json=login_kind, headers=admin_headers).status_code == 422


def test_changing_a_password_keeps_the_users_keys(
    client: TestClient, admin_headers: H, key: dict
) -> None:
    with transaction(write=False) as db:
        username = db.scalars(select(User.username)).one()
    other = login(client, username)
    change = {"current_password": PASSWORD, "new_password": "a-brand-new-long-password"}
    changed = client.post("/api/v1/auth/change-password", json=change, headers=admin_headers)
    assert changed.status_code == 200
    assert client.get("/api/v1/me", headers=other).status_code == 401, "other logins end"
    assert _me(client, key["key"]) == 200
