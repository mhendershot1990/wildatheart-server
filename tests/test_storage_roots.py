"""Storage roots, workstation mounts and root-aware path resolution (dev-docs/02, 03)."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.offload_helpers import RED_CARD, Setup, make_setup, start_body
from wah_server.models import Role

H = dict[str, str]
STATION = {
    "hostname": "bay1",
    "display_name": "Bay 1",
    "os": "macos",
    "mounts": {"primary": "/V/NAS"},
}
CACHE = {"key": "cache", "label": "Proxy cache"}
PROXY = {
    "key": "proxy_cache",
    "label": "Proxy cache",
    "asset_type": "proxy",
    "folder_template": "Proxies/{project_code}/{roll}",
    "storage_root": "cache",
    "scope": "root",
}


@pytest.fixture
def producer(client: TestClient) -> H:
    make_user("pat", Role.PRODUCER)
    return login(client, "pat")


@pytest.fixture
def station(client: TestClient, admin_headers: H) -> dict:
    response = client.post("/api/v1/admin/workstations", json=STATION, headers=admin_headers)
    assert response.status_code == 201, response.text
    return response.json()


def _mounts(client: TestClient, admin: H, station: dict) -> dict[str, str]:
    url = f"/api/v1/admin/workstations/{station['uuid']}/mounts"
    return {m["storage_root_key"]: m["mount_path"] for m in client.get(url, headers=admin).json()}


def test_primary_root_is_seeded_and_protected(client: TestClient, producer: H) -> None:
    roots = client.get("/api/v1/storage-roots", headers=producer).json()
    assert [r["key"] for r in roots] == ["primary"]
    archived = client.post(f"/api/v1/storage-roots/{roots[0]['uuid']}/archive", headers=producer)
    assert archived.status_code == 409
    assert archived.json()["error"]["code"] == "system_storage_root"


def test_roots_are_added_edited_and_archived(client: TestClient, producer: H) -> None:
    created = client.post("/api/v1/storage-roots", json=CACHE, headers=producer)
    assert created.status_code == 201
    again = client.post("/api/v1/storage-roots", json=CACHE, headers=producer)
    assert again.json()["error"]["code"] == "storage_root_key_taken"
    bad = client.post(
        "/api/v1/storage-roots", json={"key": "Bad Key", "label": "x"}, headers=producer
    )
    assert bad.status_code == 422
    url = f"/api/v1/storage-roots/{created.json()['uuid']}"
    assert client.patch(url, json={"label": "Cache"}, headers=producer).json()["label"] == "Cache"
    assert client.post(f"{url}/archive", headers=producer).json()["archived_at"] is not None
    listed = client.get("/api/v1/storage-roots", headers=producer).json()
    assert [r["key"] for r in listed] == ["primary"], "archived roots are hidden by default"
    profile = client.post("/api/v1/path-profiles", json=PROXY, headers=producer)
    assert profile.json()["error"]["code"] == "storage_root_archived"


def test_a_new_workstation_registers_its_mounts(
    client: TestClient, admin_headers: H, station: dict
) -> None:
    assert station["mounts"] == [{"storage_root_key": "primary", "mount_path": "/V/NAS"}]
    url = f"/api/v1/admin/workstations/{station['uuid']}"
    put = client.put(f"{url}/mounts/primary", json={"mount_path": "/V/NAS2"}, headers=admin_headers)
    assert put.status_code == 200
    listed = client.get("/api/v1/admin/workstations", headers=admin_headers).json()
    assert listed[0]["mounts"] == [{"storage_root_key": "primary", "mount_path": "/V/NAS2"}]
    typo = {**STATION, "hostname": "bay2", "mounts": {"primray": "/V/NAS"}}
    refused = client.post("/api/v1/admin/workstations", json=typo, headers=admin_headers)
    assert refused.json()["error"]["code"] == "unknown_storage_root"


def test_mounts_are_set_listed_and_removed(
    client: TestClient, admin_headers: H, station: dict
) -> None:
    client.post("/api/v1/storage-roots", json=CACHE, headers=admin_headers)
    url = f"/api/v1/admin/workstations/{station['uuid']}/mounts"
    client.put(f"{url}/cache", json={"mount_path": "/V/Lucid"}, headers=admin_headers)
    assert _mounts(client, admin_headers, station) == {"cache": "/V/Lucid", "primary": "/V/NAS"}
    own = client.get(
        "/api/v1/workstation/mounts",
        headers={**admin_headers, "X-WAH-Workstation": station["uuid"]},
    )
    assert [m["storage_root_key"] for m in own.json()] == ["cache", "primary"]
    no_header = client.get("/api/v1/workstation/mounts", headers=admin_headers)
    assert no_header.json()["error"]["code"] == "workstation_required"
    assert client.delete(f"{url}/cache", headers=admin_headers).status_code == 204
    assert client.delete(f"{url}/cache", headers=admin_headers).status_code == 204, "idempotent"
    assert _mounts(client, admin_headers, station) == {"primary": "/V/NAS"}
    unknown = client.put(f"{url}/nope", json={"mount_path": "/x"}, headers=admin_headers)
    assert unknown.json()["error"]["code"] == "unknown_storage_root"


def test_mounts_need_an_admin(client: TestClient, producer: H, station: dict) -> None:
    url = f"/api/v1/admin/workstations/{station['uuid']}/mounts/primary"
    assert client.put(url, json={"mount_path": "/x"}, headers=producer).status_code == 403


def _resolve(client: TestClient, headers: H, project: dict, profile: str, **variables: object):
    url = f"/api/v1/projects/{project['uuid']}/paths/resolve"
    return client.post(url, json={"profile": profile, "variables": variables}, headers=headers)


def test_root_scoped_profile_resolves_on_its_root(
    client: TestClient, admin_headers: H, producer: H, station: dict
) -> None:
    client.post("/api/v1/storage-roots", json=CACHE, headers=producer)
    assert client.post("/api/v1/path-profiles", json=PROXY, headers=producer).status_code == 201
    project = client.post("/api/v1/projects", json={"code": "P1", "name": "P"}, headers=producer)
    on_station = {**producer, "X-WAH-Workstation": station["uuid"]}

    missing = _resolve(client, on_station, project.json(), "proxy_cache", roll="A001")
    assert missing.status_code == 409
    assert missing.json()["error"]["code"] == "root_not_mounted"
    assert missing.json()["error"]["details"]["storage_root"] == "cache"

    mounts = f"/api/v1/admin/workstations/{station['uuid']}/mounts/cache"
    client.put(mounts, json={"mount_path": "/V/Lucid/"}, headers=admin_headers)
    body = _resolve(client, on_station, project.json(), "proxy_cache", roll="A001").json()
    assert body["storage_root"] == "cache"
    assert body["scope"] == "root"
    assert body["relative_path"] == body["root_relative_path"] == "Proxies/P1/A001"
    assert body["absolute_path"] == "/V/Lucid/Proxies/P1/A001"

    nowhere = _resolve(client, producer, project.json(), "proxy_cache", roll="A001").json()
    assert nowhere["absolute_path"] is None, "no workstation, no absolute path"


def test_project_scoped_profile_includes_the_project_folder(
    client: TestClient, producer: H, station: dict
) -> None:
    project = client.post("/api/v1/projects", json={"code": "P2", "name": "P"}, headers=producer)
    on_station = {**producer, "X-WAH-Workstation": station["uuid"]}
    body = _resolve(client, on_station, project.json(), "proxy", preset="LT", day=1, roll="A1")
    resolved = body.json()
    assert resolved["storage_root"] == "primary"
    assert resolved["relative_path"] == "Proxies/LT/D01/A1"
    assert resolved["root_relative_path"] == "Projects/P2/Proxies/LT/D01/A1"
    assert resolved["absolute_path"] == "/V/NAS/Projects/P2/Proxies/LT/D01/A1"


def test_reserved_assets_remember_their_root(client: TestClient, producer: H) -> None:
    client.post("/api/v1/storage-roots", json=CACHE, headers=producer)
    versioned = {**PROXY, "key": "proxy_v", "filename_template": "{roll}_v{version}.mov"}
    client.post("/api/v1/path-profiles", json=versioned, headers=producer)
    project = client.post("/api/v1/projects", json={"code": "P3", "name": "P"}, headers=producer)
    body = _resolve(client, producer, project.json(), "proxy_v", roll="A1").json()
    asset = client.get(f"/api/v1/assets/{body['asset_uuid']}", headers=producer).json()
    assert asset["storage_root_key"] == "cache"
    assert asset["root_relative_path"] == "Proxies/P3/A1/A1_v001.mov"


def test_ocf_profile_must_stay_in_the_project_folder(client: TestClient, producer: H) -> None:
    profiles = client.get("/api/v1/path-profiles", headers=producer).json()
    ocf = next(p for p in profiles if p["key"] == "ocf")
    patched = client.patch(
        f"/api/v1/path-profiles/{ocf['uuid']}", json={"scope": "root"}, headers=producer
    )
    assert patched.json()["error"]["code"] == "invalid_scope"


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    return make_setup(client, admin_headers)


def test_offload_needs_the_project_root_mounted(
    client: TestClient, admin_headers: H, setup: Setup
) -> None:
    station = setup.assistant["X-WAH-Workstation"]
    url = f"/api/v1/admin/workstations/{station}/mounts/primary"
    assert client.delete(url, headers=admin_headers).status_code == 204
    started = client.post(
        "/api/v1/offloads", json=start_body(setup, RED_CARD), headers=setup.assistant
    )
    assert started.status_code == 409
    assert started.json()["error"]["code"] == "root_not_mounted"


def test_copy_rules_cannot_send_cards_outside_the_project_folder(
    client: TestClient, setup: Setup
) -> None:
    client.post("/api/v1/storage-roots", json=CACHE, headers=setup.producer)
    client.post("/api/v1/path-profiles", json=PROXY, headers=setup.producer)
    rule = {
        "position": 1,
        "name": "WAVs to the cache",
        "match_glob": "**/*.wav",
        "action": "copy",
        "asset_type": "proxy",
        "path_profile": "proxy_cache",
    }
    url = f"/api/v1/projects/{setup.project['uuid']}/copy-rules"
    assert client.post(url, json=rule, headers=setup.producer).status_code == 201
    started = client.post(
        "/api/v1/offloads", json=start_body(setup, RED_CARD), headers=setup.assistant
    ).json()
    lines = [{"path": path, "size": size} for path, size in RED_CARD]
    base = f"/api/v1/offloads/{started['uuid']}"
    client.post(f"{base}/manifest", json={"page": 1, "lines": lines}, headers=setup.assistant)
    totals = {"pages": 1, "file_count": len(RED_CARD), "bytes": sum(s for _, s in RED_CARD)}
    committed = client.post(f"{base}/manifest/commit", json=totals, headers=setup.assistant)
    assert committed.status_code == 422
    assert committed.json()["error"]["code"] == "profile_not_offloadable"
