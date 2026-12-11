"""Shared setup for offload tests: a project, camera, day, workstation and assistant."""

from dataclasses import dataclass

from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from wah_server.models import Role

H = dict[str, str]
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
        "nas_mount_path": "/Volumes/WAH-RAID",
    }
    ws = client.post("/api/v1/admin/workstations", json=station, headers=admin_headers).json()
    project = client.post(
        "/api/v1/projects", json={"code": "WAH-7", "name": "Seven"}, headers=producer
    ).json()
    base = f"/api/v1/projects/{project['uuid']}"
    camera = client.post(f"{base}/cameras", json={"label": "A"}, headers=producer).json()
    day = client.post(f"{base}/shoot-days", json={"day_number": 3}, headers=producer).json()
    assistant = {**login(client, "ash"), "X-WAH-Workstation": ws["uuid"]}
    return Setup(project, camera, day, producer, assistant)


def start_body(setup: Setup, card: list[tuple[str, int]], **extra: object) -> dict:
    return {
        "project": setup.project["uuid"],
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


def register(
    client: TestClient, setup: Setup, card: list[tuple[str, int]] = RED_CARD, **extra: object
) -> dict:
    """Start, send the manifest in one page, commit. Returns the commit response."""
    started = client.post(
        "/api/v1/offloads", json=start_body(setup, card, **extra), headers=setup.assistant
    )
    assert started.status_code == 201, started.text
    uuid = started.json()["uuid"]
    lines = [{"path": path, "size": size} for path, size in card]
    page = client.post(
        f"/api/v1/offloads/{uuid}/manifest",
        json={"page": 1, "lines": lines},
        headers=setup.assistant,
    )
    assert page.status_code == 200, page.text
    totals = {"pages": 1, "file_count": len(card), "bytes": sum(s for _, s in card)}
    committed = client.post(
        f"/api/v1/offloads/{uuid}/manifest/commit", json=totals, headers=setup.assistant
    )
    assert committed.status_code == 200, committed.text
    return committed.json()
