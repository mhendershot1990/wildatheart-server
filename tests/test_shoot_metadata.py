"""Shoot days, cameras and rolls through the API."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from wah_server.db.engine import transaction
from wah_server.models import CardFormat, Offload, Project, Role
from wah_server.services.common import get_by_uuid
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.shoot_columns import camera_columns, day_columns, put_on_card

H = dict[str, str]


@pytest.fixture
def producer(client: TestClient) -> H:
    make_user("pat", Role.PRODUCER)
    return login(client, "pat")


@pytest.fixture
def assistant(client: TestClient) -> H:
    make_user("ash", Role.ASSISTANT)
    return login(client, "ash")


@pytest.fixture
def viewer(client: TestClient) -> H:
    make_user("vic", Role.VIEWER)
    return login(client, "vic")


@pytest.fixture
def project(client: TestClient, producer: H) -> dict:
    body = {"code": "WAH-2026-001", "name": "Wild at Heart"}
    return client.post("/api/v1/projects", json=body, headers=producer).json()


def _add_day(client: TestClient, headers: H, project: dict, **body: object) -> dict:
    url = f"/api/v1/projects/{project['uuid']}/shoot-days"
    response = client.post(url, json={"day_number": 1, **body}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _add_camera(client: TestClient, headers: H, project: dict, label: str = "A") -> dict:
    url = f"/api/v1/projects/{project['uuid']}/cameras"
    response = client.post(url, json={"label": label}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _make_roll(
    project: dict, name: str = "A001", camera: str | None = None, day: str | None = None
) -> str:
    with transaction(write=True) as db:
        owner = get_by_uuid(db, Project, project["uuid"])
        offload = Offload(
            project=owner, name=name, source_root=f"/Volumes/{name}", card_format=CardFormat.RED
        )
        db.add(offload)
        columns = camera_columns(CAMERAS.in_project(db, owner, camera))
        put_on_card(db, offload, columns | day_columns(DAYS.in_project(db, owner, day)))
        return offload.uuid


def test_assistant_adds_shoot_days_and_cameras(
    client: TestClient, assistant: H, project: dict
) -> None:
    day = _add_day(client, assistant, project, date="2026-12-07", notes="Exteriors")
    assert day["unit"] == "Main"
    assert day["date"] == "2026-12-07"
    assert day["project_uuid"] == project["uuid"]
    camera = _add_camera(client, assistant, project)
    assert camera["label"] == "A"


def test_viewer_reads_but_cannot_write(client: TestClient, viewer: H, project: dict) -> None:
    base = f"/api/v1/projects/{project['uuid']}"
    assert client.get(f"{base}/shoot-days", headers=viewer).status_code == 200
    assert client.get(f"{base}/cameras", headers=viewer).status_code == 200
    assert client.get(f"{base}/rolls", headers=viewer).status_code == 200
    day = client.post(f"{base}/shoot-days", json={"day_number": 1}, headers=viewer)
    assert day.json()["error"]["details"] == {"required": "shoot_metadata.write"}
    assert client.post(f"{base}/cameras", json={"label": "A"}, headers=viewer).status_code == 403
    roll = _make_roll(project)
    assert client.patch(f"/api/v1/rolls/{roll}", json={}, headers=viewer).status_code == 403


def test_editor_cannot_edit_shoot_metadata(client: TestClient, project: dict) -> None:
    make_user("ed", Role.EDITOR)
    url = f"/api/v1/projects/{project['uuid']}/cameras"
    response = client.post(url, json={"label": "A"}, headers=login(client, "ed"))
    assert response.status_code == 403


def test_duplicate_day_and_label_are_409(client: TestClient, assistant: H, project: dict) -> None:
    _add_day(client, assistant, project)
    _add_day(client, assistant, project, unit="2nd Unit")
    url = f"/api/v1/projects/{project['uuid']}/shoot-days"
    duplicate = client.post(url, json={"day_number": 1}, headers=assistant)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "shoot_day_exists"
    _add_camera(client, assistant, project)
    url = f"/api/v1/projects/{project['uuid']}/cameras"
    duplicate = client.post(url, json={"label": "A"}, headers=assistant)
    assert duplicate.json()["error"]["code"] == "camera_label_taken"


def test_editing_into_a_duplicate_is_409(client: TestClient, assistant: H, project: dict) -> None:
    _add_day(client, assistant, project)
    second = _add_day(client, assistant, project, day_number=2)
    url = f"/api/v1/shoot-days/{second['uuid']}"
    response = client.patch(url, json={"day_number": 1}, headers=assistant)
    assert response.json()["error"]["code"] == "shoot_day_exists"
    _add_camera(client, assistant, project, "A")
    b = _add_camera(client, assistant, project, "B")
    response = client.patch(f"/api/v1/cameras/{b['uuid']}", json={"label": "A"}, headers=assistant)
    assert response.json()["error"]["code"] == "camera_label_taken"


def test_same_label_is_fine_in_another_project(
    client: TestClient, producer: H, assistant: H, project: dict
) -> None:
    body = {"code": "WAH-2026-002", "name": "Other"}
    other = client.post("/api/v1/projects", json=body, headers=producer).json()
    _add_camera(client, assistant, project)
    _add_camera(client, assistant, other)


def test_shoot_day_and_camera_updates_use_if_match(
    client: TestClient, assistant: H, project: dict
) -> None:
    day = _add_day(client, assistant, project)
    url = f"/api/v1/shoot-days/{day['uuid']}"
    ok = client.patch(url, json={"notes": "Rain"}, headers={**assistant, "If-Match": "1"})
    assert ok.json()["version"] == 2
    stale = client.patch(url, json={"notes": "Sun"}, headers={**assistant, "If-Match": "1"})
    assert stale.json()["error"]["code"] == "stale_version"
    camera = _add_camera(client, assistant, project)
    url = f"/api/v1/cameras/{camera['uuid']}"
    ok = client.patch(url, json={"make": "RED"}, headers={**assistant, "If-Match": "1"})
    assert ok.json()["make"] == "RED"


def test_children_of_an_archived_project_are_read_only(
    client: TestClient, producer: H, assistant: H, project: dict
) -> None:
    day = _add_day(client, assistant, project)
    camera = _add_camera(client, assistant, project)
    roll = _make_roll(project)
    client.post(f"/api/v1/projects/{project['uuid']}/archive", headers=producer)
    base = f"/api/v1/projects/{project['uuid']}"
    start = {
        "project": project["uuid"],
        "roll_name": "A002",
        "source_root": "/Volumes/A002",
        "jobs": [{"workflow": None, "destinations": [{"label": "NAS", "kind": "nas"}]}],
        "file_count": 0,
        "bytes": 0,
    }
    attempts = [
        client.post(f"{base}/shoot-days", json={"day_number": 2}, headers=assistant),
        client.post(f"{base}/cameras", json={"label": "B"}, headers=assistant),
        client.patch(f"/api/v1/shoot-days/{day['uuid']}", json={"notes": "x"}, headers=assistant),
        client.patch(f"/api/v1/cameras/{camera['uuid']}", json={"make": "x"}, headers=assistant),
        client.patch(f"/api/v1/rolls/{roll}", json={"camera_uuid": None}, headers=assistant),
        client.post("/api/v1/offloads", json=start, headers=assistant),
    ]
    assert {r.json()["error"]["code"] for r in attempts} == {"project_not_active"}


def test_assistant_assigns_camera_and_day_to_a_roll(
    client: TestClient, assistant: H, admin_headers: H, project: dict
) -> None:
    day = _add_day(client, assistant, project)
    camera = _add_camera(client, assistant, project)
    roll = _make_roll(project)
    body = {"camera_uuid": camera["uuid"], "shoot_day_uuid": day["uuid"]}
    url = f"/api/v1/rolls/{roll}"
    updated = client.patch(url, json=body, headers={**assistant, "If-Match": "1"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["camera_uuid"] == camera["uuid"]
    assert updated.json()["shoot_day_uuid"] == day["uuid"]
    stale = client.patch(url, json={"camera_uuid": None}, headers={**assistant, "If-Match": "1"})
    assert stale.status_code == 409
    audit = client.get(
        f"/api/v1/admin/audit?entity_uuid={roll}&action=roll.update", headers=admin_headers
    ).json()
    assert audit["items"][0]["before_json"] == {"camera_uuid": None, "shoot_day_uuid": None}


def test_roll_cannot_use_another_projects_camera(
    client: TestClient, producer: H, assistant: H, project: dict
) -> None:
    body = {"code": "WAH-2026-002", "name": "Other"}
    other = client.post("/api/v1/projects", json=body, headers=producer).json()
    foreign = _add_camera(client, assistant, other)
    roll = _make_roll(project)
    response = client.patch(
        f"/api/v1/rolls/{roll}", json={"camera_uuid": foreign["uuid"]}, headers=assistant
    )
    assert response.json()["error"]["code"] == "wrong_project"


def test_roll_detail_and_filters(client: TestClient, assistant: H, project: dict) -> None:
    a = _add_camera(client, assistant, project, "A")
    _add_camera(client, assistant, project, "B")
    day = _add_day(client, assistant, project)
    roll = _make_roll(project, "A001", camera=a["uuid"], day=day["uuid"])
    _make_roll(project, "B001")
    detail = client.get(f"/api/v1/rolls/{roll}", headers=assistant).json()
    assert detail["status"] == "registered"
    assert detail["card_format"] == "red"
    base = f"/api/v1/projects/{project['uuid']}/rolls"
    by_camera = client.get(f"{base}?camera={a['uuid']}", headers=assistant).json()
    assert [r["name"] for r in by_camera["items"]] == ["A001"]
    by_day = client.get(f"{base}?shoot_day={day['uuid']}", headers=assistant).json()
    assert [r["name"] for r in by_day["items"]] == ["A001"]
    by_status = client.get(f"{base}?status=secured", headers=assistant).json()
    assert by_status["items"] == []
    page = client.get(f"{base}?limit=1", headers=assistant).json()
    assert [r["name"] for r in page["items"]] == ["B001"]
    rest = client.get(f"{base}?limit=1&cursor={page['next_cursor']}", headers=assistant).json()
    assert [r["name"] for r in rest["items"]] == ["A001"]
    counts = client.get(f"/api/v1/projects/{project['uuid']}", headers=assistant).json()
    assert counts["rolls_total"] == 2
    assert counts["rolls_by_status"]["registered"] == 2


def test_there_is_no_public_roll_create(client: TestClient, assistant: H, project: dict) -> None:
    url = f"/api/v1/projects/{project['uuid']}/rolls"
    response = client.post(url, json={"name": "A001", "card_format": "red"}, headers=assistant)
    assert response.status_code == 405
