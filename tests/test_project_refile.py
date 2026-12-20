"""A project's code and folder follow its edits until it has files, then they're fixed."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.offload_helpers import make_setup, register
from wah_server.config import get_settings
from wah_server.models import Role

H = dict[str, str]


@pytest.fixture
def producer(client: TestClient) -> H:
    make_user("pat", Role.PRODUCER)
    return login(client, "pat")


def _create(client: TestClient, headers: H, code: str, **extra: object) -> dict:
    body = {"code": code, "name": "Episode", **extra}
    response = client.post("/api/v1/projects", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _patch(client: TestClient, headers: H, project: dict, body: dict) -> dict:
    url = f"/api/v1/projects/{project['uuid']}"
    return client.patch(url, json=body, headers=headers).json()


def test_a_typo_is_fixed_and_the_folder_follows(client: TestClient, producer: H) -> None:
    project = _create(client, producer, "WAH-O1")
    assert (project["root_path"], project["has_files"]) == ("Projects/WAH-O1", False)
    fixed = _patch(client, producer, project, {"code": "WAH-01"})
    assert (fixed["code"], fixed["root_path"]) == ("WAH-01", "Projects/WAH-01")
    other = _create(client, producer, "WAH-02")
    taken = _patch(client, producer, other, {"code": "WAH-01"})
    assert taken["error"]["code"] == "project_code_taken"


def test_the_folder_is_renamed_on_a_mounted_share(
    client: TestClient, producer: H, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WAH_SERVER_MOUNTS", json.dumps({"primary": str(tmp_path)}))
    get_settings.cache_clear()
    project = _create(client, producer, "OLD")
    assert client.post(f"/api/v1/projects/{project['uuid']}/skeleton", headers=producer).is_success
    (tmp_path / "Projects/OLD/note.txt").write_text("hand-made")
    _patch(client, producer, project, {"code": "NEW"})
    assert (tmp_path / "Projects/NEW/note.txt").read_text() == "hand-made"
    assert not (tmp_path / "Projects/OLD").exists()

    blocker = _create(client, producer, "B")
    (tmp_path / "Projects/B").mkdir()
    (tmp_path / "Projects/C").mkdir()
    refused = _patch(client, producer, blocker, {"code": "C"})
    assert refused["error"]["code"] == "folder_exists"


def test_an_admin_path_stays_unless_changed(client: TestClient, admin_headers: H) -> None:
    project = _create(client, admin_headers, "MAN", root_path="Special/Here")
    renamed = _patch(client, admin_headers, project, {"code": "MAN2"})
    assert renamed["root_path"] == "Special/Here", "an admin's own path isn't the template's"
    moved = _patch(client, admin_headers, project, {"root_path": "Special/There"})
    assert moved["root_path"] == "Special/There"


def test_only_admins_set_the_path(client: TestClient, producer: H) -> None:
    project = _create(client, producer, "P1")
    assert _patch(client, producer, project, {"root_path": "X/Y"})["error"]["code"] == "forbidden"


def test_files_fix_the_code_and_folder(client: TestClient, admin_headers: H) -> None:
    setup = make_setup(client, admin_headers)
    register(client, setup)
    project = client.get(f"/api/v1/projects/{setup.project['uuid']}", headers=setup.producer).json()
    assert project["has_files"] is True
    refused = [
        _patch(client, setup.producer, project, {"code": "OTHER"}),
        _patch(client, admin_headers, project, {"root_path": "X/Y"}),
    ]
    assert [r["error"]["code"] for r in refused] == ["project_has_files"] * 2
    renamed = _patch(client, setup.producer, project, {"name": "Renamed"})
    assert renamed["root_path"] == project["root_path"], "the folder no longer moves"
