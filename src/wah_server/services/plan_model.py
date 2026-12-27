"""What a copy plan is made from and made of (dev-docs/03 Copy plans)."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field

from wah_server.models import (
    AssetType,
    Camera,
    FileRole,
    PathTemplate,
    PlanSource,
    PlanState,
    ProjectDay,
)
from wah_server.models.config_bodies import WorkflowBody
from wah_server.models.config_bodies.workflows import CopyRow, TagRow
from wah_server.schemas.tags import FileTag
from wah_server.services.clip_grouping import ClipGroup
from wah_server.services.plan_folders import Missing, ShotWith


@dataclass(frozen=True)
class PlanInputs:
    """Everything besides the files that decides a plan: the card's details and the user's."""

    roll_name: str | None
    camera: Camera | None
    day: ProjectDay | None
    user: str | None  # who asks for the plan
    workflows: Mapping[str, WorkflowBody] = field(default_factory=dict)  # by uuid
    copy_rows: tuple[CopyRow, ...] = ()  # the user's own
    excluded: frozenset[str] = frozenset()
    tags: Mapping[str, FileTag] = field(default_factory=dict)
    # Per job (its workflow, null: by hand), the path templates picked for its shuttle drives.
    drive_paths: Mapping[str | None, tuple[str, ...]] = field(default_factory=dict)


TAKEN = {PlanState.PLANNED, PlanState.IN_PLACE}  # by a copy job


@dataclass(frozen=True)
class Place:
    """A folder an asset goes to."""

    path_template: PathTemplate
    folder: str | None  # from the top of the location or drive; None: a value is missing
    dropped: str  # the source folder left out of the path
    on_drive: bool = False

    def target(self, path: str) -> str | None:
        """Where a file of the asset goes; None while a value is missing."""
        if self.folder is None:
            return None
        kept = path.removeprefix(f"{self.dropped}/")
        return f"{self.folder}/{kept}" if self.folder else kept


@dataclass(frozen=True)
class Take:
    """What one copy job does with an asset. No places: it stays where it is, or needs a path."""

    workflow: str | None  # null: by hand
    copy_row: CopyRow | None
    places: tuple[Place, ...] = ()  # one per location
    drive_places: tuple[Place, ...] = ()  # for the drives with a path template of their own


@dataclass(frozen=True)
class Decision:
    state: PlanState
    asset_type: AssetType | None  # None: untagged, which only skipped files may be
    source: PlanSource | None
    shot: ShotWith
    takes: tuple[Take, ...] = ()  # empty: no job takes it
    clash: tuple[str, ...] = ()  # the workflows that all want it
    tag_row: TagRow | None = None  # the workflow's row that tagged or skipped it
    tag_path: str | None = None  # the longest tagged path covering it


@dataclass(frozen=True)
class PlannedFile:
    path: str
    role: FileRole
    asset_type: AssetType | None
    decision: Decision


@dataclass(frozen=True)
class PlannedClip:
    group: ClipGroup
    decision: Decision
    sidecar_type: AssetType | None

    def files(self) -> Iterator[PlannedFile]:
        """Its files; the sidecars can have a tag of their own."""
        for path, role in self.group.members:
            is_sidecar = role is FileRole.SIDECAR
            kind = self.sidecar_type if is_sidecar else self.decision.asset_type
            yield PlannedFile(path, role, kind, self.decision)


@dataclass(frozen=True)
class Plan:
    clips: list[PlannedClip]
    loose: list[PlannedFile]
    missing: dict[str, Missing]  # by variable

    def files(self) -> Iterator[PlannedFile]:
        """Every file of the source."""
        for clip in self.clips:
            yield from clip.files()
        yield from self.loose
