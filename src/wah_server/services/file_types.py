"""The editable file-type lists clip grouping uses (dev-docs/02 file_type_lists).

Edits apply to offloads registered afterwards; regroup a roll to apply them to it.
"""

import re
from dataclasses import fields

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import FileTypeList
from wah_server.services import audit
from wah_server.services.clip_grouping import DEFAULT_TYPES, FileTypes
from wah_server.services.common import ensure_version

KINDS = [f.name for f in fields(FileTypes)]
EXTENSION_KINDS = {"video", "audio", "still", "frame"}
EXTENSION = re.compile(r"^[a-z0-9]{1,10}$")
NAME = re.compile(r"^[^/\\\x00]{1,64}$")


def load_file_types(db: Session) -> FileTypes:
    """The lists as grouping uses them; a kind with no row keeps its default."""
    stored = {row.kind: row.entries for row in db.scalars(select(FileTypeList))}
    lists: dict[str, frozenset[str]] = {
        kind: frozenset(str(e) for e in stored[kind])
        if kind in stored
        else getattr(DEFAULT_TYPES, kind)
        for kind in KINDS
    }
    return FileTypes(**lists)


def list_lists(db: Session) -> dict[str, FileTypeList]:
    """Every list by kind, in FileTypes order (a missing row is a default, not yet saved)."""
    rows = {row.kind: row for row in db.scalars(select(FileTypeList))}
    for kind in KINDS:
        default = sorted(getattr(DEFAULT_TYPES, kind))
        rows.setdefault(kind, FileTypeList(kind=kind, entries=default))
    return {kind: rows[kind] for kind in KINDS}


def parse_entries(kind: str, raw: str) -> list[str]:
    """`mov, MP4 .mxf` (commas, spaces or lines) → sorted lowercase entries; 422 if invalid."""
    pattern = EXTENSION if kind in EXTENSION_KINDS else NAME
    entries = set()
    for item in re.split(r"[,\n]+" if pattern is NAME else r"[\s,]+", raw):
        entry = item.strip().lower()
        if pattern is EXTENSION:
            entry = entry.removeprefix(".")
        if not entry:
            continue
        if not pattern.match(entry):
            raise AppError(422, "validation_failed", f"'{item.strip()}' isn't a valid entry.")
        entries.add(entry)
    return sorted(entries)


def update_list(
    db: Session, actor: Actor, kind: str, entries: list[str], expected_version: int | None
) -> FileTypeList:
    """Replace one list's entries."""
    if kind not in KINDS:
        raise AppError(404, "not_found", f"No file type list '{kind}'.")
    row = list_lists(db)[kind]
    if row.id is None:
        db.add(row)
    else:
        ensure_version(row, expected_version)
    before = audit.snapshot(row, ["kind", "entries"])
    row.entries = entries
    db.flush()
    change = audit.diff(before, audit.snapshot(row, ["kind", "entries"]))
    audit.record(db, actor, "file_type_list.update", row, change)
    return row
