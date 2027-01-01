"""Changing the schema: what a new schema.yml would do, and starting to use it."""

from dataclasses import dataclass, replace

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import CatalogAsset, CatalogAssetStatus
from wah_server.services.catalog.patterns import Subject
from wah_server.services.catalog.places import find_place
from wah_server.services.catalog.schema_checks import problems
from wah_server.services.catalog.schema_file import PathRule, Schema, bad_schema, parse_schema
from wah_server.services.catalog.schema_in_use import conflicts, new_unique_keys
from wah_server.services.catalog.schema_store import find_schema, save_schema

PARTS = ("locations", "fields", "roles", "types", "counters", "paths")


@dataclass(frozen=True)
class SchemaChange:
    schema: Schema
    lines: list[str]  # every change, in everyday words; empty when nothing changes


def check_schema(db: Session, text: str) -> SchemaChange:
    """What loading this schema.yml would change. 422 if it can't be used."""
    schema = parse_schema(text)
    old = find_schema(db)
    found = problems(schema) or conflicts(db, old, schema)
    if found:
        raise bad_schema(found)
    return SchemaChange(schema, _changes(db, old, schema) if old else ["the first schema"])


def load_schema(db: Session, actor: Actor, text: str) -> SchemaChange:
    """Check a schema.yml and start using it: all of it, or nothing."""
    change = check_schema(db, text)
    if not change.lines:
        return change
    old = find_schema(db)
    save_schema(db, actor, change.schema)
    if old is not None:
        for asset, key in new_unique_keys(db, old, change.schema):
            asset.unique_key = key
    db.flush()
    return change


def _changes(db: Session, old: Schema, new: Schema) -> list[str]:
    lines: list[str] = []
    for part in PARTS:
        before, after = getattr(old, part), getattr(new, part)
        lines += [f"{part}: '{key}' is new" for key in after if key not in before]
        lines += [f"{part}: '{key}' is gone" for key in before if key not in after]
        for key in after:
            if key in before and before[key] != after[key]:
                lines.append(f"{part}: '{key}' changes" + _touched(db, part, key, after[key], new))
    return lines


def _touched(db: Session, part: str, key: str, value: object, new: Schema) -> str:
    """How many assets a changed type or path is about, and a sample of the new path."""
    if part not in {"types", "paths"}:
        return ""
    stmt = select(func.count()).where(
        CatalogAsset.type == key, CatalogAsset.status != CatalogAssetStatus.DELETED
    )
    count = f" ({db.scalar(stmt)} assets)"
    if part == "types" or not isinstance(value, list):
        return count
    return f"{count}, new ones go to e.g. {_sample(db, key, value, new)}"


def _sample(db: Session, key: str, rules: list[PathRule], new: Schema) -> str:
    """The newest asset's folder as the new schema makes it, or else the pattern."""
    stmt = select(CatalogAsset).where(CatalogAsset.type == key).order_by(CatalogAsset.id.desc())
    asset = db.scalar(stmt.limit(1))
    try:
        # Its standard path, also when it uses one that people made.
        subject = replace(Subject.of(asset), path_name=None) if asset else None
        folder = find_place(db, new, key, subject).folder if subject else None
    except AppError:
        folder = None
    return folder or next((rule.folder for rule in rules if rule.folder), "nowhere")
