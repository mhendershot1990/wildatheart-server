"""Checking what a tool says about an asset, and working out its folder."""

from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import CatalogAsset
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.schemas.catalog import AssetDraft
from wah_server.services.catalog.patterns import BlankTokenError, Subject, fill, path_safe
from wah_server.services.catalog.schema_file import FieldRule, PathRule, Schema, TypeRule


@dataclass(frozen=True)
class Place:
    location: str | None = None
    folder: str | None = None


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
    )
    return _with_defaults(rule, subject)


def _related(
    db: Session, ids: list[UUID], allowed: list[str], rule: TypeRule
) -> list[CatalogAsset]:
    keys = {str(i) for i in ids}
    rows = list(db.scalars(select(CatalogAsset).where(CatalogAsset.uuid.in_(keys))))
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
        if not _fits(schema.fields[key], value):
            raise refused(f"'{value}' can't be used for {key}.")
    return fields


def _fits(rule: FieldRule, value: Any) -> bool:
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

    known = {"name": subject.name, **subject.fields}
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
    return Subject(name=name, home=subject.home, sources=subject.sources, fields=known)


def find_place(schema: Schema, type_key: str, subject: Subject) -> Place:
    """Where the asset's files go; blank for a type without a path. 422 if a value is missing."""
    rule = _path_rule(schema, type_key, subject)
    if rule is None:
        return Place()
    try:
        folder = normalize_relative_path(fill(rule.folder, subject.value)) if rule.folder else None
    except BlankTokenError as error:
        label = schema.types[type_key].label
        raise refused(f"{label} needs a value for '{error.token}' to know its folder.") from error
    except (UnsafePathError, ValueError) as error:
        raise refused(f"That doesn't make a usable folder: {error}.") from error
    return Place(_location(rule, subject), folder)


def _path_rule(schema: Schema, type_key: str, subject: Subject) -> PathRule | None:
    known = {"name": subject.name, **subject.fields}
    for rule in schema.paths.get(type_key, []):
        if all(known.get(key) == value for key, value in rule.when.items()):
            return rule
    return None


def _location(rule: PathRule, subject: Subject) -> str | None:
    if rule.location == "parent":
        return subject.home.location if subject.home else None
    if rule.location == "source":
        return subject.sources[0].location if len(subject.sources) == 1 else None
    return rule.location
