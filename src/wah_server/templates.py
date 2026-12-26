"""Path templates: one shared list of tokens (dev-docs/02 Template variables).

`Footage/D{day:02}/{camera}/{roll}` style templates with `str.format` specs. A variable name
is a word, or a word and one dotted part for a project field's extras
(`{program.category}`, `{publish_date.year}`). Folders must fill to a safe
relative path, file names to a single path segment. `{version}` is allocated by the
server and may only appear in a file name, so a version is unique within a folder.

The syntax and safety checks here need no database. Which names exist also depends on the
admin-defined project fields, so that check (`check_known`) is run by the services.
"""

import re
from string import Formatter
from typing import Any

from wah_server.paths import UnsafePathError, normalize_relative_path

# Every token besides the project fields. Which ones have a value depends on what is being
# made: a missing one stops there, not when the template is saved.
BUILTIN_FIELDS = frozenset(
    {
        "project_code",
        "title",
        "year",
        "project_path",
        "day",
        "day_date",
        "session",
        "unit",
        "camera",
        "roll",
        "lang",
        "clip",
        "preset",
        "timeline",
        "ext",
        "user",
        "date",
        "asset_type",
        "version",
    }
)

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
    "version": 1,
}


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
    return fill(template, values)


def validate_folder(template: str) -> str:
    """A folder: no {version}, fills to a safe relative path."""
    if "version" in template_fields(template):
        raise UnsafePathError("{version} may only be used in the file name")
    normalize_relative_path(sample_fill(template))
    return normalize_relative_path(template)


def validate_file_name(template: str) -> str:
    """A file name: fills to one path segment (no `/`)."""
    sample = sample_fill(template)
    if "/" in sample or "\\" in sample or sample in {"", ".", ".."}:
        raise UnsafePathError("the file name must be a single file name")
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
