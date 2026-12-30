"""The tag and copy rows: their choices, and reading them from a form."""

from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from wah_server.admin_ui.rendering import checked, text
from wah_server.errors import AppError
from wah_server.models import CardFormat, KeepFolders, MatchRole
from wah_server.services import asset_types

type Row = dict[str, Any]

MATCH_FIELDS = ("asset_type", "path", "card_format", "role")
NOT_COPIED = "-"  # the choice "Skip" or "Leave in place"; never a key
BLANK_ROW: Row = {"match": {}}
NO_FILES = "say which files: an asset type, or a folder or name (** for everything)"
ROW_ADDED = "Added below. Fill it in and save; nothing is saved yet."
FORMATS = {
    CardFormat.RED: "RED",
    CardFormat.SONY_XAVC: "Sony XAVC",
    CardFormat.SONY_XOCN: "Sony X-OCN",
    CardFormat.BRAW: "Blackmagic RAW",
    CardFormat.CANON: "Canon",
    CardFormat.ARRI: "ARRI",
    CardFormat.GENERIC: "No camera format",
}
CLIP_ROLES = {
    MatchRole.VIDEO: "Video",
    MatchRole.AUDIO: "Audio",
    MatchRole.STILL: "Still",
    MatchRole.OTHER: "Other",
}
INDEX_ROLE = {MatchRole.CARD_INDEX: "Card index file"}
SIDECAR_ROLE = {MatchRole.SIDECAR: "Sidecar"}
KEEP = {
    KeepFolders.ALL: "Keep all",
    KeepFolders.TOGETHER: "Keep only what must stay together",
}


def match_choices(db: Session) -> dict[str, Any]:
    """What every table's drop-down lists offer: value → what the user reads."""
    return {
        "tags": {t.key: t.label for t in asset_types.list_asset_types(db)},
        "formats": FORMATS,
        "keep": KEEP,
        "not_copied": NOT_COPIED,
    }


def read_match(form: FormData, prefix: str) -> Row:
    """The conditions filled in; {} if none."""
    typed = {name: text(form, f"{prefix}-match-{name}") for name in MATCH_FIELDS}
    return {name: value for name, value in typed.items() if value}


def read_tag_rows(form: FormData, prefix: str) -> list[Row]:
    """The rows giving a tag, or skipping. Blank ones are left out."""
    return [
        {"match": match, **_outcome(text(form, f"{name}-tag"), "asset_type", "skip")}
        for name, match in _rows(form, prefix)
        if match or text(form, f"{name}-tag")
    ]


def read_copy_rows(form: FormData, prefix: str) -> list[Row]:
    """The rows naming paths, or leaving in place. Blank ones are left out."""
    return [
        {
            "match": match,
            "keep": text(form, f"{name}-keep"),
            **_places([str(chosen) for chosen in form.getlist(f"{name}-to")]),
        }
        for name, match in _rows(form, prefix)
        if match or any(form.getlist(f"{name}-to"))
    ]


def check_rows(model: type[BaseModel], table: str, rows: list[Row]) -> None:
    """422 naming the first wrong row by its number on the page."""
    for number, row in enumerate(rows, start=1):
        try:
            if not row["match"]:
                raise AppError(422, "validation_failed", _wrong(table, number, NO_FILES))
            if not row.keys() - {"match", "keep"}:
                raise AppError(422, "validation_failed", _wrong(table, number, "choose what to do"))
            model.model_validate(row)
        except ValidationError as error:
            reason = error.errors()[0]["msg"].removeprefix("Value error, ")
            raise AppError(422, "validation_failed", _wrong(table, number, reason)) from error


def _wrong(table: str, number: int, reason: str) -> str:
    return f"{table}, row {number}: {reason}."


def _outcome(chosen: str, field: str, instead: str) -> Row:
    if chosen == NOT_COPIED:
        return {instead: True}
    return {field: chosen} if chosen else {}


def _places(chosen: list[str]) -> Row:
    """Each path is on another location; leaving in place leaves out any path."""
    if NOT_COPIED in chosen:
        return {"in_place": True}
    picked = [key for key in chosen if key]
    return {"path_templates": picked} if picked else {}


def _rows(form: FormData, prefix: str) -> list[tuple[str, Row]]:
    """Each row's field prefix and conditions, by number, without the ones ticked for removal."""
    rows: list[tuple[float, str, Row]] = []
    i = 0
    while f"{prefix}-{i}-order" in form:
        name = f"{prefix}-{i}"
        if not checked(form, f"{name}-remove"):
            number = row_number(text(form, f"{name}-order"))
            rows.append((number, name, read_match(form, name)))
        i += 1
    return [(name, match) for _, name, match in sorted(rows, key=lambda row: row[0])]


def row_number(value: str) -> float:
    """The number typed in front of a row, which orders it."""
    try:
        return float(value)
    except ValueError:
        message = f"A row's number says '{value}'. Use numbers, e.g. 2, or 1.5 to go between."
        raise AppError(422, "validation_failed", message) from None
