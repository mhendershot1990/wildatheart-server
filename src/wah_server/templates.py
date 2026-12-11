"""Path-profile templates: one shared variable vocabulary (dev-docs/02 path_profiles).

`Footage/D{day:02}/{camera}/{roll}` style templates, filled with `str.format`. Folder
templates must produce a safe relative path; filename templates a single path segment.
`{version}` is allocated by the server and may only appear in a filename template, so a
version is always unique within one resolved folder.
"""

from string import Formatter
from typing import Any

from wah_server.paths import UnsafePathError, normalize_relative_path

PROFILE_FIELDS = frozenset(
    {
        "project_code",
        "day",
        "camera",
        "roll",
        "clip",
        "preset",
        "timeline",
        "user",
        "date",
        "version",
        "asset_type",
        "ext",
    }
)
# Filled in by the server, never by the caller.
SERVER_FIELDS = frozenset({"project_code", "user", "date", "asset_type", "version"})
# What an offload knows when it plans where a card goes (the `ocf` profile).
OFFLOAD_FIELDS = frozenset({"project_code", "day", "camera", "roll", "date", "asset_type"})

SAMPLE_VALUES: dict[str, Any] = {
    "project_code": "WAH-001",
    "day": 1,
    "camera": "A",
    "roll": "A001",
    "clip": "A001C001",
    "preset": "ProRes_Proxy",
    "timeline": "Edit_v1",
    "user": "editor",
    "date": "2026-01-31",
    "asset_type": "edit",
    "ext": "mov",
}


class Padded(int):
    """An int that formats zero-padded when the template gives no format spec ({version})."""

    padding: int = 3

    def __new__(cls, value: int, padding: int = 3) -> Padded:
        number = super().__new__(cls, value)
        number.padding = padding
        return number

    def __format__(self, spec: str) -> str:
        return str(int(self)).zfill(self.padding) if spec == "" else format(int(self), spec)


def template_fields(template: str) -> set[str]:
    """The variable names a template uses, or UnsafePathError if it can't be parsed."""
    try:
        return {name for _, name, _, _ in Formatter().parse(template) if name}
    except ValueError as error:
        raise UnsafePathError(f"template is malformed: {error}") from error


def fill(template: str, values: dict[str, Any]) -> str:
    """Fill a template; a missing or badly formatted variable is an UnsafePathError."""
    try:
        return template.format(**values)
    except KeyError as error:
        raise UnsafePathError(f"missing variable {error.args[0]}") from error
    except (ValueError, IndexError) as error:
        raise UnsafePathError(f"template cannot be filled in: {error}") from error


def validate_folder_template(template: str, allowed: frozenset[str] = PROFILE_FIELDS) -> str:
    """A folder template: known variables only, no {version}, fills to a safe relative path."""
    fields = template_fields(template)
    _reject_unknown(fields, allowed - {"version"})
    normalize_relative_path(fill(template, {**SAMPLE_VALUES, "version": Padded(1)}))
    return normalize_relative_path(template)


def validate_filename_template(template: str) -> str:
    """A filename template: known variables, fills to one path segment (no `/`)."""
    _reject_unknown(template_fields(template), PROFILE_FIELDS)
    sample = fill(template, {**SAMPLE_VALUES, "version": Padded(1)})
    if "/" in sample or "\\" in sample or sample in {"", ".", ".."}:
        raise UnsafePathError("filename template must produce a single file name")
    return template


def check_value(name: str, value: str | int) -> str | int:
    """A caller-supplied variable must not be able to add path segments or climb out."""
    if isinstance(value, int):
        return value
    if value.strip() == "" or value in {".", ".."} or any(c in value for c in "/\\\x00"):
        raise UnsafePathError(f"variable {name} must be a plain name without separators")
    return value


def _reject_unknown(fields: set[str], allowed: frozenset[str]) -> None:
    unknown = fields - allowed
    if unknown:
        raise UnsafePathError(f"template uses unknown fields: {', '.join(sorted(unknown))}")
