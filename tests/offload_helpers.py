"""Shared setup for offload tests: a project, camera, day, workflow and assistant."""

from dataclasses import dataclass

from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select

from tests.conftest import login, make_user
from wah_server.db.engine import transaction
from wah_server.models import Role, StorageRoot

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
    workflow: dict  # studio-wide: .wav and .jpg are ocf too, and ocf goes to path `ocf`
    producer: H
    assistant: H  # with the workstation header


def make_setup(client: TestClient, admin_headers: H) -> Setup:
    make_user("pat", Role.PRODUCER)
    make_user("ash", Role.ASSISTANT)
    with transaction(write=True) as db:
        db.scalars(select(StorageRoot).where(StorageRoot.key == "primary")).one().label = "NAS"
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
    tags = [tag_row("**/*.wav", "ocf"), tag_row("**/*.jpg", "ocf")]
    workflow = add_workflow(client, producer, "camera_card", tags, [copy_row("ocf", "ocf")])
    base = f"/api/v1/projects/{project['uuid']}"
    camera = client.post(f"{base}/cameras", json={"label": "A"}, headers=producer).json()
    day = client.post(f"{base}/shoot-days", json={"day_number": 3}, headers=producer).json()
    assistant = {**login(client, "ash"), "X-WAH-Workstation": ws["uuid"]}
    return Setup(project, camera, day, workflow, producer, assistant)


def tag_row(path: str, asset_type: str | None = None) -> dict:
    """A tag step's row; without an asset type it skips."""
    return {"match": {"path": path}, "asset_type": asset_type, "skip": asset_type is None}


def copy_row(asset_type: str, *path_templates: str, **more: object) -> dict:
    """A copy step's row by tag; without a path template it leaves the files in place."""
    place = {"path_templates": path_templates} if path_templates else {"in_place": True}
    return {"match": {"asset_type": asset_type}, **place, **more}


def add_workflow(
    client: TestClient, producer: H, key: str, tags: list[dict], copies: list[dict], **body: object
) -> dict:
    """A studio-wide workflow with a tag and a copy step."""
    sent = {"key": key, "label": key, "steps": steps(tags, copies), **body}
    response = client.post("/api/v1/workflows", json=sent, headers=producer)
    assert response.status_code == 201, response.text
    return response.json()


def steps(tags: list[dict], copies: list[dict]) -> list[dict]:
    return [{"type": "tag", "rows": tags}, {"type": "copy", "rows": copies}]


def set_steps(client: TestClient, setup: Setup, tags: list[dict], copies: list[dict]) -> None:
    """Replace the steps of the setup's workflow."""
    url = f"/api/v1/workflows/{setup.workflow['uuid']}"
    response = client.patch(url, json={"steps": steps(tags, copies)}, headers=setup.producer)
    assert response.status_code == 200, response.text


DESTINATIONS = [
    {"kind": "locations"},
    {"label": "Shuttle 1", "kind": "shuttle", "volume_path": "/Volumes/SHUTTLE1"},
]


def job_body(workflow: dict | None, **extra: object) -> dict:
    """One copy job of a workflow, or by hand."""
    uuid = workflow["uuid"] if workflow else None
    return {"workflow": uuid, "destinations": DESTINATIONS, **extra}


def start_body(setup: Setup, card: list[tuple[str, int]], **extra: object) -> dict:
    """One copy job, of the setup's workflow, unless `jobs` says otherwise."""
    return {
        "project": setup.project["uuid"],
        "jobs": [job_body(setup.workflow)],
        "roll_name": "A001",
        "camera_uuid": setup.camera["uuid"],
        "shoot_day_uuid": setup.day["uuid"],
        "source_root": "/Volumes/A001",
        "volume_uuid": "VOL-A001",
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
    """Every file's line in the plan of the copy job that takes it, or a skip line; `target` is
    its path in the project folder."""
    folder = f"Projects/{setup.project['code']}/"
    offload = client.get(f"/api/v1/offloads/{uuid}", headers=setup.assistant).json()
    found: dict[str, dict] = {}
    for job in offload["jobs"]:
        page = client.get(f"/api/v1/copy-jobs/{job['uuid']}/plan", headers=setup.assistant).json()
        for line in page["lines"]:
            if line["path"] not in found or line["action"] != "skip":
                on_nas = line["targets"].get("/Volumes/WAH-RAID")
                found[line["path"]] = {**line, "target": on_nas and on_nas.removeprefix(folder)}
    return found


def add_path_template(
    client: TestClient, setup: Setup, key: str, folder: str, **body: object
) -> None:
    """The project's own copy path template; `folder` is whole, `{project_path}/…` included."""
    sent = {"key": key, "label": key, "type": "copy", "folder": folder, **body}
    url = f"/api/v1/projects/{setup.project['uuid']}/path-templates"
    response = client.post(url, json=sent, headers=setup.producer)
    assert response.status_code == 201, response.text


def override_ocf(client: TestClient, setup: Setup, folder: str) -> None:
    """Give the project its own ocf path template; `folder` is whole, like in the API."""
    add_path_template(client, setup, "ocf", folder)
