"""What can't repeat: a type's `unique`, and the numbers counters hand out."""

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import CatalogAsset
from wah_server.services.catalog.drafts import refused
from wah_server.services.catalog.patterns import Subject, compare_key
from wah_server.services.catalog.schema_file import Schema


def unique_key(schema: Schema, type_key: str, subject: Subject) -> str | None:
    """What may not repeat, joined as the drives compare it. 422 if a part is blank."""
    parts = schema.types[type_key].unique
    return _joined(schema, type_key, subject, parts) if parts else None


def check_unique(
    db: Session, schema: Schema, type_key: str, key: str | None, *, but: int | None = None
) -> None:
    """409 if another asset than `but` already has this key."""
    stmt = select(CatalogAsset).where(
        CatalogAsset.type == type_key, CatalogAsset.unique_key == key, CatalogAsset.id != (but or 0)
    )
    taken = db.scalar(stmt) if key is not None else None
    if taken is not None:
        same = " and ".join(p for p in schema.types[type_key].unique if p != "parent")
        raise AppError(409, "not_unique", f"'{taken.name}' already has the same {same}.")


def count_key(schema: Schema, counter: str, type_key: str, subject: Subject) -> str:
    """What a number is counted within, e.g. this type, project and name."""
    within = schema.counters[counter].within
    counted = _joined(schema, type_key, subject, within)
    return json.dumps([counter, ",".join(within), counted], ensure_ascii=False)


def next_number(db: Session, key: str, start: int) -> int:
    """One more than the highest ever handed out: a number is never used twice."""
    highest = db.scalar(select(func.max(CatalogAsset.number)).where(CatalogAsset.count_key == key))
    return start if highest is None else highest + 1


def _joined(schema: Schema, type_key: str, subject: Subject, parts: list[str]) -> str:
    known = {
        **subject.known,
        "type": type_key,
        "parent": subject.home.uuid if subject.home else None,
    }
    for part in parts:
        if not known.get(part):
            raise refused(f"{schema.types[type_key].label} needs a {part}.")
    return compare_key("/".join(str(known[part]) for part in parts))
