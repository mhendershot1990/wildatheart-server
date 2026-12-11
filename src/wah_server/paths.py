"""Project-relative path checks (dev-docs/05 Input handling).

The server stores and compares paths but never opens one. Every stored path is relative,
uses `/` separators, and cannot climb out of the folder it is relative to.
"""

import re
from string import Formatter

DRIVE_LETTER = re.compile(r"^[A-Za-z]:")
TEMPLATE_FIELDS = frozenset({"day", "camera", "roll"})
SAMPLE_VALUES = {"day": 1, "camera": "A", "roll": "A001"}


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


def validate_destination_template(template: str) -> str:
    """Check a destination template like `Footage/D{day:02}/{camera}/{roll}`; return it normalized.

    Only {day}, {camera} and {roll} may be used, and the result must be a safe relative path.
    """
    try:
        fields = {name for _, name, _, _ in Formatter().parse(template) if name is not None}
    except ValueError as error:
        raise UnsafePathError(f"template is malformed: {error}") from error
    unknown = fields - TEMPLATE_FIELDS
    if unknown:
        raise UnsafePathError(f"template uses unknown fields: {', '.join(sorted(unknown))}")
    try:
        sample = template.format(**SAMPLE_VALUES)
    except (ValueError, IndexError) as error:
        raise UnsafePathError(f"template cannot be filled in: {error}") from error
    normalize_relative_path(sample)
    return normalize_relative_path(template)
