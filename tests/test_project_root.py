"""Naming project folders from the project_root profile, and the project skeleton."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.test_project_fields import add_field, add_option
from wah_server.config import get_settings
from wah_server.models import Role

H = dict[str, str]
PLAYBOOK_ROOT = "{program.category}/{program}/{year}/{publish_date}_{program}_{short_title}"


@pytest.fixture
def producer(client: TestClient) -> H:
    make_user("pat", Role.PRODUCER)
    return login(client, "pat")


def _profiles(client: TestClient, headers: H) -> dict[str, dict]:
    return {p["key"]: p for p in client.get("/api/v1/path-profiles", headers=headers).json()}


def _set_root_template(client: TestClient, headers: H, **patch: object) -> dict:
    root = _profiles(client, headers)["project_root"]
    response = client.patch(f"/api/v1/path-profiles/{root['uuid']}", json=patch, headers=headers)
    return response.json()


@pytest.fixture
def fields(client: TestClient, producer: H) -> None:
    program = add_field(client, producer, key="program", field_type="choice", required=True)
    add_option(client, producer, program, "CAP", attributes={"category": "02_PODCASTS"})
    add_field(client, producer, key="publish_date", field_type="date")
    add_field(client, producer, key="short_title", field_type="text", pattern="[A-Za-z0-9-]+")


def _create(client: TestClient, headers: H, code: str, **fields: object):
    body = {"code": code, "name": "Episode", "fields": fields}
    return client.post("/api/v1/projects", json=body, headers=headers)


def test_default_project_folder(client: TestClient, producer: H) -> None:
    project = _create(client, producer, "WAH-1").json()
    assert project["root_path"] == "Projects/WAH-1"
    assert project["storage_root_key"] == "primary"


def test_project_folder_from_fields_is_stored_once(
    client: TestClient, producer: H, fields: None
) -> None:
    old = _create(client, producer, "OLD", program="CAP").json()
    assert _set_root_template(client, producer, folder_template=PLAYBOOK_ROOT)["version"] == 2
    values = {"program": "CAP", "publish_date": "2026-03-01", "short_title": "Grace"}
    new = _create(client, producer, "CAP-012", **values).json()
    year = new["created_at"][:4]
    assert new["root_path"] == f"02_PODCASTS/CAP/{year}/2026-03-01_CAP_Grace"

    url = f"/api/v1/projects/{new['uuid']}"
    client.patch(url, json={"fields": {"short_title": "Other"}}, headers=producer)
    assert client.get(url, headers=producer).json()["root_path"] == new["root_path"]
    again = client.get(f"/api/v1/projects/{old['uuid']}", headers=producer).json()
    assert again["root_path"] == "Projects/OLD", "existing projects keep their folder"

    missing = _create(client, producer, "CAP-013", program="CAP").json()
    assert missing["error"]["code"] == "missing_variables"
    assert missing["error"]["details"]["missing"] == ["publish_date", "short_title"]


def test_project_root_profile_rules(client: TestClient, producer: H) -> None:
    assert _set_root_template(client, producer, folder_template="P/{roll}")["error"]["code"] == (
        "invalid_template"
    )
    assert _set_root_template(client, producer, scope="project")["error"]["code"] == (
        "invalid_scope"
    )
    root = _profiles(client, producer)["project_root"]
    archived = client.post(f"/api/v1/path-profiles/{root['uuid']}/archive", headers=producer)
    assert archived.json()["error"]["code"] == "system_profile"

    project = _create(client, producer, "WAH-2").json()
    url = f"/api/v1/projects/{project['uuid']}/path-profiles"
    body = {"key": "project_root", "label": "x", "folder_template": "X", "scope": "root"}
    assert client.post(url, json=body, headers=producer).json()["error"]["code"] == (
        "reserved_profile"
    )
    assert "project_root" not in [p["key"] for p in client.get(url, headers=producer).json()]
    resolve = client.post(
        f"/api/v1/projects/{project['uuid']}/paths/resolve",
        json={"profile": "project_root"},
        headers=producer,
    )
    assert resolve.json()["error"]["code"] == "unknown_profile"


def test_projects_land_on_the_project_root_profiles_root(client: TestClient, producer: H) -> None:
    client.post("/api/v1/storage-roots", json={"key": "nas2", "label": "NAS 2"}, headers=producer)
    _set_root_template(client, producer, storage_root="nas2")
    project = _create(client, producer, "WAH-3").json()
    assert project["storage_root_key"] == "nas2"


def test_destination_template_follows_the_global_ocf(client: TestClient, producer: H) -> None:
    ocf = _profiles(client, producer)["ocf"]
    patch = {"folder_template": "01_ORIGINALS/VIDEO/{session}/{camera}"}
    client.patch(f"/api/v1/path-profiles/{ocf['uuid']}", json=patch, headers=producer)
    project = _create(client, producer, "WAH-4").json()
    assert project["destination_template"] == patch["folder_template"]
    url = f"/api/v1/projects/{project['uuid']}/path-profiles"
    effective = {p["key"]: p for p in client.get(url, headers=producer).json()}
    assert effective["ocf"]["project_uuid"] is None, "no override was needed"


def _skeleton_profiles(client: TestClient, headers: H) -> None:
    client.post("/api/v1/storage-roots", json={"key": "cache", "label": "C"}, headers=headers)
    profiles = [
        {"key": "video", "folder_template": "01_ORIGINALS/VIDEO/{session}", "asset_type": "ocf"},
        {"key": "docs", "folder_template": "02_OTHER ASSETS/DOCUMENTS"},
        {"key": "subs", "folder_template": "03_DELIVERABLES/FINAL/SUBTITLES/{lang}"},
        {"key": "everything_late", "folder_template": "{timeline}"},
        {
            "key": "proxies",
            "folder_template": "PROXIES/{project_path}/{session}",
            "storage_root": "cache",
            "scope": "root",
        },
        {"key": "not_flagged", "folder_template": "ELSEWHERE", "create_on_project_start": False},
    ]
    for body in profiles:
        full = {"label": body["key"], "create_on_project_start": True, **body}
        response = client.post("/api/v1/path-profiles", json=full, headers=headers)
        assert response.status_code == 201, response.text


EXPECTED = [
    ("project_root", "primary", "Projects/SK"),
    ("docs", "primary", "Projects/SK/02_OTHER ASSETS/DOCUMENTS"),
    ("proxies", "cache", "PROXIES/Projects/SK"),
    ("subs", "primary", "Projects/SK/03_DELIVERABLES/FINAL/SUBTITLES"),
    ("video", "primary", "Projects/SK/01_ORIGINALS/VIDEO"),
]


def test_skeleton_lists_the_fixed_folders(
    client: TestClient, producer: H, admin_headers: H
) -> None:
    _skeleton_profiles(client, producer)
    project = _create(client, producer, "SK").json()
    url = f"/api/v1/projects/{project['uuid']}/skeleton"
    folders = client.get(url, headers=producer).json()
    assert [(f["profile"], f["storage_root"], f["root_relative_path"]) for f in folders] == EXPECTED
    assert {f["absolute_path"] for f in folders} == {None}

    station = {"hostname": "b", "display_name": "B", "os": "macos", "nas_mount_path": "/V/N"}
    ws = client.post("/api/v1/admin/workstations", json=station, headers=admin_headers).json()
    on_station = client.get(url, headers={**producer, "X-WAH-Workstation": ws["uuid"]}).json()
    absolute = {f["profile"]: f["absolute_path"] for f in on_station}
    assert absolute["docs"] == "/V/N/Projects/SK/02_OTHER ASSETS/DOCUMENTS"
    assert absolute["proxies"] is None, "the cache isn't mounted there"


def test_server_creates_the_skeleton_only_where_it_mounts(
    client: TestClient, producer: H, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _skeleton_profiles(client, producer)
    project = _create(client, producer, "SK").json()
    url = f"/api/v1/projects/{project['uuid']}/skeleton"
    refused = client.post(url, headers=producer)
    assert refused.json()["error"]["code"] == "no_server_mounts"

    nas = tmp_path / "nas"
    monkeypatch.setenv("WAH_SERVER_MOUNTS", json.dumps({"primary": str(nas)}))
    get_settings.cache_clear()
    made = client.post(url, headers=producer).json()
    assert made["skipped_roots"] == ["cache"]
    assert "primary:Projects/SK/01_ORIGINALS/VIDEO" in made["created"]
    assert (nas / "Projects/SK/03_DELIVERABLES/FINAL/SUBTITLES").is_dir()
    assert not (nas / "Projects/SK/ELSEWHERE").exists()
    again = client.post(url, headers=producer).json()
    assert again["created"] == []
    assert len(again["existing"]) == 4
