"""Turning a grouped source into a copy plan (dev-docs/03 Copy plans).

First what each asset is, then where it goes. The asset type is the user's tag, else a copy
rule's (Camera card only), else automatic for camera files. Anything else stays untagged and
stops the commit. Everything is decided per asset, never per file, so a clip is never split.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath

from sqlalchemy.orm import Session

from wah_server.models import (
    AssetType,
    Camera,
    CardFormat,
    CopyRule,
    FileRole,
    OffloadLayout,
    PathProfile,
    PlanAction,
    PlanSource,
    PlanState,
    Project,
    ProjectDay,
)
from wah_server.models.assets import CARD_EXTRAS, OCF_SIDECAR
from wah_server.schemas.tags import FileTag
from wah_server.services.asset_types import get_active_type
from wah_server.services.clip_grouping import ClipGroup, Grouping, container, is_camera_clip
from wah_server.services.copy_rules import effective_rules
from wah_server.services.path_profiles import OCF
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.plan_exclusions import Exclusions
from wah_server.services.plan_folders import Missing, ShotWith
from wah_server.services.plan_places import (
    CardDetails,
    FolderChoice,
    Places,
    outer,
    roll_from_folder,
)
from wah_server.services.plan_tags import Covering, TagLookup

STATES = {
    PlanAction.COPY: PlanState.PLANNED,
    PlanAction.SKIP: PlanState.NOT_PLANNED,
    PlanAction.IN_PLACE: PlanState.IN_PLACE,
}


@dataclass(frozen=True)
class PlanInputs:
    """Everything besides the files that decides a plan: the card's details and the user's."""

    roll_name: str | None
    camera: Camera | None
    day: ProjectDay | None
    layout: OffloadLayout = OffloadLayout.RULES
    as_is_folder: str | None = None
    excluded: frozenset[str] = frozenset()
    tags: Mapping[str, FileTag] = field(default_factory=dict)

    @property
    def mixed(self) -> bool:
        """The source may hold several camera formats, not one card's."""
        return self.layout is not OffloadLayout.RULES


@dataclass(frozen=True)
class Decision:
    state: PlanState
    asset_type: AssetType | None  # None: untagged, which only skipped files may be
    source: PlanSource | None
    shot: ShotWith
    rule: CopyRule | None = None
    profile: PathProfile | None = None
    folder: str | None = None  # target folder for planned files ("" = the project root itself)
    dropped: str = ""  # the source folder left out of the target path
    tag_path: str | None = None  # the longest tagged path covering it


@dataclass(frozen=True)
class PlannedFile:
    path: str
    role: FileRole
    asset_type: AssetType | None
    decision: Decision

    @property
    def target(self) -> str | None:
        """Its path under the project root; None if it isn't copied or a value is missing."""
        folder = self.decision.folder
        if self.decision.state is not PlanState.PLANNED or folder is None:
            return None
        kept = self.path.removeprefix(f"{self.decision.dropped}/")
        return f"{folder}/{kept}" if folder else kept


@dataclass(frozen=True)
class Plan:
    clips: list[tuple[ClipGroup, Decision]]
    loose: list[PlannedFile]
    sidecar_type: AssetType
    missing: dict[str, Missing]  # by variable
    folder_choices: dict[str, FolderChoice]  # by asset type

    def clip_files(self, clip: ClipGroup, decision: Decision) -> Iterator[PlannedFile]:
        """A clip's files. The sidecars of a camera original have a type of their own."""
        kind = decision.asset_type
        sidecar = self.sidecar_type if kind is not None and kind.key == OCF else kind
        for path, role in clip.members:
            yield PlannedFile(path, role, sidecar if role is FileRole.SIDECAR else kind, decision)

    def files(self) -> Iterator[PlannedFile]:
        """Every file of the source."""
        for clip, decision in self.clips:
            yield from self.clip_files(clip, decision)
        yield from self.loose


def build_plan(db: Session, project: Project, inputs: PlanInputs, grouping: Grouping) -> Plan:
    """Decide what every asset is and where it goes."""
    decider = _Decider(db, project, inputs, grouping)
    clips = [(clip, decider.clip(clip)) for clip in grouping.clips]
    extras = get_active_type(db, CARD_EXTRAS)
    loose = [
        PlannedFile(path, role, extras, decider.loose(path, extras))
        for path, role in grouping.loose.items()
    ]
    return Plan(
        clips=clips,
        loose=loose,
        sidecar_type=get_active_type(db, OCF_SIDECAR),
        missing=decider.places.folders.missing,
        folder_choices=decider.places.choices,
    )


class _Decider:
    def __init__(
        self, db: Session, project: Project, inputs: PlanInputs, grouping: Grouping
    ) -> None:
        self.db = db
        self.inputs = inputs
        self.grouping = grouping
        self.is_card = inputs.layout is OffloadLayout.RULES
        self.rules = effective_rules(db, project) if self.is_card else []
        self.tags = TagLookup(inputs.tags)
        self.excluded = Exclusions(inputs.excluded)
        self.places = Places(db, project)
        self.types: dict[str, AssetType] = {}
        self.card = CardDetails(
            inputs.roll_name,
            inputs.camera,
            inputs.day,
            cameras={c.uuid: c for c in CAMERAS.entries(project)},
            days={d.uuid: d for d in DAYS.entries(project)},
        )

    def clip(self, clip: ClipGroup) -> Decision:
        """The user's tag, else the first matching rule, else what's automatic."""
        paths = [path for path, _ in clip.members]
        cover = self.tags.covering(paths)
        tagged = cover.text("asset_type")
        rule = None if tagged else self._rule(clip)
        key, source = self._type(clip, tagged, rule)
        state = STATES[rule.action] if rule else PlanState.PLANNED
        if self.excluded.covers_clip(clip):
            state = PlanState.NOT_PLANNED
        box = container(paths[0], clip.rule, self.grouping.card_roots)
        asset_type = self._asset_type(key) if key else None
        decision = Decision(state, asset_type, source, self._shot(cover, box), rule)
        return self._placed(decision, cover, box)

    def loose(self, path: str, extras: AssetType) -> Decision:
        """A card's index files go with its clips. Clutter only does on a whole card: two
        drives' .DS_Store would claim the same place."""
        cover = self.tags.covering([path])
        skip = self.excluded.covers(path) or (not self.is_card and path in self.grouping.clutter)
        state = PlanState.NOT_PLANNED if skip else PlanState.PLANNED
        box = container(path, "", self.grouping.card_roots)
        shot = self._shot(cover, box)
        tagged = cover.text("asset_type")
        goes_with = self._asset_type(tagged) if tagged else extras
        source = PlanSource.TAG if tagged else PlanSource.AUTOMATIC
        decision = Decision(state, goes_with, source, shot)
        return self._placed(decision, cover, box)

    def _rule(self, clip: ClipGroup) -> CopyRule | None:
        found = self.grouping.card_format
        return next((r for r in self.rules if _matches(r, clip, found)), None)

    def _type(
        self, clip: ClipGroup, tagged: str | None, rule: CopyRule | None
    ) -> tuple[str | None, PlanSource | None]:
        if tagged:
            return tagged, PlanSource.TAG
        if rule:
            return rule.asset_type_key, PlanSource.RULE
        automatic = self._automatic(clip)
        return automatic, PlanSource.AUTOMATIC if automatic else None

    def _automatic(self, clip: ClipGroup) -> str | None:
        """Camera originals anywhere. On a card, also its other video and its own files."""
        if is_camera_clip(clip) or (self.is_card and clip.role is FileRole.ESSENCE):
            return OCF
        known_card = self.is_card and self.grouping.card_format != CardFormat.GENERIC
        return CARD_EXTRAS if known_card and clip.role is FileRole.OTHER else None

    def _asset_type(self, key: str) -> AssetType:
        if key not in self.types:
            self.types[key] = get_active_type(self.db, key)
        return self.types[key]

    def _shot(self, cover: Covering, box: str) -> ShotWith:
        if self.is_card:
            return self.card.with_tag(cover, self.card.roll)
        return self.card.with_tag(cover, roll_from_folder(cover, box, self.card.roll))

    def _placed(self, decision: Decision, cover: Covering, box: str) -> Decision:
        """The decision with its folder, if it is copied and has a type."""
        decision = replace(decision, tag_path=cover.entry)
        if decision.state is not PlanState.PLANNED or decision.asset_type is None:
            return decision
        if self.inputs.layout is OffloadLayout.AS_IS:
            return replace(decision, folder=self.inputs.as_is_folder or "")
        where = cover.entry or box
        profile = self.places.profile(decision.asset_type, decision.rule, cover, where)
        if profile is None:
            return decision
        needs = None if self.is_card and cover.entry is None else where
        folder = self.places.folders.resolve(profile, decision.shot, needs)
        dropped = "" if self.is_card else outer(cover.keep_from, box)
        return replace(decision, profile=profile, folder=folder, dropped=dropped)


def _matches(rule: CopyRule, clip: ClipGroup, card_format: str) -> bool:
    if rule.match_card_format is not None and rule.match_card_format.value != card_format:
        return False
    if rule.match_role is not None and rule.match_role is not clip.role:
        return False
    if rule.match_glob is None:
        return True
    pattern = rule.match_glob.lower()
    return any(PurePosixPath(path.lower()).full_match(pattern) for path, _ in clip.members)
