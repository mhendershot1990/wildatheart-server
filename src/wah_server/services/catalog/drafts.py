"""Checking what a tool or person says about an asset."""

from dataclasses import replace
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import CatalogAsset, CatalogAssetStatus
from wah_server.schemas.catalog import AssetDraft
from wah_server.services.catalog.patterns import BlankTokenError, Subject, fill, path_safe
from wah_server.services.catalog.schema_file import FieldRule, Schema, TypeRule


def refused(message: str) -> AppError:
    """422 for something a person or tool has to correct."""
    return AppError(422, "asset_refused", message)


def check_draft(db: Session, schema: Schema, draft: AssetDraft) -> Subject:
    """The draft with its home, sources and defaults filled in, or 422."""
    rule = schema.types.get(draft.type)
    if rule is None:
        raise refused(f"There is no type '{draft.type}'.")
    home = _related(db, [draft.belongs_to] if draft.belongs_to else [], rule.belongs_to, rule)
    if rule.belongs_to and not home:
        raise refused(f"{rule.label} must belong to: {', '.join(rule.belongs_to)}.")
    subject = Subject(
        name=draft.name,
        home=home[0] if home else None,
        sources=_related(db, draft.made_from, rule.made_from, rule),
        fields=_check_fields(schema, rule, draft.fields),
        used_in=_related(db, draft.used_in, rule.used_in, rule),
        path_name=draft.path_name,
        location=_checked_location(schema, draft.location),
    )
    return _with_defaults(rule, subject)


def _checked_location(schema: Schema, key: str | None) -> str | None:
    if key is not None and not (key in schema.locations and schema.locations[key].has_files):
        raise refused(f"Files can't go to '{key}'.")
    return key


def check_required(rule: TypeRule, subject: Subject) -> None:
    """422 naming the required fields that are blank. Not for files that already exist."""
    missing = [key for key in rule.required if subject.fields.get(key) is None]
    if missing:
        raise refused(f"{rule.label} needs a value for {', '.join(map(repr, missing))}.")


def _related(
    db: Session, ids: list[UUID], allowed: list[str], rule: TypeRule
) -> list[CatalogAsset]:
    keys = {str(i) for i in ids}
    stmt = select(CatalogAsset).where(
        CatalogAsset.uuid.in_(keys), CatalogAsset.status != CatalogAssetStatus.DELETED
    )
    rows = list(db.scalars(stmt))
    if len(rows) != len(keys):
        raise refused("It is linked to something the server doesn't have.")
    for row in rows:
        if row.type not in allowed:
            raise refused(f"{rule.label} can't be linked to '{row.name}' ({row.type}).")
    return rows


def _check_fields(schema: Schema, rule: TypeRule, given: dict[str, Any]) -> dict[str, Any]:
    fields = {key: value for key, value in given.items() if value not in (None, "")}
    for key, value in fields.items():
        if key not in rule.fields:
            raise refused(f"{rule.label} has no field '{key}'.")
        if not fits(schema.fields[key], value):
            raise refused(f"'{value}' can't be used for {key}.")
    return fields


def fits(rule: FieldRule, value: Any) -> bool:
    """Whether a field may have this value."""
    if rule.kind == "yes_no":
        return isinstance(value, bool)
    if not isinstance(value, str):
        return False
    if rule.kind == "choice":
        return value in rule.choices
    return rule.kind == "text" or _is_date(value)


def _is_date(value: str) -> bool:
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _with_defaults(rule: TypeRule, subject: Subject) -> Subject:
    """Fills what was left out. A default with a blank token stays blank."""

    def value(token: str) -> Any:
        found = subject.value(token)
        return path_safe(found) if token.endswith("name") and found else found

    known = subject.known
    for key, pattern in rule.defaults.items():
        if known.get(key) is not None:
            continue
        try:
            known[key] = fill(pattern, value)
        except BlankTokenError:
            continue
        except ValueError as error:
            raise refused(str(error)) from error
    name = known.pop("name")
    return replace(subject, name=name, fields=known)
