"""Resolving versioned paths and registering tool outputs (dev-docs/03 Resolving paths)."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from tests.conftest import login, make_asset_types, make_user
from wah_server.db.engine import transaction
from wah_server.db.types import utcnow
from wah_server.models import Asset, AssetStatus, Role
from wah_server.services import assets

H = dict[str, str]
EXPORT = {
    "key": "edit_export",
    "label": "Edit exports",
    "type": "render",
    "folder": "{project_path}/Editorial/Exports/{timeline}",
    "file_name": "{project_code}_{timeline}_v{version:03}.{ext}",
}


@pytest.fixture
def producer(client: TestClient) -> H:
    make_asset_types("edit", "podcast_audio")
    make_user("pat", Role.PRODUCER)
    return login(client, "pat")


@pytest.fixture
def editor(client: TestClient) -> H:
    make_user("eddie", Role.EDITOR)
    return login(client, "eddie")


@pytest.fixture
def project(client: TestClient, producer: H) -> dict:
    created = client.post(
        "/api/v1/projects", json={"code": "WAH-9", "name": "Nine"}, headers=producer
    )
    assert client.post("/api/v1/path-templates", json=EXPORT, headers=producer).status_code == 201
    return created.json()


def _resolve(client: TestClient, headers: H, project: dict, **body: object) -> dict:
    url = f"/api/v1/projects/{project['uuid']}/paths/resolve"
    payload = {
        "path_template": "edit_export",
        "asset_type": "edit",
        "variables": {"timeline": "Cut1", "ext": "mov"},
        **body,
    }
    return client.post(url, json=payload, headers=headers).json()


def test_versions_are_allocated_and_reserved(client: TestClient, editor: H, project: dict) -> None:
    first = _resolve(client, editor, project)
    assert first["relative_path"] == "Editorial/Exports/Cut1/WAH-9_Cut1_v001.mov"
    assert first["folder"] == "Editorial/Exports/Cut1"
    assert first["version_number"] == 1
    assert first["absolute_path"] is None  # no workstation header
    second = _resolve(client, editor, project)
    assert second["relative_path"].endswith("_v002.mov")
    other_folder = _resolve(client, editor, project, variables={"timeline": "Cut2", "ext": "mov"})
    assert other_folder["version_number"] == 1, "versions count per resolved folder"

    asset = client.get(f"/api/v1/assets/{first['asset_uuid']}", headers=editor).json()
    assert asset["status"] == "reserved"
    assert asset["asset_type_key"] == "edit"
    assert asset["path_template_key"] == "edit_export"


def test_versions_count_up_on_another_root(client: TestClient, producer: H, project: dict) -> None:
    root = {"key": "cache", "label": "Cache"}
    assert client.post("/api/v1/storage-roots", json=root, headers=producer).status_code == 201
    folder = {"folder": "Exports/{project_code}", "file_name": "{timeline}_v{version}.{ext}"}
    shared = {**EXPORT, **folder, "key": "shared", "storage_root": "cache"}
    assert client.post("/api/v1/path-templates", json=shared, headers=producer).status_code == 201
    made = [_resolve(client, producer, project, path_template="shared") for _ in range(2)]
    assert [m["relative_path"] for m in made] == [
        "Exports/WAH-9/Cut1_v1.mov",
        "Exports/WAH-9/Cut1_v2.mov",
    ]


def test_the_same_path_on_two_roots_is_two_files(
    client: TestClient, producer: H, project: dict
) -> None:
    root = {"key": "cache", "label": "Cache"}
    client.post("/api/v1/storage-roots", json=root, headers=producer)
    folder = EXPORT["folder"].removeprefix("{project_path}/")
    shared = {**EXPORT, "folder": folder, "key": "shared", "storage_root": "cache"}
    client.post("/api/v1/path-templates", json=shared, headers=producer)
    one = _resolve(client, producer, project)
    two = _resolve(client, producer, project, path_template="shared")
    assert one["relative_path"] == two["relative_path"]
    assert one["asset_uuid"] != two["asset_uuid"]


def test_resolve_errors(client: TestClient, editor: H, project: dict) -> None:
    missing = _resolve(client, editor, project, variables={"ext": "mov"})
    assert missing["error"]["code"] == "missing_variables"
    assert missing["error"]["details"]["missing"] == ["timeline"]
    sneaky = _resolve(client, editor, project, variables={"timeline": "../../etc", "ext": "mov"})
    assert sneaky["error"]["code"] == "invalid_variable"
    unknown = _resolve(client, editor, project, path_template="nope")
    assert unknown["error"]["code"] == "unknown_path_template"


def test_a_held_path_needs_the_files_tag(client: TestClient, editor: H, project: dict) -> None:
    refused = _resolve(client, editor, project, asset_type=None)
    assert refused["error"]["code"] == "asset_type_required"
    unknown = _resolve(client, editor, project, asset_type="nope")
    assert unknown["error"]["code"] == "unknown_asset_type"
    assert _resolve(client, editor, project)["version_number"] == 1, "nothing was held"


def test_a_template_without_version_reserves_nothing(
    client: TestClient, editor: H, project: dict
) -> None:
    result = _resolve(
        client,
        editor,
        project,
        path_template="ocf",
        asset_type=None,
        variables={"day": 3, "camera": "A", "roll": "A001"},
    )
    assert result["relative_path"] == "Footage/D03/A/A001"
    assert result["asset_uuid"] is None


def test_absolute_path_uses_the_workstation_record(
    client: TestClient, admin_headers: H, editor: H, project: dict
) -> None:
    station = {
        "hostname": "bay2",
        "display_name": "Bay 2",
        "os": "macos",
        "mounts": {"primary": "/Volumes/WAH-RAID/"},
    }
    ws = client.post("/api/v1/admin/workstations", json=station, headers=admin_headers).json()
    result = _resolve(client, {**editor, "X-WAH-Workstation": ws["uuid"]}, project)
    assert result["absolute_path"] == (
        "/Volumes/WAH-RAID/Projects/WAH-9/Editorial/Exports/Cut1/WAH-9_Cut1_v001.mov"
    )


def test_api_key_with_assets_scope(client: TestClient, admin_headers: H, project: dict) -> None:
    body = {"name": "render node", "kind": "resolve_worker", "scopes": ["assets:write"]}
    key = client.post("/api/v1/admin/api-keys", json=body, headers=admin_headers).json()["key"]
    result = _resolve(client, {"Authorization": f"Bearer {key}"}, project)
    assert result["version_number"] == 1


def test_viewer_cannot_resolve(client: TestClient, project: dict) -> None:
    make_user("vic", Role.VIEWER)
    assert "error" in _resolve(client, login(client, "vic"), project)


def test_asset_lifecycle_and_ownership(
    client: TestClient, editor: H, producer: H, project: dict
) -> None:
    reserved = _resolve(client, editor, project)
    url = f"/api/v1/assets/{reserved['asset_uuid']}"
    make_user("erin", Role.EDITOR)
    stranger = client.patch(url, json={"status": "written"}, headers=login(client, "erin"))
    assert stranger.status_code == 403

    written = client.patch(url, json={"status": "written", "size_bytes": 42}, headers=editor)
    assert written.json()["status"] == "written"
    assert written.json()["size_bytes"] == 42
    back = client.patch(url, json={"status": "reserved"}, headers=editor)
    assert back.json()["error"]["code"] == "illegal_transition"
    deleted = client.patch(url, json={"status": "deleted"}, headers=producer)
    assert deleted.json()["status"] == "deleted"


def test_register_and_list_assets(client: TestClient, editor: H, project: dict) -> None:
    url = f"/api/v1/projects/{project['uuid']}/assets"
    body = {
        "asset_type": "podcast_audio",
        "relative_path": "Audio/Podcast/ep1.wav",
        "tool": "manual",
    }
    created = client.post(url, json=body, headers=editor)
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "written"
    assert client.post(url, json=body, headers=editor).json()["error"]["code"] == "asset_path_taken"
    _resolve(client, editor, project)

    podcast = client.get(
        f"/api/v1/assets?project={project['uuid']}&asset_type=podcast_audio", headers=editor
    ).json()["items"]
    assert [a["relative_path"] for a in podcast] == ["Audio/Podcast/ep1.wav"]
    everything = client.get(f"/api/v1/assets?project={project['uuid']}", headers=editor).json()
    assert len(everything["items"]) == 2


def test_stale_reservations_expire(client: TestClient, editor: H, project: dict) -> None:
    fresh = _resolve(client, editor, project)
    old = _resolve(client, editor, project)
    with transaction(write=True) as db:
        db.execute(
            update(Asset)
            .where(Asset.uuid == old["asset_uuid"])
            .values(reserved_at=utcnow() - timedelta(hours=25))
        )
    with transaction(write=True) as db:
        assert assets.expire_reservations(db) == 1
    with transaction(write=False) as db:
        statuses = {a.uuid: a.status for a in db.query(Asset)}
    assert statuses[old["asset_uuid"]] is AssetStatus.FAILED
    assert statuses[fresh["asset_uuid"]] is AssetStatus.RESERVED
