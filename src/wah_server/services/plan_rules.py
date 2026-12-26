"""Matching an offload template's rules (dev-docs/03 Offload templates)."""

from collections.abc import Sequence
from pathlib import PurePosixPath

from wah_server.models import FileRole, PlanAction
from wah_server.models.config_bodies.offload_templates import OffloadRule
from wah_server.services.clip_grouping import ClipGroup, Grouping
from wah_server.services.plan_exclusions import with_folders


class RuleLookup:
    def __init__(self, rules: Sequence[OffloadRule], grouping: Grouping, *, is_card: bool) -> None:
        self.rules = rules
        # A card's format counts for everything on it; elsewhere each clip has its own.
        self.card_format = grouping.card_format if is_card else None

    def for_clip(self, clip: ClipGroup) -> OffloadRule | None:
        """The first rule matching any of the clip's files."""
        paths = [path for path, _ in clip.members]
        return self._first(paths, clip.role, self.card_format or clip.rule)

    def skips_index_file(self, path: str, role: FileRole) -> bool:
        """A card's index files go with its clips, so only a skip rule means anything."""
        rule = self._first([path], role, self.card_format)
        return rule is not None and rule.action is PlanAction.SKIP

    def _first(
        self, paths: list[str], role: FileRole, card_format: str | None
    ) -> OffloadRule | None:
        return next((r for r in self.rules if _matches(r, paths, role, card_format)), None)


def kept_from(rule: OffloadRule, folder: str) -> str:
    """Where a rule's `keep_subfolders` starts, for an asset in `folder`: the folder named
    before its last `**` (`**/Graphics/**` → `Old/Graphics`), or "" for the whole source."""
    parts = (rule.match_glob or "**").lower().split("/")
    named = parts[: _last(parts, "**")] if "**" in parts else parts[:-1]
    if not named:
        return ""
    pattern = "/".join(named)
    found = (f for f in with_folders(folder) if PurePosixPath(f.lower()).full_match(pattern))
    return next(found, "")


def _last(parts: list[str], wanted: str) -> int:
    return len(parts) - 1 - parts[::-1].index(wanted)


def _matches(rule: OffloadRule, paths: list[str], role: FileRole, card_format: str | None) -> bool:
    if rule.match_card_format is not None and rule.match_card_format.value != card_format:
        return False
    if rule.match_role is not None and rule.match_role is not role:
        return False
    if rule.match_glob is None:
        return True
    pattern = rule.match_glob.lower()
    return any(PurePosixPath(path.lower()).full_match(pattern) for path in paths)
