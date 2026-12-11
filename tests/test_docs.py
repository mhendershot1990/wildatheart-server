"""API docs: open in development, admin-only (HTTP Basic) in production."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from tests.conftest import PASSWORD, make_user
from wah_server.app import create_app
from wah_server.config import get_settings
from wah_server.models import Role


@pytest.fixture
def prod_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("WAH_ENV", "production")
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        yield client


def test_docs_are_open_in_development(client: TestClient) -> None:
    assert client.get("/api/v1/docs").status_code == 200
    assert client.get("/api/v1/openapi.json").status_code == 200


def test_production_docs_ask_the_browser_to_log_in(prod_client: TestClient) -> None:
    response = prod_client.get("/api/v1/docs")
    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Basic")
    assert response.json()["error"]["code"] == "unauthenticated"


def test_production_docs_work_for_an_admin(prod_client: TestClient) -> None:
    make_user("boss", Role.ADMIN)
    assert prod_client.get("/api/v1/docs", auth=("boss", PASSWORD)).status_code == 200
    schema = prod_client.get("/api/v1/openapi.json", auth=("boss", PASSWORD)).json()
    assert "/api/v1/health" in schema["paths"]


@pytest.mark.parametrize(
    ("role", "must_change", "password"),
    [
        (Role.PRODUCER, False, PASSWORD),  # not an admin
        (Role.ADMIN, True, PASSWORD),  # admin who hasn't set their own password yet
        (Role.ADMIN, False, "wrong-password-here"),
    ],
)
def test_production_docs_refuse_everyone_else(
    prod_client: TestClient, role: Role, must_change: bool, password: str
) -> None:
    make_user("someone", role, must_change=must_change)
    response = prod_client.get("/api/v1/docs", auth=("someone", password))
    assert response.status_code == 401
