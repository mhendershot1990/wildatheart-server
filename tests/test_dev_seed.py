"""`wah-server dev-seed`: a fresh local setup in one command (dev-docs/12, tool T4)."""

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
        project = client.get(f"/api/v1/projects/{env['WAH_PROJECT_UUID']}", headers=headers)
        folders = client.get(
            f"/api/v1/projects/{env['WAH_PROJECT_UUID']}/skeleton", headers=headers
        )
    assert {m["storage_root_key"]: m["mount_path"] for m in mounts} == {
        "primary": str(isolated_db / "data" / "NAS"),
        "lucid": str(isolated_db / "data" / "LUCID"),
        "archive": str(isolated_db / "data" / "ARCHIVE"),
        "video_server": str(isolated_db / "data" / "NAS"),
        "podcast_storage": str(isolated_db / "data" / "NAS"),
    }
    assert project.json()["root_path"].startswith("02_PODCASTS/CAP/")
    assert all(Path(f["absolute_path"]).is_dir() for f in folders.json())


def test_seed_keys_work_for_their_workstation(capsys: pytest.CaptureFixture[str]) -> None:
    env = seed(capsys)
    station = {"X-WAH-Workstation": env["WAH_WORKSTATION_ID"]}
    worker = {"Authorization": f"Bearer {env['WAH_RESOLVE_WORKER_KEY']}"} | station
    copy_agent = {"Authorization": f"Bearer {env['WAH_COPY_AGENT_KEY']}"} | station
    claim = {"worker_kind": "headless", "resolve_version": "20.0"}
    with TestClient(create_app()) as client:
        assert (
            client.post("/api/v1/resolve-jobs/claim", json=claim, headers=worker).status_code == 204
        )
        # A valid key with a bad body gets past auth to validation.
        assert client.post("/hooks/transfer/events", json={}, headers=copy_agent).status_code == 422


def test_seed_twice_starts_fresh(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    first = seed(capsys, "--root", str(tmp_path / "mounts"))
    second = seed(capsys, "--root", str(tmp_path / "mounts"))
    assert first["WAH_PROJECT_UUID"] != second["WAH_PROJECT_UUID"]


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
