"""Turning a grouped card into a copy plan (dev-docs/03 Copy plans).

Rules, overrides and exclusions apply per clip, never per file, so a camera clip is never
split, and each clip keeps its card-relative structure under the folder its profile resolves
to. Precedence: exclusion (skip) > profile override > copy rules > default ocf. The `as_is`
layout skips all but exclusions: every clip goes to the same folder, in the source's shape.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath

from sqlalchemy.orm import Session

from wah_server.models import (
    AssetType,
    Camera,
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
from wah_server.services.asset_types import get_active_type
from wah_server.services.clip_grouping import ClipGroup, Grouping
from wah_server.services.copy_rules import effective_rules
from wah_server.services.path_profiles import OCF, effective_profile
from wah_server.services.plan_exclusions import Exclusions
from wah_server.services.plan_folders import FolderResolver, offload_values
from wah_server.services.plan_overrides import Overrides

STATES = {
    PlanAction.COPY: PlanState.PLANNED,
    PlanAction.SKIP: PlanState.NOT_PLANNED,
    PlanAction.IN_PLACE: PlanState.IN_PLACE,
}


@dataclass(frozen=True)
class PlanInputs:
    """Everything besides the card that decides a plan: the roll's details and the layout."""

    roll_name: str | None
    camera: Camera | None
    day: ProjectDay | None
    layout: OffloadLayout = OffloadLayout.RULES
    as_is_folder: str | None = None
    excluded: frozenset[str] = frozenset()
    overrides: Mapping[str, str] = field(default_factory=dict)  # card path → profile key


@dataclass(frozen=True)
class Decision:
    state: PlanState
    asset_type: AssetType
    rule: CopyRule | None
    profile: PathProfile | None
    folder: str | None  # target folder for planned files ("" = the project root itself)
    source: PlanSource = PlanSource.RULE


@dataclass
class OverrideHit:
    """What one override entry governs: its decision and the card paths of its clips."""

    decision: Decision
    clips: int
    paths: list[str]


@dataclass(frozen=True)
class Plan:
    clips: list[tuple[ClipGroup, Decision]]
    loose: dict[str, Decision]  # files without a clip, by card path
    missing: dict[str, set[str]] = field(default_factory=dict)  # variable → profile keys
    overridden: dict[str, OverrideHit] = field(default_factory=dict)  # by override path


def target_path(folder: str | None, path: str) -> str:
    """A planned file's path under the project root."""
    return f"{folder}/{path}" if folder else path


def plan_files(plan: Plan) -> Iterator[tuple[str, Decision]]:
    """Every file of the plan with its decision."""
    for clip, decision in plan.clips:
        for path, _ in clip.members:
            yield path, decision
    yield from plan.loose.items()


def build_plan(db: Session, project: Project, inputs: PlanInputs, grouping: Grouping) -> Plan:
    """Decide every clip's fate: exclusions, then overrides, then rules, then the default."""
    excluded = Exclusions(inputs.excluded)
    if inputs.layout is OffloadLayout.AS_IS:
        return _as_is_plan(db, inputs.as_is_folder or "", grouping, excluded)
    decider = _Decider(db, project, inputs)
    overrides = Overrides(inputs.overrides)
    plan = Plan(clips=[], loose={})
    for clip in grouping.clips:
        rule = decider.match(clip, grouping.card_format)
        entry = overrides.for_clip(clip)
        if excluded.covers_clip(clip):
            decision = decider.skipped(rule)
        elif entry is not None:
            decision = decider.override(entry)
            _note_override(plan, entry, decision, [p for p, _ in clip.members], clips=1)
        else:
            decision = decider.decide(rule)
        plan.clips.append((clip, decision))
    for path in grouping.loose:
        plan.loose[path] = _loose_decision(decider, excluded, overrides, plan, path)
    plan.missing.update(decider.folders.missing)
    return plan


def _loose_decision(
    decider: _Decider, excluded: Exclusions, overrides: Overrides, plan: Plan, path: str
) -> Decision:
    if excluded.covers(path):
        return decider.skipped(None)
    entry = overrides.for_path(path)
    if entry is None:
        return decider.decide(None)
    decision = decider.override(entry)
    _note_override(plan, entry, decision, [path], clips=0)
    return decision


def _note_override(
    plan: Plan, entry: str, decision: Decision, paths: list[str], clips: int
) -> None:
    hit = plan.overridden.setdefault(entry, OverrideHit(decision, 0, []))
    hit.clips += clips
    hit.paths.extend(paths)


def _as_is_plan(db: Session, folder: str, grouping: Grouping, excluded: Exclusions) -> Plan:
    """Every clip to `folder/<card path>`. System files (.DS_Store…) aren't copied: two
    drives' would collide at the same project path."""
    ocf = get_active_type(db, OCF)
    copy = Decision(PlanState.PLANNED, ocf, None, None, folder, PlanSource.DEFAULT)
    skip = Decision(PlanState.NOT_PLANNED, ocf, None, None, None, PlanSource.DEFAULT)
    clips = [(c, skip if excluded.covers_clip(c) else copy) for c in grouping.clips]
    loose = {
        path: skip if role is FileRole.SYSTEM or excluded.covers(path) else copy
        for path, role in grouping.loose.items()
    }
    return Plan(clips=clips, loose=loose)


class _Decider:
    """One decision per rule (None = the built-in default), folders resolved only when used."""

    def __init__(self, db: Session, project: Project, inputs: PlanInputs) -> None:
        self.db = db
        self.project = project
        self.rules = effective_rules(db, project)
        self.ocf = get_active_type(db, OCF)
        values = offload_values(db, project, inputs.roll_name, inputs.camera, inputs.day)
        self.folders = FolderResolver(project, values)
        self.cache: dict[int | None, Decision] = {}
        self.overrides = inputs.overrides
        self.override_cache: dict[str, Decision] = {}

    def match(self, clip: ClipGroup, card_format: str) -> CopyRule | None:
        return next((r for r in self.rules if _matches(r, clip, card_format)), None)

    def skipped(self, rule: CopyRule | None) -> Decision:
        """Excluded by the user: registered with its rule's type, never copied."""
        asset_type = rule.asset_type if rule else self.ocf
        source = PlanSource.RULE if rule else PlanSource.DEFAULT
        return Decision(PlanState.NOT_PLANNED, asset_type, rule, None, None, source)

    def override(self, entry: str) -> Decision:
        """Copy into the profile the user picked for `entry`, typed as that profile's asset."""
        key = self.overrides[entry]
        if key not in self.override_cache:
            profile = effective_profile(self.db, self.project, key)
            folder = self.folders.resolve(profile)
            asset_type = profile.asset_type or self.ocf  # ensure_usable refuses folder-only
            decision = Decision(PlanState.PLANNED, asset_type, None, profile, folder)
            self.override_cache[key] = replace(decision, source=PlanSource.OVERRIDE)
        return self.override_cache[key]

    def decide(self, rule: CopyRule | None) -> Decision:
        key = rule.id if rule else None
        if key not in self.cache:
            self.cache[key] = self._decision(rule)
        return self.cache[key]

    def _decision(self, rule: CopyRule | None) -> Decision:
        if rule is None:  # the default: copy as ocf
            profile = effective_profile(self.db, self.project, OCF)
            folder = self.folders.resolve(profile)
            return Decision(PlanState.PLANNED, self.ocf, None, profile, folder, PlanSource.DEFAULT)
        profile = (
            effective_profile(self.db, self.project, rule.path_profile_key)
            if rule.path_profile_key
            else None
        )
        copies = rule.action is PlanAction.COPY
        folder = self.folders.resolve(profile) if copies and profile is not None else None
        return Decision(STATES[rule.action], rule.asset_type, rule, profile, folder)


def _matches(rule: CopyRule, clip: ClipGroup, card_format: str) -> bool:
    if rule.match_card_format is not None and rule.match_card_format.value != card_format:
        return False
    if rule.match_role is not None and rule.match_role is not clip.role:
        return False
    if rule.match_glob is None:
        return True
    pattern = rule.match_glob.lower()
    return any(PurePosixPath(path.lower()).full_match(pattern) for path, _ in clip.members)
