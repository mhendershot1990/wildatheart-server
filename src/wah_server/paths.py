"""Project-relative path checks (dev-docs/05 Input handling).

The server stores and compares paths but never opens one. Every stored path is relative,
uses `/` separators, and cannot climb out of the folder it is relative to.
"""

import re

DRIVE_LETTER = re.compile(r"^[A-Za-z]:")


class UnsafePathError(ValueError):
    """A path that is absolute, climbs upwards or is otherwise not a clean relative path."""


def normalize_relative_path(raw: str) -> str:
    """Return `raw` as a clean relative path with `/` separators, or raise UnsafePathError."""
    if "\x00" in raw:
        raise UnsafePathError("path contains a NUL character")
    path = raw.replace("\\", "/")
    if path.startswith("/"):
        raise UnsafePathError("path must be relative, not absolute")
    if DRIVE_LETTER.match(path):
        raise UnsafePathError("path must not start with a drive letter")
    segments = path.removesuffix("/").split("/")
    for segment in segments:
        _check_segment(segment)
    return "/".join(segments)


def _check_segment(segment: str) -> None:
    if segment.strip() == "":
        raise UnsafePathError("path has an empty segment")
    if segment in {".", ".."}:
        raise UnsafePathError("path must not contain '.' or '..' segments")
