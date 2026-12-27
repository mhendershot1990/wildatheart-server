"""A small studio for Resolve job tests: a project, shoot days, rolls and secured clips.

Clips are written straight to the database (the offload flow has its own tests), so each
test can say exactly which clips exist, their timecode and how far they were copied.
"""

from dataclasses import dataclass, field

from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import login, make_asset_types, make_user
from wah_server.db.engine import transaction
from wah_server.models import (
    Asset,
    AssetFile,
    AssetStatus,
    AssetType,
    Camera,
    CopyStatus,
    FileRole,
    MetadataStatus,
    Offload,
    PlanState,
    Project,
    Role,
)
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.shoot_columns import (
    camera_columns,
    day_columns,
    put_on_card,
    shoot_columns,
)

H = dict[str, str]
PRESET = {"key": "proxy_nas", "label": "Proxy", "resolve_preset_name": "WAH Proxy"}
OPEN, IMPORT, TIMELINE = {"type": "open_project"}, {"type": "import"}, {"type": "build_timeline"}
SYNC = {"type": "sync_audio", "match": {"asset_type": "audio_original"}, "audio_from": "same_day"}
RENDER = {
    "type": "render",
    "preset": "proxy_nas",
    "asset_type": "proxy",
    "path_template": "proxy",
    "link_as_proxy": True,
}
WORKFLOWS = {
    "ingest_day": [OPEN, IMPORT, SYNC, TIMELINE, RENDER],
    "proxies": [OPEN, IMPORT, RENDER],
}


@dataclass
class Studio:
    client: TestClient
    project: dict
    producer: H
    editor: H  # on the render node, with X-WAH-Workstation
    station: dict  # the render node (the copy-tool workstation)
    days: dict[int, str] = field(default_factory=dict)  # day number → uuid
    workflows: dict[str, str] = field(default_factory=dict)  # key → uuid

    def add_workflow(self, key: str, steps: list[dict], **more: object) -> None:
        body = {"key": key, "label": key, "steps": steps, **more}
        added = self.client.post("/api/v1/workflows", json=body, headers=self.producer)
        assert added.status_code == 201, added.text
        self.workflows[key] = added.json()["uuid"]

    def send(
        self, headers: H | None = None, workflow: str | None = "ingest_day", **body: object
    ) -> dict:
        """Send with a workflow by its key; None: by hand."""
        uuid = self.workflows[workflow] if workflow else None
        payload = {"project": self.project["uuid"], "workflow": uuid, **body}
        response = self.client.post(
            "/api/v1/resolve-jobs", json=payload, headers=headers or self.editor
        )
        return {"status": response.status_code, **response.json()}


def make_studio(client: TestClient, admin_headers: H) -> Studio:
    make_user("pat", Role.PRODUCER)
    make_user("eve", Role.EDITOR)
    make_asset_types("audio_original")
    producer = login(client, "pat")
    node = {"hostname": "dit", "display_name": "DIT", "os": "macos"}
    node |= {"mounts": {"primary": "/Volumes/WAH"}, "is_render_node": True}
    station = client.post("/api/v1/admin/workstations", json=node, headers=admin_headers).json()
    project = client.post(
        "/api/v1/projects", json={"code": "CAP-1", "name": "Grace"}, headers=producer
    ).json()
    base = f"/api/v1/projects/{project['uuid']}"
    days = {}
    for number in (1, 2):
        body = {"day_number": number, "date": f"2026-03-0{number}"}
        days[number] = client.post(f"{base}/shoot-days", json=body, headers=producer).json()["uuid"]
    local = {"key": "edit", "label": "Edit", "kind": "local", "db_type": "disk", "db_name": "WAH"}
    client.post(f"{base}/resolve-projects", json=local, headers=producer)
    client.post("/api/v1/render-presets", json=PRESET, headers=producer)
    editor = {**login(client, "eve"), "X-WAH-Workstation": station["uuid"]}
    studio = Studio(client, project, producer, editor, station, days)
    for key, steps in WORKFLOWS.items():
        studio.add_workflow(key, steps)
    return studio


def add_roll(studio: Studio, name: str, day: int, camera: str) -> None:
    with transaction(write=True) as db:
        project = db.scalars(select(Project).where(Project.uuid == studio.project["uuid"])).one()
        shoot_day = DAYS.in_project(db, project, studio.days[day])
        offload = Offload(project=project, name=name, source_root=f"/Volumes/{name}")
        db.add(offload)
        used = project.find_camera(camera) or Camera(label=camera)
        CAMERAS.save(db, project, used)
        put_on_card(db, offload, day_columns(shoot_day) | camera_columns(used))


@dataclass(frozen=True)
class ClipSpec:
    roll: str
    name: str
    asset_type: str = "ocf"
    start_tc: str | None = "10:00:00:00"
    frames: int | None = 250
    fps: str | None = "25"
    status: AssetStatus = AssetStatus.SECURED
    copy_status: CopyStatus = CopyStatus.SECURED


def add_clip(spec: ClipSpec) -> str:
    """One clip with one essence file under 01_ORIGINALS/<roll>; returns its uuid."""
    with transaction(write=True) as db:
        offload = db.scalars(select(Offload).where(Offload.name == spec.roll)).one()
        asset_type = db.scalars(select(AssetType).where(AssetType.key == spec.asset_type)).one()
        clip = Asset(
            project_id=offload.project_id,
            offload=offload,
            roll=offload.name,
            asset_type=asset_type,
            name=spec.name,
            metadata_status=MetadataStatus.PENDING,
            grouping_rule="generic",
            rule_version=1,
            status=spec.status,
            start_tc=spec.start_tc,
            duration_frames=spec.frames,
            fps=spec.fps,
            **shoot_columns(offload),
        )
        db.add(clip)
        db.flush()
        on_card = _essence(spec, clip)
        db.add(on_card)
        db.flush()
        db.add(_on_nas(spec, on_card))
        db.flush()
        return clip.uuid


def _essence(spec: ClipSpec, clip: Asset) -> AssetFile:
    audio = spec.asset_type != "ocf"
    card_path = f"{spec.name}.{'wav' if audio else 'mov'}"
    return AssetFile(
        project_id=clip.project_id,
        offload_id=clip.offload_id,
        attempt=1,
        asset_id=clip.id,
        card_relative_path=card_path,
        filename=card_path,
        extension=card_path.rpartition(".")[2],
        role=FileRole.AUDIO if audio else FileRole.ESSENCE,
        asset_type=clip.asset_type,
        plan_state=PlanState.PLANNED,
        size_bytes=1000,
        copy_status=spec.copy_status,
    )


def _on_nas(spec: ClipSpec, on_card: AssetFile) -> AssetFile:
    """Its copy in the project folder; only planned while nothing was copied."""
    is_there = spec.copy_status in {CopyStatus.COPIED, CopyStatus.SECURED}
    return AssetFile(
        project_id=on_card.project_id,
        offload_id=on_card.offload_id,
        asset_id=on_card.asset_id,
        source_file_id=on_card.id,
        filename=on_card.filename,
        extension=on_card.extension,
        role=on_card.role,
        asset_type=on_card.asset_type,
        storage_root_id=1,
        path=f"Projects/CAP-1/01_ORIGINALS/{spec.roll}/{on_card.card_relative_path}",
        copy_status=CopyStatus.COPIED if is_there else CopyStatus.EXPECTED,
    )
