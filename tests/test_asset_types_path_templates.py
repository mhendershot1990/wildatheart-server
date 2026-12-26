"""Asset types and path templates through the API (dev-docs/02, 04)."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_asset_types, make_user
from wah_server.models import Role

H = dict[str, str]


@pytest.fixture
def producer(client: TestClient) -> H:
    make_asset_types("edit")
    make_user("pat", Role.PRODUCER)
    return login(client, "pat")


@pytest.fixture
def viewer(client: TestClient) -> H:
    make_user("vic", Role.VIEWER)
    return login(client, "vic")


def _keys(rows: list[dict]) -> list[str]:
    return [row["key"] for row in rows]


# MARK: asset types


def test_seeded_types_and_system_protection(client: TestClient, producer: H, viewer: H) -> None:
    rows = client.get("/api/v1/asset-types", headers=viewer).json()
    assert _keys(rows) == ["card_extras", "edit", "ocf", "ocf_sidecar", "proxy"]
    ocf = next(r for r in rows if r["key"] == "ocf")
    assert ocf["is_system"] is True

    renamed = client.patch(
        f"/api/v1/asset-types/{ocf['uuid']}", json={"label": "x"}, headers=producer
    )
    assert renamed.status_code == 409
    assert renamed.json()["error"]["code"] == "system_asset_type"
    archived = client.post(f"/api/v1/asset-types/{ocf['uuid']}/archive", headers=producer)
    assert archived.json()["error"]["code"] == "system_asset_type"


def test_create_edit_archive_asset_type(client: TestClient, producer: H, viewer: H) -> None:
    body = {"key": "sfx", "label": "Sound effects"}
    assert client.post("/api/v1/asset-types", json=body, headers=viewer).status_code == 403
    created = client.post("/api/v1/asset-types", json=body, headers=producer)
    assert created.status_code == 201, created.text
    again = client.post("/api/v1/asset-types", json=body, headers=producer)
    assert again.json()["error"]["code"] == "asset_type_key_taken"

    uuid = created.json()["uuid"]
    stale = {**producer, "If-Match": "99"}
    assert (
        client.patch(
            f"/api/v1/asset-types/{uuid}", json={"label": "SFX"}, headers=stale
        ).status_code
        == 409
    )
    edited = client.patch(f"/api/v1/asset-types/{uuid}", json={"label": "SFX"}, headers=producer)
    assert edited.json()["label"] == "SFX"

    client.post(f"/api/v1/asset-types/{uuid}/archive", headers=producer)
    assert "sfx" not in _keys(client.get("/api/v1/asset-types", headers=viewer).json())
    all_types = client.get("/api/v1/asset-types?archived=true", headers=viewer).json()
    assert "sfx" in _keys(all_types)

    path_template = {"key": "sfx", "label": "SFX", "asset_type": "sfx", "folder": "Audio/SFX"}
    refused = client.post("/api/v1/path-templates", json=path_template, headers=producer)
    assert refused.json()["error"]["code"] == "asset_type_archived"


# MARK: path templates


def test_global_profiles_are_seeded(client: TestClient, viewer: H) -> None:
    rows = client.get("/api/v1/path-templates", headers=viewer).json()
    assert _keys(rows) == ["ocf", "project_root", "proxy"]
    assert rows[0]["folder"] == "Footage/D{day:02}/{camera}/{roll}"
    assert rows[0]["asset_type_key"] == "ocf"
    assert rows[1]["folder"] == "Projects/{project_code}"
    assert rows[1]["scope"] == "root"
    assert rows[1]["asset_type_key"] is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("folder", "/absolute/{roll}"),
        ("folder", "Exports/{nope}"),
        ("folder", "Exports/v{version}"),  # versions only in file names
        ("folder", "Exports/../{roll}"),
        ("file_name", "{timeline}/v{version}"),
    ],
)
def test_invalid_templates_are_422(client: TestClient, producer: H, field: str, value: str) -> None:
    body = {"key": "bad", "label": "Bad", "asset_type": "edit", "folder": "Exports"}
    response = client.post("/api/v1/path-templates", json={**body, field: value}, headers=producer)
    assert response.status_code == 422, response.text


def test_project_override_replaces_global_profile(client: TestClient, producer: H) -> None:
    project = client.post(
        "/api/v1/projects", json={"code": "WAH-1", "name": "One"}, headers=producer
    ).json()
    url = f"/api/v1/projects/{project['uuid']}/path-templates"
    body = {
        "key": "proxy",
        "label": "Proxies",
        "asset_type": "proxy",
        "folder": "Editorial/Proxies/{roll}",
    }
    assert client.post(url, json=body, headers=producer).status_code == 201
    again = client.post(url, json=body, headers=producer)
    assert again.json()["error"]["code"] == "path_template_key_taken"

    effective = {p["key"]: p for p in client.get(url, headers=producer).json()}
    assert effective["proxy"]["folder"] == "Editorial/Proxies/{roll}"
    assert effective["proxy"]["project_uuid"] == project["uuid"]
    assert effective["ocf"]["project_uuid"] is None  # still the global one
    launcher_only = client.get(url + "?app=resolve", headers=producer).json()
    assert "ocf" not in _keys(launcher_only)  # ocf is a launcher path template


def test_destination_template_and_ocf_profile_stay_in_sync(client: TestClient, producer: H) -> None:
    body = {"code": "WAH-2", "name": "Two", "destination_template": "Rushes/{camera}/{roll}"}
    project = client.post("/api/v1/projects", json=body, headers=producer).json()
    url = f"/api/v1/projects/{project['uuid']}/path-templates"
    ocf = next(p for p in client.get(url, headers=producer).json() if p["key"] == "ocf")
    assert ocf["project_uuid"] == project["uuid"]
    assert ocf["folder"] == "Rushes/{camera}/{roll}"

    patch = {"destination_template": "Rushes/D{day:02}/{roll}"}
    client.patch(f"/api/v1/projects/{project['uuid']}", json=patch, headers=producer)
    ocf = next(p for p in client.get(url, headers=producer).json() if p["key"] == "ocf")
    assert ocf["folder"] == "Rushes/D{day:02}/{roll}"

    edit = {"folder": "Cards/{roll}"}
    updated = client.patch(f"/api/v1/path-templates/{ocf['uuid']}", json=edit, headers=producer)
    assert updated.status_code == 200, updated.text
    detail = client.get(f"/api/v1/projects/{project['uuid']}", headers=producer).json()
    assert detail["destination_template"] == "Cards/{roll}"

    # ocf path templates may only use what an offload knows.
    bad = client.patch(
        f"/api/v1/path-templates/{ocf['uuid']}",
        json={"folder": "Cards/{timeline}"},
        headers=producer,
    )
    assert bad.status_code == 422


def test_global_system_profiles_cannot_be_archived(client: TestClient, producer: H) -> None:
    rows = client.get("/api/v1/path-templates", headers=producer).json()
    for row in rows:
        response = client.post(f"/api/v1/path-templates/{row['uuid']}/archive", headers=producer)
        assert response.json()["error"]["code"] == "system_profile"
