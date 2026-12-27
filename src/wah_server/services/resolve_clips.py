"""Which clips a Resolve job may use, and what the server knows about them (dev-docs/10)."""

from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import (
    Asset,
    AssetFile,
    AssetStatus,
    FileRole,
    Offload,
    PlanState,
    Project,
    ProjectDay,
)
from wah_server.models.config_bodies.matching import Match
from wah_server.models.media import is_clip
from wah_server.services.clip_grouping import ClipGroup, card_roots, container
from wah_server.services.file_places import copies_to_use, is_there, shown_path
from wah_server.services.file_status import ESSENCE_ROLES
from wah_server.services.plan_rows import clip_subject, matches
from wah_server.services.shoot_columns import shot_on

type DayKey = tuple[int, str]  # day number and unit

COPIED = {AssetStatus.SECURED, AssetStatus.PARTIAL}


@dataclass
class ClipInfo:
    """A clip with its essence files: their paths on the card, and their copies on locations."""

    clip: Asset
    copies: list[AssetFile] = field(default_factory=list)  # those that are there
    on_card: list[tuple[str, FileRole]] = field(default_factory=list)
    bin: str = ""

    @property
    def renderable(self) -> bool:
        """Every planned essence file has a copy on a location, and none has a problem."""
        has_copies = bool(self.copies) and len(self.copies) == len(self.on_card)
        return has_copies and self.clip.status in COPIED

    @property
    def is_audio(self) -> bool:
        return bool(self.on_card) and all(role is FileRole.AUDIO for _, role in self.on_card)

    def fits(self, match: Match | None) -> bool:
        """Whether a step with this match works on the clip."""
        if match is None:
            return True
        if not self.on_card:
            return False
        clip = ClipGroup(self.clip.name, self.clip.grouping_rule or "", self.on_card)
        return matches(match, clip_subject(clip).tagged(self.clip.asset_type_key))

    @property
    def recorder(self) -> str:
        """A recorder is its camera (e.g. `SND`), else the roll itself."""
        return self.clip.camera_label or self.clip.roll_name

    @property
    def day_key(self) -> DayKey | None:
        if self.clip.project_day is None or self.clip.unit is None:
            return None
        return self.clip.project_day, self.clip.unit


def selected_clips(
    db: Session, project: Project, clip_uuids: list[str], roll_uuids: list[str]
) -> list[ClipInfo]:
    """The clips named plus every clip of the rolls named, all in `project` (else 422)."""
    named = Asset.uuid.in_(clip_uuids) | Asset.offload.has(Offload.uuid.in_(roll_uuids))
    stmt = select(Asset).where(is_clip(), named)
    clips = list(db.scalars(stmt))
    found = {c.uuid for c in clips} | {c.offload_uuid for c in clips}
    unknown = sorted(set(clip_uuids + roll_uuids) - found)
    if unknown:
        raise AppError(404, "not_found", "Unknown clips or rolls.", {"unknown": unknown})
    foreign = sorted(c.uuid for c in clips if c.project_id != project.id)
    if foreign:
        raise AppError(422, "wrong_project", "Clips from another project.", {"clips": foreign})
    return describe(db, clips)


def day_clips(db: Session, project: Project, day: ProjectDay) -> list[ClipInfo]:
    """Every clip of a shoot day."""
    stmt = select(Asset).where(Asset.project_id == project.id, shot_on(Asset, day), is_clip())
    return describe(db, list(db.scalars(stmt)))


def describe(db: Session, clips: list[Asset]) -> list[ClipInfo]:
    """Attach each clip's planned essence files, their copies and its bin."""
    if not clips:
        return []
    project = clips[0].project
    infos = {clip.id: ClipInfo(clip) for clip in clips}
    stmt = select(AssetFile).where(
        AssetFile.asset_id.in_(infos.keys()),
        AssetFile.role.in_(ESSENCE_ROLES),
        AssetFile.source_file_id.is_(None),
        AssetFile.plan_state != PlanState.NOT_PLANNED,
    )
    files = list(db.scalars(stmt.order_by(AssetFile.id)))
    copies = copies_to_use(db, project, [file.id for file in files])
    for media in files:
        info, copy = infos[media.asset_id], copies.get(media.id)
        on_card = media.card_relative_path or ""
        info.on_card.append((on_card, media.role))
        if copy is None:
            continue
        info.bin = info.bin or _bin(
            shown_path(project, copy), on_card, info.clip.grouping_rule or ""
        )
        if is_there(copy):
            info.copies.append(copy)
    return sorted(infos.values(), key=lambda i: (i.clip.roll_name, i.clip.name))


def require_renderable(infos: list[ClipInfo]) -> None:
    """422 naming every clip that isn't safely copied yet."""
    blocked = [i.clip for i in infos if not i.renderable]
    if blocked:
        names = ", ".join(c.name for c in blocked[:5])
        raise AppError(
            422,
            "clips_not_renderable",
            f"Not copied to a location yet, or with a problem: {names}",
            {"clips": [{"uuid": c.uuid, "status": c.status.value} for c in blocked]},
        )


def by_day(infos: list[ClipInfo]) -> dict[DayKey, list[ClipInfo]]:
    """Clips grouped by their shoot day; 422 for clips without one."""
    without = [i.clip.uuid for i in infos if i.day_key is None]
    if without:
        raise AppError(
            422,
            "no_shoot_day",
            "Some clips have no shoot day; set it first.",
            {"clips": without},
        )
    grouped: dict[DayKey, list[ClipInfo]] = defaultdict(list)
    for info in infos:
        if info.day_key is not None:
            grouped[info.day_key].append(info)
    return dict(sorted(grouped.items()))


def _bin(relative: str, on_card: str, rule: str) -> str:
    """The card's folder under the project, or `<location>/<folder>`: the copy's path minus the
    card-relative part. A sorted file kept less of its path: the folder its clip was put in."""
    if on_card and relative.endswith(on_card):
        return relative[: -len(on_card)].rstrip("/")
    return container(relative, rule, card_roots([relative]))
