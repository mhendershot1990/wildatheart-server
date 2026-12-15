"""Files and folders the user chose not to copy (dev-docs/03 Copy plans).

An entry is a card-relative file or folder. A clip with any excluded file is skipped whole,
so a clip is never split; its files stay registered as `not_planned`.
"""

from collections.abc import Iterable

from wah_server.errors import AppError
from wah_server.services.clip_grouping import ClipGroup


def with_folders(path: str) -> Iterable[str]:
    """`a/b/c.mov` → `a`, `a/b`, `a/b/c.mov`."""
    parts = path.split("/")
    return ("/".join(parts[:i]) for i in range(1, len(parts) + 1))


class Exclusions:
    def __init__(self, entries: Iterable[str]) -> None:
        self.entries = frozenset(entries)

    def covers(self, path: str) -> bool:
        """The file, or a folder it's in, is excluded."""
        if not self.entries:
            return False
        return any(part in self.entries for part in with_folders(path))

    def covers_clip(self, clip: ClipGroup) -> bool:
        """Any of the clip's files is excluded."""
        return any(self.covers(path) for path, _ in clip.members)


def unknown_entries(entries: Iterable[str], paths: Iterable[str]) -> list[str]:
    """Entries that name neither a file nor a folder of `paths`, sorted."""
    wanted = set(entries)
    if not wanted:
        return []
    known: set[str] = set()
    for path in paths:
        known.update(with_folders(path))
    return sorted(wanted - known)


def ensure_known(entries: Iterable[str], paths: Iterable[str]) -> None:
    """Every exclusion must name a file or folder of the manifest (422 otherwise)."""
    unknown = unknown_entries(entries, paths)
    if unknown:
        raise AppError(
            422,
            "unknown_excluded_path",
            "Some excluded paths aren't on the card.",
            {"paths": unknown[:50]},
        )
