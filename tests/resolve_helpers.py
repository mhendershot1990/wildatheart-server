"""A small studio for Resolve job tests: a project, shoot days, rolls and secured clips.

Clips are written straight to the database (the offload flow has its own tests), so each
test can say exactly which clips exist, their timecode and how far they were copied.
"""

from dataclasses import dataclass, field

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.conftest import login, make_asset_types, make_user
from wah_server.db.engine import transaction
from wah_server.models import (
    AssetType,
    Camera,
    Clip,
    ClipStatus,
    CopyStatus,
    FileRole,
    MediaFile,
    Offload,
    PlanState,
    Project,
    Role,
    Roll,
    ShootDay,
)

H = dict[str, str]
SYNC_RECIPE = {
    "key": "ingest_day",
    "label": "Ingest day",
    "steps": [
        {"type": "open_project"},
        {"type": "import"},
        {"type": "sync_audio", "audio_asset_type": "audio_original"},
        {"type": "build_timeline"},
        {"type": "render", "preset": "proxy_nas"},
    ],
}
PROXY_RECIPE = {
    "key": "proxies",
    "label": "Proxies",
    "steps": [
        {"type": "open_project"},
        {"type": "import"},
        {"type": "render", "preset": "proxy_nas"},
    ],
}
PRESET = {
    "key": "proxy_nas",
    "label": "Proxy",
    "resolve_preset_name": "WAH Proxy",
    "asset_type": "proxy",
    "path_profile": "proxy",
    "link_as_proxy": True,
}


@dataclass
class Studio:
    client: TestClient
    project: dict
    producer: H
    editor: H  # on the render node, with X-WAH-Workstation
    station: dict  # the render node (the copy-tool workstation)
    days: dict[int, str] = field(default_factory=dict)  # day number → uuid

    def send(self, headers: H | None = None, **body: object) -> dict:
        payload = {"project": self.project["uuid"], "recipe": "ingest_day", **body}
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
    node |= {"nas_mount_path": "/Volumes/WAH", "is_render_node": True}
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
    for recipe in (SYNC_RECIPE, PROXY_RECIPE):
        assert client.post("/api/v1/job-recipes", json=recipe, headers=producer).status_code == 201
    editor = {**login(client, "eve"), "X-WAH-Workstation": station["uuid"]}
    return Studio(client, project, producer, editor, station, days)


def add_roll(studio: Studio, name: str, day: int, camera: str) -> None:
    with transaction(write=True) as db:
        project = db.scalars(select(Project).where(Project.uuid == studio.project["uuid"])).one()
        shoot_day = db.scalars(select(ShootDay).where(ShootDay.uuid == studio.days[day])).one()
        found = db.scalars(
            select(Camera).where(Camera.project_id == project.id, Camera.label == camera)
        ).first()
        roll = Roll(
            project=project,
            name=name,
            shoot_day=shoot_day,
            camera=found or Camera(project=project, label=camera),
            card_format="generic",
        )
        db.add(Offload(project=project, roll=roll, source_root=f"/Volumes/{name}"))


@dataclass(frozen=True)
class ClipSpec:
    roll: str
    name: str
    asset_type: str = "ocf"
    start_tc: str | None = "10:00:00:00"
    frames: int | None = 250
    fps: str | None = "25"
    status: ClipStatus = ClipStatus.SECURED
    copy_status: CopyStatus = CopyStatus.SECURED


def add_clip(spec: ClipSpec) -> str:
    """One clip with one essence file under 01_ORIGINALS/<roll>; returns its uuid."""
    with transaction(write=True) as db:
        roll = db.scalars(select(Roll).where(Roll.name == spec.roll)).one()
        clip = Clip(
            project_id=roll.project_id,
            roll=roll,
            clip_name=spec.name,
            grouping_rule="generic",
            rule_version=1,
            status=spec.status,
            start_tc=spec.start_tc,
            duration_frames=spec.frames,
            fps=spec.fps,
        )
        db.add(clip)
        db.flush()
        db.add(_essence(db, spec, roll, clip))
        db.flush()
        return clip.uuid


def _essence(db: Session, spec: ClipSpec, roll: Roll, clip: Clip) -> MediaFile:
    audio = spec.asset_type != "ocf"
    card_path = f"{spec.name}.{'wav' if audio else 'mov'}"
    offload = db.scalars(select(Offload).where(Offload.roll_id == roll.id)).one()
    return MediaFile(
        project_id=roll.project_id,
        roll_id=roll.id,
        offload_id=offload.id,
        clip_id=clip.id,
        card_relative_path=card_path,
        relative_path=f"01_ORIGINALS/{spec.roll}/{card_path}",
        filename=card_path,
        extension=card_path.rpartition(".")[2],
        role=FileRole.AUDIO if audio else FileRole.ESSENCE,
        asset_type=db.scalars(select(AssetType).where(AssetType.key == spec.asset_type)).one(),
        plan_state=PlanState.PLANNED,
        size_bytes=1000,
        copy_status=spec.copy_status,
    )
