"""Loading schema.yml, and the accepted copy the server runs on."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import CatalogAsset, CatalogSchema, StorageRoot
from wah_server.schemas.storage import StorageRootCreate
from wah_server.services import audit, storage_roots
from wah_server.services.catalog.schema_checks import problems
from wah_server.services.catalog.schema_file import Schema, bad_schema, parse_schema


def load_schema(db: Session, actor: Actor, text: str) -> Schema:
    """Check a schema.yml and start using it: all of it, or nothing."""
    schema = parse_schema(text)
    found = problems(schema) + _still_used(db, schema)
    if found:
        raise bad_schema(found)
    _add_locations(db, actor, schema)
    row = CatalogSchema(body=schema.model_dump(mode="json"))
    db.add(row)
    db.flush()
    audit.record(db, actor, "catalog.schema.load", row)
    return schema


def current_schema(db: Session) -> Schema:
    """The schema in use, or 409 when none was loaded."""
    row = db.scalar(select(CatalogSchema).order_by(CatalogSchema.id.desc()).limit(1))
    if row is None:
        raise AppError(409, "no_schema", "No schema is loaded on the server yet.")
    return Schema.model_validate(row.body)


def _still_used(db: Session, schema: Schema) -> list[str]:
    used = db.scalars(select(CatalogAsset.type).distinct().order_by(CatalogAsset.type))
    return [f"{t}: can't be removed, assets still use it" for t in used if t not in schema.types]


def _add_locations(db: Session, actor: Actor, schema: Schema) -> None:
    known = set(db.scalars(select(StorageRoot.key)))
    for key, location in schema.locations.items():
        if location.has_files and key not in known:
            data = StorageRootCreate(key=key, label=location.label)
            storage_roots.create_root(db, actor, data)
