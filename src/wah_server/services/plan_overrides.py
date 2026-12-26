"""Path profiles the user picked for clips of one offload (dev-docs/03 Copy plans).

An entry maps a card-relative file or folder to a profile key. A clip is governed by an
entry if any of its files is covered; when several entries cover a clip, the longest path
(the most specific) wins. Exclusions still win over overrides; overrides win over the rules.
"""

from collections.abc import Iterable, Mapping

from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import OffloadLayout, PathProfile, ProfileApp, Project
from wah_server.services.clip_grouping import ClipGroup
from wah_server.services.path_profiles import effective_profiles
from wah_server.services.plan_exclusions import unknown_entries, with_folders


class Overrides:
    def __init__(self, entries: Mapping[str, str]) -> None:
        self.entries = dict(entries)

    def for_path(self, path: str) -> str | None:
        """The most specific entry path covering the file (it or a folder it's in)."""
        if not self.entries:
            return None
        return next((p for p in reversed(list(with_folders(path))) if p in self.entries), None)

    def for_clip(self, clip: ClipGroup) -> str | None:
        """The most specific entry path covering any of the clip's files."""
        found = (self.for_path(path) for path, _ in clip.members)
        return max((p for p in found if p), key=lambda p: (len(p), p), default=None)


def ensure_known_paths(entries: Iterable[str], paths: Iterable[str]) -> None:
    """Every override path must name a file or folder of the manifest (422 otherwise)."""
    unknown = unknown_entries(entries, paths)
    if unknown:
        raise AppError(
            422,
            "unknown_override_path",
            "Some profile overrides name paths that aren't on the card.",
            {"paths": unknown[:50]},
        )


def ensure_usable(
    db: Session, project: Project, layout: OffloadLayout, overrides: Mapping[str, str]
) -> None:
    """Overrides need the rules layout and launcher-usable, file-holding project profiles."""
    if not overrides:
        return
    if layout is OffloadLayout.AS_IS:
        raise AppError(
            422,
            "overrides_need_rules_layout",
            "Profile overrides only apply to the rules layout; as_is copies the source's shape.",
        )
    usable = {p.key: p for p in effective_profiles(db, project.uuid, ProfileApp.LAUNCHER)}
    bad = sorted({k for k in overrides.values() if not _holds_files(usable.get(k))})
    if bad:
        raise AppError(
            422,
            "invalid_override_profile",
            "Some override profiles can't be used: they don't exist for this project, are "
            "archived, aren't offered to the launcher, or are folder-only.",
            {"profiles": bad},
        )


def _holds_files(profile: PathProfile | None) -> bool:
    return profile is not None and profile.asset_type_key is not None
