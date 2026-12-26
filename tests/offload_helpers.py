"""Shared setup for offload tests: a project, camera, day, template and assistant."""

from dataclasses import dataclass

from fastapi.testclient import TestClient
from httpx2 import Response

from tests.conftest import login, make_user
from wah_server.models import Role

H = dict[str, str]
DROP = object()  # pass a key as DROP to leave it out of the start body
RED_CARD = [
    ("A001_C001_0101XX.RDC/A001_C001_0101XX_001.R3D", 1000),
    ("A001_C001_0101XX.RDC/A001_C001_0101XX_002.R3D", 1000),
    ("A001_C001_0101XX.RDC/A001_C001_0101XX.RMD", 10),
    ("SOUND/T001.WAV", 500),
    ("DCIM/IMG_0001.JPG", 50),
    (".DS_Store", 1),
]


@dataclass
class Setup:
    project: dict
    camera: dict
    day: dict
    template: dict  # studio-wide, camera card: .wav and .jpg are ocf
    producer: H
    assistant: H  # with the workstation header


def make_setup(client: TestClient, admin_headers: H) -> Setup:
    make_user("pat", Role.PRODUCER)
    make_user("ash", Role.ASSISTANT)
    producer = login(client, "pat")
    station = {
        "hostname": "dit",
        "display_name": "DIT",
        "os": "macos",
        "mounts": {"primary": "/Volumes/WAH-RAID"},
    }
    ws = client.post("/api/v1/admin/workstations", json=station, headers=admin_headers).json()
    project = client.post(
        "/api/v1/projects", json={"code": "WAH-7", "name": "Seven"}, headers=producer
    ).json()
    rules = [copy_rule("**/*.wav"), copy_rule("**/*.jpg")]
    template = add_template(client, producer, "camera_card", rules=rules)
    base = f"/api/v1/projects/{project['uuid']}"
    camera = client.post(f"{base}/cameras", json={"label": "A"}, headers=producer).json()
    day = client.post(f"{base}/shoot-days", json={"day_number": 3}, headers=producer).json()
    assistant = {**login(client, "ash"), "X-WAH-Workstation": ws["uuid"]}
    return Setup(project, camera, day, template, producer, assistant)


def copy_rule(glob: str, key: str = "ocf", **more: object) -> dict:
    return {"match_glob": glob, "action": "copy", "asset_type": key, **more}


def add_template(client: TestClient, producer: H, key: str, **body: object) -> dict:
    """A studio-wide offload template."""
    sent = {"key": key, "label": key, **body}
    response = client.post("/api/v1/offload-templates", json=sent, headers=producer)
    assert response.status_code == 201, response.text
    return response.json()


def set_rules(client: TestClient, setup: Setup, rules: list[dict]) -> None:
    """Replace the rules of the setup's template."""
    url = f"/api/v1/offload-templates/{setup.template['uuid']}"
    response = client.patch(url, json={"rules": rules}, headers=setup.producer)
    assert response.status_code == 200, response.text


def start_body(setup: Setup, card: list[tuple[str, int]], **extra: object) -> dict:
    return {
        "project": setup.project["uuid"],
        "template": setup.template["uuid"],
        "roll_name": "A001",
        "camera_uuid": setup.camera["uuid"],
        "shoot_day_uuid": setup.day["uuid"],
        "source_root": "/Volumes/A001",
        "volume_uuid": "VOL-A001",
        "destinations": [
            {"label": "NAS", "kind": "nas"},
            {"label": "Shuttle 1", "kind": "shuttle", "volume_path": "/Volumes/SHUTTLE1"},
        ],
        "file_count": len(card),
        "bytes": sum(size for _, size in card),
        **extra,
    }


def start_and_upload(
    client: TestClient, setup: Setup, card: list[tuple[str, int]], **extra: object
) -> dict:
    """POST /offloads and send the manifest in one page. Returns the offload."""
    body = {k: v for k, v in start_body(setup, card, **extra).items() if v is not DROP}
    started = client.post("/api/v1/offloads", json=body, headers=setup.assistant)
    assert started.status_code == 201, started.text
    uuid = started.json()["uuid"]
    lines = [{"path": path, "size": size} for path, size in card]
    page = client.post(
        f"/api/v1/offloads/{uuid}/manifest",
        json={"page": 1, "lines": lines},
        headers=setup.assistant,
    )
    assert page.status_code == 200, page.text
    return started.json()


def commit(client: TestClient, setup: Setup, uuid: str, card: list[tuple[str, int]]) -> Response:
    totals = {"pages": 1, "file_count": len(card), "bytes": sum(s for _, s in card)}
    return client.post(
        f"/api/v1/offloads/{uuid}/manifest/commit", json=totals, headers=setup.assistant
    )


def register(
    client: TestClient, setup: Setup, card: list[tuple[str, int]] = RED_CARD, **extra: object
) -> dict:
    """Start, send the manifest in one page, commit. Returns the commit response."""
    offload = start_and_upload(client, setup, card, **extra)
    committed = commit(client, setup, offload["uuid"], card)
    assert committed.status_code == 200, committed.text
    return committed.json()


def plan_lines(client: TestClient, setup: Setup, uuid: str) -> dict[str, dict]:
    page = client.get(f"/api/v1/offloads/{uuid}/plan", headers=setup.assistant).json()
    return {line["path"]: line for line in page["lines"]}


def add_path_template(
    client: TestClient, setup: Setup, key: str, folder: str, **body: object
) -> None:
    """The project's own copy path template; `folder` is whole, `{project_path}/…` included."""
    sent = {"key": key, "label": key, "type": "copy", "asset_type": key, "folder": folder, **body}
    url = f"/api/v1/projects/{setup.project['uuid']}/path-templates"
    response = client.post(url, json=sent, headers=setup.producer)
    assert response.status_code == 201, response.text


def override_ocf(client: TestClient, setup: Setup, folder: str) -> None:
    """Give the project its own ocf path template; `folder` is whole, like in the API."""
    add_path_template(client, setup, "ocf", folder)
