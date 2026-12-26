"""Shared shapes and helpers for the per-format grouping rules."""

from collections.abc import Container
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath

from wah_server.models import FileRole
from wah_server.models.media import NOT_CLIPS

RULE_VERSION = 4  # 4: a RED card's .RDM folder is a card layout


@dataclass(frozen=True)
class FileTypes:
    """The editable extension and name lists (admin File types page; services/file_types.py).

    Lowercase, extensions without the dot. The defaults are what the database is seeded with.
    """

    video: frozenset[str] = frozenset({"mov", "mp4", "m4v", "mxf", "mts", "m2ts", "avi"})
    audio: frozenset[str] = frozenset({"wav", "bwf", "mp3", "m4a", "aif", "aiff", "flac"})
    still: frozenset[str] = frozenset(
        {"jpg", "jpeg", "png", "tif", "tiff", "dng", "heic", "cr3", "arw", "nef", "exr", "dpx"}
    )
    # Mirrors wah-copyd's ClipDetector frame formats (copy-manager).
    frame: frozenset[str] = frozenset(
        {"exr", "dpx", "cin", "ari", "arx", "dng", "tif", "tiff", "png", "tga"}
    )
    ignored_file: frozenset[str] = frozenset({".ds_store", "thumbs.db"})
    ignored_folder: frozenset[str] = frozenset(
        {".spotlight-v100", ".trashes", ".fseventsd", ".temporaryitems"}
    )


DEFAULT_TYPES = FileTypes()


@dataclass
class ClipGroup:
    """One clip: its name, the rule that made it, and (path, role) for every member file."""

    name: str
    rule: str
    members: list[tuple[str, FileRole]] = field(default_factory=list)

    @property
    def is_clip(self) -> bool:
        """Not a document, project file or Mac package."""
        return self.rule not in NOT_CLIPS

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
    clips: list[ClipGroup]  # clips, single files and Mac packages: one asset each
    loose: dict[str, FileRole]  # a card's own index files, and clutter
    clutter: set[str] = field(default_factory=set)  # .DS_Store and the like, part of `loose`
    card_roots: set[str] = field(default_factory=set)  # top folders of the card layouts found
    planned: list[ClipGroup] = field(default_factory=list)  # clips that have their copy job

    def only(self, paths: Container[str]) -> Grouping:
        """Just the assets of these files. A clip comes whole if any of its files does."""
        clips, planned = [], []
        for clip in self.clips:
            wanted = any(path in paths for path, _ in clip.members)
            (clips if wanted else planned).append(clip)
        loose = {path: role for path, role in self.loose.items() if path in paths}
        return replace(self, clips=clips, loose=loose, planned=planned)


def parts(path: str) -> PurePosixPath:
    return PurePosixPath(path)


def ext(path: str) -> str:
    return parts(path).suffix.lower().lstrip(".")


def stem(path: str) -> str:
    return parts(path).stem


def folder(path: str) -> str:
    return str(parts(path).parent)


def is_system(path: str, types: FileTypes = DEFAULT_TYPES) -> bool:
    """Finder/Windows/Spotlight clutter: never copied, never part of a clip."""
    p = parts(path)
    if p.name.lower() in types.ignored_file or p.name.startswith("._"):
        return True
    return any(segment.lower() in types.ignored_folder for segment in p.parts[:-1])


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
