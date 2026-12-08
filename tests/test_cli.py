"""The wah-server CLI: first admin, emergency reset, backup, selfcheck."""

import getpass

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login
from wah_server.cli import main

ADMIN_PASSWORD = "first-admin-password-long"


@pytest.fixture
def typed_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(getpass, "getpass", lambda _prompt="": ADMIN_PASSWORD)


@pytest.mark.usefixtures("typed_password")
def test_create_admin_then_forced_password_change(client: TestClient) -> None:
    assert main(["create-admin", "--username", "marshall"]) == 0
    response = client.post(
        "/api/v1/auth/login", json={"username": "marshall", "password": ADMIN_PASSWORD}
    )
    assert response.json()["must_change_password"] is True


def test_create_admin_refuses_the_wrong_os_user(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("WAH_SERVICE_USER", "_wahdb")
    from wah_server.config import get_settings

    get_settings.cache_clear()
    assert main(["create-admin", "--username", "marshall"]) == 1
    assert "sudo -u _wahdb" in capsys.readouterr().err


@pytest.mark.usefixtures("typed_password")
def test_reset_password_prints_a_working_temporary_password(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["create-admin", "--username", "marshall"])
    assert main(["reset-password", "marshall"]) == 0
    temporary = capsys.readouterr().out.split("marshall: ")[1].split()[0]
    login(client, "marshall", temporary)


def test_backup_run_and_selfcheck(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["backup", "run"]) == 0
    main(["selfcheck"])
    out = capsys.readouterr().out
    assert "Backup OK" in out
    assert "PASS  database" in out and "PASS  schema" in out and "PASS  backup" in out
