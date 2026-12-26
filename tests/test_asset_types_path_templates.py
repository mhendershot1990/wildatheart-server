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


EXPORT = {
    "key": "export",
    "label": "Exports",
    "type": "render",
    "asset_type": "edit",
    "folder": "{project_path}/Exports",
    "file_name": "{timeline}.{ext}",
}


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

    path_template = {"key": "sfx", "label": "SFX", "type": "copy", "asset_type": "sfx"}
    path_template["folder"] = "{project_path}/Audio/SFX"
    refused = client.post("/api/v1/path-templates", json=path_template, headers=producer)
    assert refused.json()["error"]["code"] == "asset_type_archived"


# MARK: path templates


def test_studio_path_templates_are_seeded(client: TestClient, viewer: H) -> None:
    rows = client.get("/api/v1/path-templates", headers=viewer).json()
    assert _keys(rows) == ["ocf", "project_root", "proxy"]
    assert [(r["type"], r["asset_type_key"]) for r in rows] == [
        ("copy", "ocf"),
        ("folder", None),
        ("render", "proxy"),
    ]
    assert rows[0]["folder"] == "{project_path}/Footage/D{day:02}/{camera}/{roll}"
    assert rows[1]["folder"] == "Projects/{project_code}"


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
    response = client.post(
        "/api/v1/path-templates", json={**EXPORT, field: value}, headers=producer
    )
    assert response.status_code == 422, response.text


@pytest.mark.parametrize(
    "change",
    [
        {"type": "copy"},  # with a file name
        {"type": "folder", "file_name": None},  # with an asset type
        {"asset_type": None},  # a render without one
    ],
)
def test_the_type_decides_what_a_template_has(
    client: TestClient, producer: H, change: dict[str, str | None]
) -> None:
    sent = {**EXPORT, **change}
    refused = client.post("/api/v1/path-templates", json=sent, headers=producer)
    assert refused.json()["error"]["code"] == "validation_failed"
    created = client.post("/api/v1/path-templates", json=EXPORT, headers=producer)
    assert created.status_code == 201, created.text


def test_a_projects_own_template_replaces_the_studio_one(client: TestClient, producer: H) -> None:
    project = client.post(
        "/api/v1/projects", json={"code": "WAH-1", "name": "One"}, headers=producer
    ).json()
    url = f"/api/v1/projects/{project['uuid']}/path-templates"
    body = {
        "key": "proxy",
        "label": "Proxies",
        "type": "render",
        "asset_type": "proxy",
        "folder": "{project_path}/Editorial/Proxies/{roll}",
    }
    copied = client.post(url, json={**body, "type": "copy"}, headers=producer)
    assert copied.json()["error"]["code"] == "wrong_path_type"
    own = {**body, "key": "mine"}
    assert client.post(url, json=own, headers=producer).status_code == 201
    studio = {**own, "type": "copy"}
    refused = client.post("/api/v1/path-templates", json=studio, headers=producer)
    assert refused.json()["error"]["code"] == "wrong_path_type"
    assert client.post(url, json=body, headers=producer).status_code == 201
    again = client.post(url, json=body, headers=producer)
    assert again.json()["error"]["code"] == "path_template_key_taken"

    effective = {p["key"]: p for p in client.get(url, headers=producer).json()}
    assert effective["proxy"]["folder"] == body["folder"]
    assert effective["proxy"]["project_uuid"] == project["uuid"]
    assert effective["ocf"]["project_uuid"] is None  # still the studio one
    renders = client.get(url + "?type=render", headers=producer).json()
    assert _keys(renders) == ["mine", "proxy"]
