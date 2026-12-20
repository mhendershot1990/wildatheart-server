"""Projects through the API: permissions, validation, uniqueness, versions, archive, audit."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from wah_server.models import Role

H = dict[str, str]
PROJECT = {"code": "WAH-2026-001", "name": "Wild at Heart"}


@pytest.fixture
def producer(client: TestClient) -> H:
    make_user("pat", Role.PRODUCER)
    return login(client, "pat")


def _headers_for(client: TestClient, role: Role) -> H:
    make_user(role.value, role)
    return login(client, role.value)


def _create(client: TestClient, headers: H, **extra: object) -> dict:
    response = client.post("/api/v1/projects", json={**PROJECT, **extra}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_create_project_fills_defaults_and_is_audited(
    client: TestClient, producer: H, admin_headers: H
) -> None:
    project = _create(client, producer)
    assert project["root_path"] == "Projects/WAH-2026-001"
    assert project["status"] == "active"
    assert project["required_copies"] == 2
    assert project["destination_template"] == "Footage/D{day:02}/{camera}/{roll}"
    audit = client.get(
        f"/api/v1/admin/audit?entity_uuid={project['uuid']}", headers=admin_headers
    ).json()
    entry = audit["items"][0]
    assert entry["action"] == "project.create"
    assert entry["actor_label"] == "user:pat"
    assert entry["after_json"]["code"] == "WAH-2026-001"


@pytest.mark.parametrize("role", [Role.VIEWER, Role.EDITOR, Role.ASSISTANT, Role.PRODUCER])
def test_every_role_can_read_projects(client: TestClient, producer: H, role: Role) -> None:
    project = _create(client, producer)
    headers = _headers_for(client, role)
    assert client.get("/api/v1/projects", headers=headers).status_code == 200
    assert client.get(f"/api/v1/projects/{project['uuid']}", headers=headers).status_code == 200


@pytest.mark.parametrize("role", [Role.VIEWER, Role.EDITOR, Role.ASSISTANT])
def test_only_producers_and_admins_manage_projects(
    client: TestClient, producer: H, role: Role
) -> None:
    project = _create(client, producer)
    headers = _headers_for(client, role)
    created = client.post("/api/v1/projects", json=PROJECT, headers=headers)
    assert created.json()["error"]["details"] == {"required": "projects.manage"}
    url = f"/api/v1/projects/{project['uuid']}"
    assert client.patch(url, json={"name": "x"}, headers=headers).status_code == 403
    assert client.post(f"{url}/archive", headers=headers).status_code == 403


def test_admin_can_manage_projects(client: TestClient, admin_headers: H) -> None:
    _create(client, admin_headers)


def test_api_key_with_projects_read_can_read_but_not_write(
    client: TestClient, admin_headers: H
) -> None:
    project = _create(client, admin_headers)
    body = {"name": "script", "kind": "script", "scopes": ["projects:read"]}
    key = client.post("/api/v1/admin/api-keys", json=body, headers=admin_headers).json()["key"]
    headers = {"Authorization": f"Bearer {key}"}
    assert client.get("/api/v1/projects", headers=headers).status_code == 200
    assert client.get(f"/api/v1/projects/{project['uuid']}", headers=headers).status_code == 200
    assert client.post("/api/v1/projects", json=PROJECT, headers=headers).status_code == 403


def test_api_key_without_projects_read_is_refused(client: TestClient, admin_headers: H) -> None:
    body = {"name": "menubar", "kind": "menubar", "scopes": ["admin:read"]}
    key = client.post("/api/v1/admin/api-keys", json=body, headers=admin_headers).json()["key"]
    response = client.get("/api/v1/projects", headers={"Authorization": f"Bearer {key}"})
    assert response.status_code == 403


@pytest.mark.parametrize(
    "extra",
    [
        {"root_path": "/Volumes/WAH-MEDIA/Projects/X"},
        {"root_path": "Projects/../etc"},
        {"root_path": "C:\\Projects"},
        {"destination_template": "../{roll}"},
        {"code": "bad code"},
        {"default_fps": "23.976"},
        {"required_copies": 0},
    ],
)
def test_invalid_project_fields_are_422(client: TestClient, producer: H, extra: dict) -> None:
    response = client.post("/api/v1/projects", json={**PROJECT, **extra}, headers=producer)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"


def test_root_path_is_normalized(client: TestClient, admin_headers: H) -> None:
    project = _create(client, admin_headers, root_path="Projects\\Wild/", default_fps="24000/1001")
    assert project["root_path"] == "Projects/Wild"


def test_only_admins_type_a_root_path(client: TestClient, producer: H) -> None:
    response = client.post(
        "/api/v1/projects", json={**PROJECT, "root_path": "Mine"}, headers=producer
    )
    assert response.status_code == 403


def test_duplicate_code_and_root_path_are_409(client: TestClient, admin_headers: H) -> None:
    _create(client, admin_headers, root_path="Projects/A")
    same_code = {**PROJECT, "root_path": "Projects/B"}
    response = client.post("/api/v1/projects", json=same_code, headers=admin_headers)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "project_code_taken"
    same_root = {**PROJECT, "code": "WAH-2026-002", "root_path": "Projects/A"}
    response = client.post("/api/v1/projects", json=same_root, headers=admin_headers)
    assert response.json()["error"]["code"] == "root_path_taken"
    templated = {**PROJECT, "code": "A"}  # Projects/{project_code} → Projects/A again
    response = client.post("/api/v1/projects", json=templated, headers=admin_headers)
    assert response.json()["error"]["code"] == "root_path_taken"


def test_update_with_stale_version_is_409(client: TestClient, producer: H) -> None:
    project = _create(client, producer)
    url = f"/api/v1/projects/{project['uuid']}"
    ok = client.patch(url, json={"required_copies": 3}, headers={**producer, "If-Match": "1"})
    assert ok.json()["version"] == 2
    stale = client.patch(url, json={"name": "Other"}, headers={**producer, "If-Match": "1"})
    assert stale.status_code == 409
    assert stale.json()["error"]["details"]["current_version"] == 2


def test_update_is_audited_with_a_diff(client: TestClient, producer: H, admin_headers: H) -> None:
    project = _create(client, producer)
    client.patch(f"/api/v1/projects/{project['uuid']}", json={"name": "New"}, headers=producer)
    audit = client.get(
        f"/api/v1/admin/audit?entity_uuid={project['uuid']}&action=project.update",
        headers=admin_headers,
    ).json()
    entry = audit["items"][0]
    assert entry["before_json"] == {"name": "Wild at Heart"}
    assert entry["after_json"] == {"name": "New"}


def test_null_for_a_required_field_is_422(client: TestClient, producer: H) -> None:
    project = _create(client, producer)
    url = f"/api/v1/projects/{project['uuid']}"
    assert client.patch(url, json={"name": None}, headers=producer).status_code == 422
    assert client.patch(url, json={"client": None}, headers=producer).status_code == 200


def test_archive_makes_the_project_read_only(client: TestClient, producer: H) -> None:
    project = _create(client, producer)
    url = f"/api/v1/projects/{project['uuid']}"
    archived = client.post(f"{url}/archive", headers=producer).json()
    assert archived["status"] == "archived"
    assert archived["archived_at"] is not None
    again = client.post(f"{url}/archive", headers=producer)
    assert again.json()["version"] == archived["version"]
    edit = client.patch(url, json={"name": "x"}, headers=producer)
    assert edit.status_code == 409
    assert edit.json()["error"]["code"] == "project_not_active"


def test_list_filters_by_status(client: TestClient, producer: H) -> None:
    first = _create(client, producer)
    _create(client, producer, code="WAH-2026-002")
    client.post(f"/api/v1/projects/{first['uuid']}/archive", headers=producer)
    archived = client.get("/api/v1/projects?status=archived", headers=producer).json()
    assert [p["code"] for p in archived["items"]] == ["WAH-2026-001"]
    every = client.get("/api/v1/projects", headers=producer).json()
    assert len(every["items"]) == 2


def test_list_is_paginated_newest_first(client: TestClient, producer: H) -> None:
    for n in range(1, 6):
        _create(client, producer, code=f"P{n}")
    first = client.get("/api/v1/projects?limit=2", headers=producer).json()
    assert [p["code"] for p in first["items"]] == ["P5", "P4"]
    cursor = first["next_cursor"]
    second = client.get(f"/api/v1/projects?limit=2&cursor={cursor}", headers=producer).json()
    assert [p["code"] for p in second["items"]] == ["P3", "P2"]
    last = client.get(
        f"/api/v1/projects?limit=2&cursor={second['next_cursor']}", headers=producer
    ).json()
    assert [p["code"] for p in last["items"]] == ["P1"]
    assert last["next_cursor"] is None


def test_unknown_project_is_404(client: TestClient, producer: H) -> None:
    response = client.get("/api/v1/projects/nope", headers=producer)
    assert response.status_code == 404


def test_detail_counts_rolls_by_status(client: TestClient, producer: H) -> None:
    project = _create(client, producer)
    detail = client.get(f"/api/v1/projects/{project['uuid']}", headers=producer).json()
    assert detail["rolls_total"] == 0
    assert detail["rolls_by_status"] == {
        "registered": 0,
        "offloading": 0,
        "secured": 0,
        "has_issues": 0,
    }


def test_a_project_offload_path_can_use_any_offload_token(client: TestClient, producer: H) -> None:
    template = "Footage/{unit}/{session}/{camera}/{roll}"
    body = {"code": "WAH-9", "name": "Nine", "destination_template": template}
    created = client.post("/api/v1/projects", json=body, headers=producer)
    assert created.status_code == 201, created.text
    assert created.json()["destination_template"] == template
    unknown = {**body, "code": "WAH-10", "destination_template": "Footage/{project}/{roll}"}
    refused = client.post("/api/v1/projects", json=unknown, headers=producer).json()
    assert refused["error"]["code"] == "invalid_template"
