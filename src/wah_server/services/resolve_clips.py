"""Which clips a Resolve job may use, and what the server knows about them (dev-docs/10)."""

from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import (
    AssetType,
    Clip,
    ClipStatus,
    CopyStatus,
    MediaFile,
    PlanState,
    Project,
    Roll,
)
from wah_server.services.file_status import ESSENCE_ROLES

DONE = {ClipStatus.SECURED, ClipStatus.INDEXED}
PRESENT = {CopyStatus.COPIED, CopyStatus.SECURED, CopyStatus.INDEXED}


@dataclass
class ClipInfo:
    """A clip with its essence files: their paths, copy statuses and asset types."""

    clip: Clip
    files: list[str] = field(default_factory=list)  # relative to the project folder
    statuses: set[CopyStatus] = field(default_factory=set)
    asset_types: set[str] = field(default_factory=set)
    bin: str = ""

    @property
    def renderable(self) -> bool:
        """Secured, or partial with every planned essence file already copied."""
        if self.clip.status in DONE:
            return True
        partial = self.clip.status is ClipStatus.PARTIAL
        return partial and bool(self.statuses) and self.statuses <= PRESENT

    @property
    def recorder(self) -> str:
        """A recorder is its roll's camera (e.g. `SND`), else the roll itself."""
        roll = self.clip.roll
        return roll.camera.label if roll.camera is not None else roll.name

    @property
    def day_id(self) -> int | None:
        return self.clip.roll.shoot_day_id


def selected_clips(
    db: Session, project: Project, clip_uuids: list[str], roll_uuids: list[str]
) -> list[ClipInfo]:
    """The clips named plus every clip of the rolls named, all in `project` (else 422)."""
    stmt = select(Clip).where(Clip.uuid.in_(clip_uuids) | Clip.roll.has(Roll.uuid.in_(roll_uuids)))
    clips = list(db.scalars(stmt))
    found = {c.uuid for c in clips} | {c.roll.uuid for c in clips}
    unknown = sorted(set(clip_uuids + roll_uuids) - found)
    if unknown:
        raise AppError(404, "not_found", "Unknown clips or rolls.", {"unknown": unknown})
    foreign = sorted(c.uuid for c in clips if c.project_id != project.id)
    if foreign:
        raise AppError(422, "wrong_project", "Clips from another project.", {"clips": foreign})
    return describe(db, clips)


def day_clips(db: Session, project: Project, day_id: int, asset_type: str) -> list[ClipInfo]:
    """A shoot day's clips of one asset type (e.g. its recorders' audio)."""
    typed = select(MediaFile.clip_id).where(MediaFile.asset_type.has(AssetType.key == asset_type))
    stmt = select(Clip).where(
        Clip.project_id == project.id,
        Clip.roll.has(Roll.shoot_day_id == day_id),
        Clip.id.in_(typed),
    )
    return describe(db, list(db.scalars(stmt)))


def describe(db: Session, clips: list[Clip]) -> list[ClipInfo]:
    """Attach each clip's planned essence files (paths, statuses, types) and its bin."""
    infos = {clip.id: ClipInfo(clip) for clip in clips}
    stmt = select(MediaFile).where(
        MediaFile.clip_id.in_(infos.keys()),
        MediaFile.role.in_(ESSENCE_ROLES),
        MediaFile.plan_state != PlanState.NOT_PLANNED,
    )
    for media in db.scalars(stmt.order_by(MediaFile.id)):
        info = infos[media.clip_id or 0]
        info.statuses.add(media.copy_status)
        info.asset_types.add(media.asset_type_key)
        if media.relative_path is not None:
            info.files.append(media.relative_path)
            info.bin = info.bin or _bin(media)
    return sorted(infos.values(), key=lambda i: (i.clip.roll.name, i.clip.clip_name))


def require_renderable(infos: list[ClipInfo]) -> None:
    """422 naming every clip that isn't safely copied yet."""
    blocked = [i.clip for i in infos if not i.renderable]
    if blocked:
        names = ", ".join(c.clip_name for c in blocked[:5])
        raise AppError(
            422,
            "clips_not_renderable",
            f"Not secured yet (or essence files missing): {names}",
            {"clips": [{"uuid": c.uuid, "status": c.status.value} for c in blocked]},
        )


def by_day(infos: list[ClipInfo]) -> dict[int, list[ClipInfo]]:
    """Clips grouped by their roll's shoot day; 422 for clips without one."""
    without = [i.clip.uuid for i in infos if i.day_id is None]
    if without:
        raise AppError(
            422,
            "no_shoot_day",
            "Some clips' rolls have no shoot day; set it first.",
            {"clips": without},
        )
    grouped: dict[int, list[ClipInfo]] = defaultdict(list)
    for info in infos:
        grouped[info.day_id or 0].append(info)
    return dict(sorted(grouped.items()))


def _bin(media: MediaFile) -> str:
    """The card's folder under the project: the planned path minus the card-relative part."""
    relative = media.relative_path or ""
    if relative.endswith(media.card_relative_path):
        return relative[: -len(media.card_relative_path)].rstrip("/")
    return relative.rpartition("/")[0]
