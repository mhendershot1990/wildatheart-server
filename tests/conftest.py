"""Every test gets its own migrated SQLite database in a temp folder.

Migrating takes most of a test's setup, so each worker migrates one template database
once and every test starts from a copy of that file.
"""

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wah_server.app import create_app
from wah_server.auth.principal import Actor
from wah_server.auth.ratelimit import login_limiter
from wah_server.config import get_settings
from wah_server.db.engine import dispose_engine, transaction
from wah_server.db.migrate import upgrade_to_head
from wah_server.models import Role, User
from wah_server.schemas.assets import AssetTypeCreate
from wah_server.schemas.users import UserCreate
from wah_server.services import asset_types, users

pytest_plugins = ["tests.catalog_helpers"]  # the `events` and `project` fixtures

PASSWORD = "correct-horse-battery-staple"


def _point_settings_at(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WAH_DB_PATH", str(folder / "data" / "wah.db"))
    monkeypatch.setenv("WAH_BACKUP_DIR", str(folder / "nas" / "wah-db-backups"))
    monkeypatch.setenv("WAH_BACKUP_STAGING_DIR", str(folder / "data" / "backup-staging"))
    monkeypatch.setenv("WAH_WATCHDOG_INTERVAL_S", "0")  # tests call run_watchdog directly
    get_settings.cache_clear()
    dispose_engine()


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A database migrated to head once per worker; closed, so the .db file is complete."""
    folder = tmp_path_factory.mktemp("template")
    with pytest.MonkeyPatch.context() as monkeypatch:
        _point_settings_at(folder, monkeypatch)
        upgrade_to_head()
        dispose_engine()
    get_settings.cache_clear()
    return folder / "data" / "wah.db"


@pytest.fixture(autouse=True)
def isolated_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, template_db: Path
) -> Iterator[Path]:
    _point_settings_at(tmp_path, monkeypatch)
    (tmp_path / "data").mkdir()
    shutil.copy2(template_db, tmp_path / "data" / "wah.db")
    login_limiter.reset()
    yield tmp_path
    dispose_engine()
    get_settings.cache_clear()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client


def make_user(username: str, role: str = Role.VIEWER, *, must_change: bool = False) -> User:
    with transaction(write=True) as db:
        data = UserCreate(
            username=username, display_name=username.title(), role=role, password=PASSWORD
        )
        user = users.create_user(db, Actor.system("test"), data)
        user.must_change_password = must_change
        return user


def login(client: TestClient, username: str, password: str = PASSWORD) -> dict[str, str]:
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def admin_headers(client: TestClient) -> dict[str, str]:
    make_user("admin", Role.ADMIN)
    return login(client, "admin")


def make_asset_types(*keys: str) -> None:
    """Studio asset types a test needs (only `ocf`/`proxy` are seeded)."""
    with transaction(write=True) as db:
        for key in keys:
            data = AssetTypeCreate(key=key, label=key.replace("_", " ").title())
            asset_types.create_asset_type(db, Actor.system("test"), data)
