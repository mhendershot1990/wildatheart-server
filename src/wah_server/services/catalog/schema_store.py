"""Loading schema.yml, and the accepted copies the server runs on."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import CatalogAsset, CatalogSchema, StorageRoot
from wah_server.schemas.storage import StorageRootCreate
from wah_server.services import audit, storage_roots
from wah_server.services.catalog.schema_checks import problems
from wah_server.services.catalog.schema_file import Schema, bad_schema


def find_schema(db: Session) -> Schema | None:
    """The schema in use, if one was loaded."""
    row = _newest(db)
    return Schema.model_validate(row.body) if row else None


def current_schema(db: Session) -> Schema:
    """The schema in use, or 409 when none was loaded."""
    return schema_at(db, current_id(db))


def current_id(db: Session) -> int:
    """Which accepted copy is in use, or 409."""
    row = _newest(db)
    if row is None:
        raise AppError(409, "no_schema", "No schema is loaded on the server yet.")
    return row.id


def schema_at(db: Session, layout_id: int) -> Schema:
    """The schema in use, with the paths and counters of the copy an asset started with."""
    newest = _newest(db)
    if newest is None or newest.id == layout_id:
        return Schema.model_validate(db.get_one(CatalogSchema, layout_id).body)
    old = Schema.model_validate(db.get_one(CatalogSchema, layout_id).body)
    schema = Schema.model_validate(newest.body)
    schema.paths |= old.paths
    schema.counters |= old.counters
    return schema


def layout_for(db: Session, home: CatalogAsset | None) -> tuple[int, Schema]:
    """What something new in `home` uses: the schema in use, or the one a project started with."""
    schema = current_schema(db)
    while home is not None:
        if schema.types[home.type].keeps_layout:
            return home.schema_id, schema_at(db, home.schema_id)
        home = home.home
    return current_id(db), schema


def has_old_layout(db: Session, asset: CatalogAsset) -> bool:
    """Whether new files in it would go elsewhere under the schema in use."""
    schema = current_schema(db)
    if not schema.types[asset.type].keeps_layout:
        return False
    kept = schema_at(db, asset.schema_id).paths
    return any(kept.get(key) != schema.paths.get(key) for key in types_inside(schema, asset.type))


def types_inside(schema: Schema, type_key: str) -> set[str]:
    """Every type that can be somewhere in this one."""
    found: set[str] = set()
    wanted = {type_key}
    while wanted:
        homes, wanted = wanted, set()
        for key, rule in schema.types.items():
            if key not in found and homes.intersection(rule.belongs_to):
                wanted.add(key)
        found |= wanted
    return found


def save_schema(db: Session, actor: Actor, schema: Schema) -> None:
    """Start using a schema whose changes were checked."""
    found = problems(schema)
    if found:
        raise bad_schema(found)
    _add_locations(db, actor, schema)
    row = CatalogSchema(body=schema.model_dump(mode="json"))
    db.add(row)
    db.flush()
    audit.record(db, actor, "catalog.schema.load", row)


def _newest(db: Session) -> CatalogSchema | None:
    return db.scalar(select(CatalogSchema).order_by(CatalogSchema.id.desc()).limit(1))


def _add_locations(db: Session, actor: Actor, schema: Schema) -> None:
    known = set(db.scalars(select(StorageRoot.key)))
    for key, location in schema.locations.items():
        if location.has_files and key not in known:
            data = StorageRootCreate(key=key, label=location.label)
            storage_roots.create_root(db, actor, data)
