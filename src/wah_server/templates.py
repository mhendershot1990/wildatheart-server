"""Path-profile templates: one shared variable vocabulary (dev-docs/02 Template variables).

`Footage/D{day:02}/{camera}/{roll}` style templates with `str.format` specs. A variable name
is a word, or a word and one dotted part for a project field's extras
(`{program.category}`, `{publish_date.year}`). Folder templates must produce a safe
relative path; filename templates a single path segment. `{version}` is allocated by the
server and may only appear in a filename template, so a version is unique within a folder.

The syntax and safety checks here need no database. Which names exist also depends on the
admin-defined project fields, so that check (`check_known`) is run by the services.
"""

import re
from string import Formatter
from typing import Any

from wah_server.paths import UnsafePathError, normalize_relative_path

# Supplied by the calling tool (resolve) or by the roll and shoot day (offloads).
CALLER_FIELDS = frozenset(
    {
        "day",
        "day_date",
        "session",
        "unit",
        "camera",
        "roll",
        "clip",
        "preset",
        "timeline",
        "lang",
        "ext",
    }
)
# Filled in by the server from the request, never by the caller.
REQUEST_FIELDS = frozenset({"user", "date", "asset_type", "version"})
# Filled in by the server from the project record.
PROJECT_FIELDS = frozenset({"project_code", "title", "year", "project_path"})
BUILTIN_FIELDS = CALLER_FIELDS | REQUEST_FIELDS | PROJECT_FIELDS
# What an offload knows when it plans where a card goes (with the project's fields).
OFFLOAD_FIELDS = PROJECT_FIELDS | {
    "day",
    "day_date",
    "session",
    "unit",
    "camera",
    "roll",
    "date",
    "asset_type",
}
# What is known when a new project's folder is named: the project and today's date.
ROOT_FIELDS = frozenset({"project_code", "title", "year", "date"})

NAME = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)?$")
SAMPLE_VALUES: dict[str, Any] = {
    "project_code": "WAH-001",
    "title": "Title",
    "year": 2026,
    "project_path": "Projects/WAH-001",
    "day": 1,
    "day_date": "2026-01-31",
    "session": "S01",
    "unit": "Main",
    "camera": "A",
    "roll": "A001",
    "clip": "A001C001",
    "preset": "ProRes_Proxy",
    "timeline": "Edit_v1",
    "lang": "en",
    "user": "editor",
    "date": "2026-01-31",
    "asset_type": "ocf",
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


class _Sample:
    """Stands in for a project field when checking a template's shape: fits any spec."""

    def __format__(self, spec: str) -> str:
        return "sample"


class _WholeNames(Formatter):
    """Look `{program.category}` up as one name, instead of an attribute of `program`."""

    def get_field(self, field_name: str, args: Any, kwargs: Any) -> tuple[Any, str]:  # noqa: ARG002 — Formatter API
        return kwargs[field_name], field_name


def template_fields(template: str) -> set[str]:
    """The variable names a template uses, or UnsafePathError if it can't be parsed."""
    try:
        names = {name for _, name, _, _ in Formatter().parse(template) if name is not None}
    except ValueError as error:
        raise UnsafePathError(f"template is malformed: {error}") from error
    bad = sorted(name for name in names if not NAME.match(name))
    if bad:
        raise UnsafePathError(f"not a variable name: {', '.join(repr(n) for n in bad)}")
    return names


def fill(template: str, values: dict[str, Any]) -> str:
    """Fill a template; a missing or badly formatted variable is an UnsafePathError."""
    try:
        return _WholeNames().vformat(template, (), values)
    except KeyError as error:
        raise UnsafePathError(f"missing variable {error.args[0]}") from error
    except (ValueError, IndexError, TypeError) as error:
        raise UnsafePathError(f"template cannot be filled in: {error}") from error


def sample_fill(template: str) -> str:
    """Fill with sample values (project fields get a stand-in) to check the result's shape."""
    values: dict[str, Any] = {name: _Sample() for name in template_fields(template)}
    values.update({k: v for k, v in SAMPLE_VALUES.items() if k in values})
    if "version" in values:
        values["version"] = Padded(1)
    return fill(template, values)


def validate_folder_template(template: str) -> str:
    """A folder template: no {version}, fills to a safe relative path."""
    if "version" in template_fields(template):
        raise UnsafePathError("{version} may only be used in the file name template")
    normalize_relative_path(sample_fill(template))
    return normalize_relative_path(template)


def validate_filename_template(template: str) -> str:
    """A filename template: fills to one path segment (no `/`)."""
    sample = sample_fill(template)
    if "/" in sample or "\\" in sample or sample in {"", ".", ".."}:
        raise UnsafePathError("filename template must produce a single file name")
    return template


def check_known(template: str, allowed: frozenset[str]) -> None:
    """Every variable the template uses must be in `allowed` (built-ins + project fields)."""
    unknown = template_fields(template) - allowed
    if unknown:
        raise UnsafePathError(f"template uses unknown fields: {', '.join(sorted(unknown))}")


def check_value(name: str, value: Any) -> Any:
    """A variable must not be able to add path segments or climb out."""
    if not isinstance(value, str):
        return value
    if value.strip() == "" or value in {".", ".."} or any(c in value for c in "/\\\x00"):
        raise UnsafePathError(f"variable {name} must be a plain name without separators")
    return value
