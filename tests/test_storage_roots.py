"""Locations (storage roots) and where each Mac sees them (dev-docs/02, 03)."""

import pytest
from fastapi.testclient import TestClient

from tests.catalog_helpers import EVENTS, load
from tests.conftest import login, make_user

H = dict[str, str]
ROOTS = "/api/v1/storage-roots"
STATION = {
    "hostname": "bay1",
    "display_name": "Bay 1",
    "os": "macos",
    "mounts": {"video_server": "/V/NAS"},
}
CACHE = {"key": "cache", "label": "Proxy cache"}


@pytest.fixture
def producer(client: TestClient) -> H:
    make_user("pat", "editor")
    return login(client, "pat")


@pytest.fixture
def station(client: TestClient, admin_headers: H) -> dict:
    load(EVENTS)
    response = client.post("/api/v1/admin/workstations", json=STATION, headers=admin_headers)
    assert response.status_code == 201, response.text
    return response.json()


def _mounts(client: TestClient, admin: H, station: dict) -> dict[str, str]:
    url = f"/api/v1/admin/workstations/{station['uuid']}/mounts"
    return {m["storage_root_key"]: m["mount_path"] for m in client.get(url, headers=admin).json()}


def test_anyone_signed_in_sees_them_but_only_admins_change_them(
    client: TestClient, producer: H
) -> None:
    roots = client.get(ROOTS, headers=producer).json()
    assert [r["key"] for r in roots] == ["podcast_storage", "video_server"], "from schema.yml"
    assert client.post(ROOTS, json=CACHE, headers=producer).status_code == 403


def test_roots_are_added_edited_and_archived(
    client: TestClient, admin_headers: H, station: dict
) -> None:
    created = client.post(ROOTS, json=CACHE, headers=admin_headers)
    assert created.status_code == 201
    again = client.post(ROOTS, json=CACHE, headers=admin_headers)
    assert again.json()["error"]["code"] == "storage_root_key_taken"
    bad = client.post(ROOTS, json={"key": "Bad Key", "label": "x"}, headers=admin_headers)
    assert bad.status_code == 422
    url = f"/api/v1/storage-roots/{created.json()['uuid']}"
    assert (
        client.patch(url, json={"label": "Cache"}, headers=admin_headers).json()["label"] == "Cache"
    )
    assert client.post(f"{url}/archive", headers=admin_headers).json()["archived_at"] is not None
    listed = client.get(ROOTS, headers=admin_headers).json()
    assert [r["key"] for r in listed] == ["podcast_storage", "video_server"], (
        "archived roots are hidden by default"
    )
    mount = client.put(
        f"/api/v1/admin/workstations/{station['uuid']}/mounts/cache",
        json={"mount_path": "/V/Cache"},
        headers=admin_headers,
    )
    assert mount.json()["error"]["code"] == "storage_root_archived"


def test_a_new_workstation_registers_its_mounts(
    client: TestClient, admin_headers: H, station: dict
) -> None:
    assert station["mounts"] == [{"storage_root_key": "video_server", "mount_path": "/V/NAS"}]
    url = f"/api/v1/admin/workstations/{station['uuid']}"
    put = client.put(
        f"{url}/mounts/video_server", json={"mount_path": "/V/NAS2"}, headers=admin_headers
    )
    assert put.status_code == 200
    listed = client.get("/api/v1/admin/workstations", headers=admin_headers).json()
    assert listed[0]["mounts"] == [{"storage_root_key": "video_server", "mount_path": "/V/NAS2"}]
    typo = {**STATION, "hostname": "bay2", "mounts": {"primray": "/V/NAS"}}
    refused = client.post("/api/v1/admin/workstations", json=typo, headers=admin_headers)
    assert refused.json()["error"]["code"] == "unknown_storage_root"


def test_mounts_are_set_listed_and_removed(
    client: TestClient, admin_headers: H, station: dict
) -> None:
    client.post(ROOTS, json=CACHE, headers=admin_headers)
    url = f"/api/v1/admin/workstations/{station['uuid']}/mounts"
    client.put(f"{url}/cache", json={"mount_path": "/V/Lucid"}, headers=admin_headers)
    assert _mounts(client, admin_headers, station) == {
        "cache": "/V/Lucid",
        "video_server": "/V/NAS",
    }
    own = client.get(
        "/api/v1/workstation/mounts",
        headers={**admin_headers, "X-WAH-Workstation": station["uuid"]},
    )
    assert [m["storage_root_key"] for m in own.json()] == ["cache", "video_server"]
    no_header = client.get("/api/v1/workstation/mounts", headers=admin_headers)
    assert no_header.json()["error"]["code"] == "workstation_required"
    assert client.delete(f"{url}/cache", headers=admin_headers).status_code == 204
    assert client.delete(f"{url}/cache", headers=admin_headers).status_code == 204, "idempotent"
    assert _mounts(client, admin_headers, station) == {"video_server": "/V/NAS"}
    unknown = client.put(f"{url}/nope", json={"mount_path": "/x"}, headers=admin_headers)
    assert unknown.json()["error"]["code"] == "unknown_storage_root"


def test_mounts_need_an_admin(client: TestClient, producer: H, station: dict) -> None:
    url = f"/api/v1/admin/workstations/{station['uuid']}/mounts/video_server"
    assert client.put(url, json={"mount_path": "/x"}, headers=producer).status_code == 403
