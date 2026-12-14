"""Shared shapes and helpers for the per-format grouping rules."""

from dataclasses import dataclass, field
from pathlib import PurePosixPath

from wah_server.models import FileRole

RULE_VERSION = 2  # 2: ARRIRAW and image sequences
SYSTEM_NAMES = frozenset({".ds_store", "thumbs.db"})
SYSTEM_FOLDERS = frozenset({".spotlight-v100", ".trashes", ".fseventsd", ".temporaryitems"})


@dataclass
class ClipGroup:
    """One clip: its name, the rule that made it, and (path, role) for every member file."""

    name: str
    rule: str
    members: list[tuple[str, FileRole]] = field(default_factory=list)

    @property
    def role(self) -> FileRole:
        """The clip's own role: its essence/audio/still file's role."""
        for _, role in self.members:
            if role in {FileRole.ESSENCE, FileRole.AUDIO, FileRole.STILL}:
                return role
        return FileRole.OTHER


@dataclass
class Grouping:
    card_format: str
    clips: list[ClipGroup]
    loose: dict[str, FileRole]  # files in no clip: system files and unknown types


def parts(path: str) -> PurePosixPath:
    return PurePosixPath(path)


def ext(path: str) -> str:
    return parts(path).suffix.lower().lstrip(".")


def stem(path: str) -> str:
    return parts(path).stem


def folder(path: str) -> str:
    return str(parts(path).parent)


def is_system(path: str) -> bool:
    """Finder/Windows/Spotlight clutter: copied, but never part of a clip."""
    p = parts(path)
    if p.name.lower() in SYSTEM_NAMES or p.name.startswith("._"):
        return True
    return any(segment.lower() in SYSTEM_FOLDERS for segment in p.parts[:-1])


def under(path: str, prefix: str) -> bool:
    """Case-insensitive: is `path` inside the folder `prefix` (anywhere on the card)?"""
    needle = prefix.lower().strip("/") + "/"
    return f"/{path.lower()}".find(f"/{needle}") >= 0


def same_stem_sidecars(
    essence: str, remaining: set[str], extensions: set[str]
) -> list[tuple[str, FileRole]]:
    """Sidecars next to `essence` with the same stem (e.g. clip.MP4 + clipM01.XML)."""
    base = f"{folder(essence)}/{stem(essence)}".lower()
    found = []
    for candidate in remaining:
        name = f"{folder(candidate)}/{stem(candidate)}".lower()
        if ext(candidate) in extensions and name in {base, base + "m01"}:
            found.append((candidate, FileRole.SIDECAR))
    return found
