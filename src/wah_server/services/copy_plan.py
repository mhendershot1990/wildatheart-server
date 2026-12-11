"""Turning a grouped card into a copy plan (dev-docs/03 Copy plans).

Rules are evaluated per clip, never per file, so a camera clip is never split, and each
clip keeps its card-relative structure under the folder its profile resolves to.
"""

from dataclasses import dataclass
from datetime import UTC
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    AssetType,
    CopyRule,
    PathProfile,
    PlanAction,
    PlanState,
    ProfileScope,
    Project,
    Roll,
)
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.services.asset_types import get_active_type
from wah_server.services.clip_grouping import ClipGroup, Grouping
from wah_server.services.copy_rules import effective_rules
from wah_server.services.path_profiles import OCF, effective_profile
from wah_server.services.project_variables import check_used, day_values, project_values
from wah_server.templates import fill, template_fields

STATES = {
    PlanAction.COPY: PlanState.PLANNED,
    PlanAction.SKIP: PlanState.NOT_PLANNED,
    PlanAction.IN_PLACE: PlanState.IN_PLACE,
}


@dataclass(frozen=True)
class Decision:
    state: PlanState
    asset_type: AssetType
    rule: CopyRule | None
    profile: PathProfile | None
    folder: str | None  # resolved profile folder for planned files


@dataclass(frozen=True)
class Plan:
    clips: list[tuple[ClipGroup, Decision]]
    loose: Decision  # system/unknown files follow the default rule


def build_plan(db: Session, project: Project, roll: Roll, grouping: Grouping) -> Plan:
    """Decide every clip's fate; the default (no rule matched) is: copy as ocf."""
    rules = effective_rules(db, project)
    folders = _FolderResolver(project, roll)
    default = _decision(
        folders, None, get_active_type(db, OCF), effective_profile(db, project, OCF)
    )
    planned = []
    for clip in grouping.clips:
        rule = next((r for r in rules if _matches(r, clip, grouping.card_format)), None)
        if rule is None:
            planned.append((clip, default))
            continue
        profile = (
            effective_profile(db, project, rule.path_profile.key) if rule.path_profile else None
        )
        decision = _decision(folders, rule, rule.asset_type, profile)
        planned.append((clip, decision))
    return Plan(clips=planned, loose=default)


def _decision(
    folders: _FolderResolver,
    rule: CopyRule | None,
    asset_type: AssetType,
    profile: PathProfile | None,
) -> Decision:
    action = rule.action if rule else PlanAction.COPY
    folder = folders.resolve(profile) if action is PlanAction.COPY and profile else None
    return Decision(STATES[action], asset_type, rule, profile, folder)


def _matches(rule: CopyRule, clip: ClipGroup, card_format: str) -> bool:
    if rule.match_card_format is not None and rule.match_card_format.value != card_format:
        return False
    if rule.match_role is not None and rule.match_role is not clip.role:
        return False
    if rule.match_glob is None:
        return True
    pattern = rule.match_glob.lower()
    return any(PurePosixPath(path.lower()).full_match(pattern) for path, _ in clip.members)


class _FolderResolver:
    """Fills each profile's folder template once per offload, from the roll's details."""

    def __init__(self, project: Project, roll: Roll) -> None:
        self.values: dict[str, Any] = {
            **project_values(project),
            **day_values(roll.shoot_day),
            "roll": roll.name,
            "date": utcnow().astimezone(UTC).date().isoformat(),
        }
        if roll.camera is not None:
            self.values["camera"] = roll.camera.label
        self.cache: dict[int, str] = {}
        self.storage_root_id = project.storage_root_id

    def resolve(self, profile: PathProfile) -> str:
        if profile.id not in self.cache:
            self._ensure_offloadable(profile)
            self.cache[profile.id] = self._fill(profile)
        return self.cache[profile.id]

    def _ensure_offloadable(self, profile: PathProfile) -> None:
        # An offload copies into one place: the project folder on the project's root.
        if (
            profile.scope is ProfileScope.PROJECT
            and profile.storage_root_id == self.storage_root_id
        ):
            return
        raise AppError(
            422,
            "profile_not_offloadable",
            f"Profile '{profile.key}' isn't in the project folder on the project's storage "
            "root, so a card can't be copied through it.",
            {"profile": profile.key},
        )

    def _fill(self, profile: PathProfile) -> str:
        used = template_fields(profile.folder_template)
        missing = sorted(used - {*self.values, "asset_type"})
        if missing:
            raise AppError(
                422,
                "missing_variables",
                f"Profile '{profile.key}' needs {', '.join(missing)}: set the roll's camera/day "
                "or the project's fields.",
                {"missing": missing, "profile": profile.key},
            )
        values = {**self.values, "asset_type": profile.asset_type.key}
        try:
            check_used(values, used)
            return normalize_relative_path(fill(profile.folder_template, values))
        except UnsafePathError as error:
            raise AppError(422, "invalid_template", str(error)) from error
