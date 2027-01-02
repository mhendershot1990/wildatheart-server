"""`wah-server dev-seed`: a fresh local setup in one command."""

import socket
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login
from wah_server.app import create_app
from wah_server.cli import main
from wah_server.cli.dev_seed import DEV_PASSWORD
from wah_server.config import get_settings
from wah_server.db.lock import ServerLock


def seed(capsys: pytest.CaptureFixture[str], *args: str) -> dict[str, str]:
    """Run the seed; the exported values it prints."""
    assert main(["dev-seed", "--force", *args]) == 0
    exports = [line for line in capsys.readouterr().out.splitlines() if line.startswith("export")]
    return dict(line.removeprefix("export ").split("=", 1) for line in exports)


@pytest.fixture(autouse=True)
def fixed_hostname(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "test-mac.local")


def test_seed_gives_a_ready_to_use_setup(
    isolated_db: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = seed(capsys)
    station = {"X-WAH-Workstation": env["WAH_WORKSTATION_ID"]}
    with TestClient(create_app()) as client:
        headers = login(client, "marshall", DEV_PASSWORD) | station
        assert client.get("/api/v1/me", headers=headers).json()["must_change_password"] is False
        mounts = client.get("/api/v1/workstation/mounts", headers=headers).json()
        found = client.get("/api/v2/assets", params={"type": "project"}, headers=headers).json()
    folders = {m["storage_root_key"]: Path(m["mount_path"]) for m in mounts}
    data = isolated_db / "data"
    assert folders == {key: data / key for key in ("podcast_storage", "video_server")}
    assert all(folder.is_dir() for folder in folders.values())
    assert [project["name"] for project in found["items"]] == ["WAH Test"]


def test_seed_twice_starts_fresh(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    first = seed(capsys, "--root", str(tmp_path / "mounts"))
    second = seed(capsys, "--root", str(tmp_path / "mounts"))
    assert first["WAH_WORKSTATION_ID"] != second["WAH_WORKSTATION_ID"]


def test_seed_refuses_a_database_outside_tmp(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # pytest's tmp_path is under /tmp on Linux, so move the "safe" parent away from it.
    monkeypatch.setattr("wah_server.cli.dev_seed.SAFE_PARENT", Path("/nonexistent-safe-root"))
    assert main(["dev-seed"]) == 1
    assert "not under /tmp" in capsys.readouterr().err


def test_seed_refuses_while_the_server_runs(capsys: pytest.CaptureFixture[str]) -> None:
    with ServerLock(get_settings().db_path):
        assert main(["dev-seed", "--force"]) == 1
    assert "Stop the server first" in capsys.readouterr().err


def test_seed_refuses_production(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("WAH_ENV", "production")
    get_settings.cache_clear()
    assert main(["dev-seed", "--force"]) == 1
    assert "never runs in production" in capsys.readouterr().err
