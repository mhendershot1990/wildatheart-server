"""Do the folders on the share match the project folder template's fixed levels?

The project_root template usually starts with levels picked from a list, e.g.
`{program.category}/{program}/…`. Every active option gives one expected folder per level
(`01_EVENTS`, `01_EVENTS/WAHR`). This lists the folders really there on a drive this server
mounts and flags the differences: expected but missing, spelled differently, or not used
by any option. Read-only; it never creates or moves anything.
"""

import itertools
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from wah_server.models import FieldType, ProjectField
from wah_server.paths import UnsafePathError
from wah_server.services import project_fields
from wah_server.services.project_root import project_root_profile
from wah_server.templates import fill, template_fields

MAX_COMBINATIONS = 2000

OK = "ok"
MISSING = "missing"
DIFFERENT = "spelled differently"
UNUSED = "not used by any option"


@dataclass(frozen=True)
class FolderRow:
    path: str
    status: str
    note: str


@dataclass(frozen=True)
class FixedLevels:
    """The template's leading levels that come only from list fields, and their folders."""

    segments: list[str]  # e.g. ["{program.category}", "{program}"]
    expected: dict[str, set[str]]  # folder path → the option values that lead there


def fixed_levels(db: Session) -> FixedLevels:
    """The leading list-field levels of the project folder template, filled per option."""
    template = project_root_profile(db).folder_template
    choices = {f.key: f for f in project_fields.list_fields(db) if f.field_type is FieldType.CHOICE}
    segments: list[str] = []
    for segment in template.split("/"):
        names = template_fields(segment)
        if not names or not all(n.split(".")[0] in choices for n in names):
            break
        segments.append(segment)
    used = sorted({n.split(".")[0] for s in segments for n in template_fields(s)})
    return FixedLevels(segments, _expected(segments, [choices[k] for k in used]))


def check_folders(levels: FixedLevels, mount: Path) -> list[FolderRow]:
    """Compare the expected folders with what is on the drive mounted at `mount`."""
    rows: list[FolderRow] = []
    for depth in range(1, len(levels.segments) + 1):
        wanted = {p: o for p, o in levels.expected.items() if p.count("/") == depth - 1}
        parents = {p.rpartition("/")[0] for p in wanted}
        for parent in sorted(parents):
            children = {p: o for p, o in wanted.items() if p.rpartition("/")[0] == parent}
            rows.extend(_compare(mount, parent, children))
    return rows


def _expected(segments: list[str], fields: list[ProjectField]) -> dict[str, set[str]]:
    expected: dict[str, set[str]] = {}
    option_lists = [_active(f) for f in fields]
    for combo in itertools.islice(itertools.product(*option_lists), MAX_COMBINATIONS):
        values: dict[str, Any] = {}
        for field, option in zip(fields, combo, strict=True):
            values.update(_option_values(field, option))
        label = ", ".join(str(option.value) for option in combo)
        for path in _prefixes(segments, values):
            expected.setdefault(path, set()).add(label)
    return expected


def _active(field: ProjectField) -> list[Any]:
    return sorted((o for o in field.options if o.archived_at is None), key=lambda o: o.sort_order)


def _option_values(field: ProjectField, option: Any) -> dict[str, Any]:
    attributes = {f"{field.key}.{a}": str(v) for a, v in option.attributes.items()}
    return {field.key: option.value, f"{field.key}.label": option.label, **attributes}


def _prefixes(segments: list[str], values: dict[str, Any]) -> list[str]:
    """`a`, `a/b` … for one option; stops at a level the option can't fill."""
    paths: list[str] = []
    parts: list[str] = []
    for segment in segments:
        try:
            parts.append(fill(segment, values))
        except UnsafePathError:
            break  # e.g. an option without the attribute this level uses
        paths.append("/".join(parts))
    return paths


def _compare(mount: Path, parent: str, children: dict[str, set[str]]) -> list[FolderRow]:
    on_disk = _subfolders(mount / parent) if parent else _subfolders(mount)
    rows: list[FolderRow] = []
    names = {p.rpartition("/")[2]: p for p in children}
    for name, path in sorted(names.items()):
        options = ", ".join(sorted(children[path]))
        if name in on_disk:
            rows.append(FolderRow(path, OK, options))
            continue
        twin = next((d for d in sorted(on_disk) if _loose(d) == _loose(name)), None)
        if twin is not None:
            rows.append(FolderRow(path, DIFFERENT, f"on disk as “{twin}” · {options}"))
        else:
            rows.append(FolderRow(path, MISSING, f"made with the first project · {options}"))
    loose_wanted = {_loose(n) for n in names}
    for extra in sorted(on_disk - names.keys()):
        if _loose(extra) not in loose_wanted:
            rows.append(FolderRow(_join(parent, extra), UNUSED, ""))
    return rows


def _subfolders(folder: Path) -> set[str]:
    if not folder.is_dir():
        return set()
    return {e.name for e in folder.iterdir() if e.is_dir() and not e.name.startswith(".")}


def _loose(name: str) -> str:
    """For spotting near-misses: case, spaces and punctuation ignored."""
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def _join(parent: str, name: str) -> str:
    return f"{parent}/{name}" if parent else name
