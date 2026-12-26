"""Matching the rows of automatic tags and workflow steps (dev-docs/03 Workflows)."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import PurePosixPath

from wah_server.models import CardFormat, FileRole, MatchRole
from wah_server.models.config_bodies.matching import Match
from wah_server.models.config_bodies.workflows import AutomaticTag, CopyRow, TagRow
from wah_server.services.clip_grouping import ClipGroup, camera_format
from wah_server.services.plan_exclusions import with_folders

ROLES = {
    FileRole.ESSENCE: MatchRole.VIDEO,
    FileRole.AUDIO: MatchRole.AUDIO,
    FileRole.STILL: MatchRole.STILL,
    FileRole.SIDECAR: MatchRole.SIDECAR,
}


@dataclass(frozen=True)
class Subject:
    """What a row can match: a whole clip, its sidecars, or one of a card's index files."""

    paths: tuple[str, ...]
    role: MatchRole
    card_format: CardFormat | None = None
    asset_type: str | None = None

    def tagged(self, asset_type: str | None) -> Subject:
        return replace(self, asset_type=asset_type)


def clip_subject(clip: ClipGroup) -> Subject:
    """A clip matches as one, so a row never splits it."""
    paths = tuple(path for path, _ in clip.members)
    role = ROLES.get(clip.role, MatchRole.OTHER)
    return Subject(paths, role, camera_format(clip) or CardFormat.GENERIC)


def first_row[R: (AutomaticTag, TagRow, CopyRow)](rows: Iterable[R], subject: Subject) -> R | None:
    """The first row matching any of its files."""
    return next((row for row in rows if matches(row.match, subject)), None)


def matches(match: Match, subject: Subject) -> bool:
    """Every condition that is set fits."""
    if match.asset_type is not None and match.asset_type != subject.asset_type:
        return False
    if match.card_format is not None and match.card_format is not subject.card_format:
        return False
    if match.role is not None and match.role is not subject.role:
        return False
    if match.path is None:
        return True
    pattern = match.path.lower()
    return any(PurePosixPath(path.lower()).full_match(pattern) for path in subject.paths)


def kept_from(match: Match, folder: str) -> str:
    """Where a row's kept folders start, for an asset in `folder`: the folder named before
    its last `**` (`**/Graphics/**` → `Old/Graphics`), or "" for the whole source."""
    parts = (match.path or "**").lower().split("/")
    named = parts[: _last(parts, "**")] if "**" in parts else parts[:-1]
    if not named:
        return ""
    pattern = "/".join(named)
    found = (f for f in with_folders(folder) if PurePosixPath(f.lower()).full_match(pattern))
    return next(found, "")


def _last(parts: list[str], wanted: str) -> int:
    return len(parts) - 1 - parts[::-1].index(wanted)
