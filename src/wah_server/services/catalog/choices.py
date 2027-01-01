"""What a copying tool can offer: where files can belong, what they can be, and their fields."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import CatalogAsset, CatalogAssetStatus, Workstation
from wah_server.schemas.catalog import (
    CopyChoices,
    FieldChoice,
    HomeChoice,
    LocationChoice,
    TypeChoice,
)
from wah_server.services.catalog.copy_paths import (
    is_plain,
    named_after,
    path_choices,
    variables,
)
from wah_server.services.catalog.roles import is_admin
from wah_server.services.catalog.schema_file import Schema
from wah_server.services.catalog.schema_store import layout_for
from wah_server.services.common import get_by_uuid


def copy_choices(db: Session, actor: Actor, home_id: UUID | None) -> CopyChoices:
    """What can be chosen inside `home`, or at the top without one."""
    home = get_by_uuid(db, CatalogAsset, str(home_id)) if home_id else None
    _, schema = layout_for(db, home)
    copied = _copied_types(schema)
    inside = [key for key in _homes_of(schema, copied) if _fits_in(schema, key, home)]
    types = [key for key in copied if home and _fits_in(schema, key, home)]
    usual = _usual_location(schema, types, home) if home else None
    return CopyChoices(
        homes_label=" / ".join(schema.types[key].label for key in inside) or None,
        homes=_homes(db, home, inside),
        types=_types(db, schema, types, home) if home else [],
        location=usual,
        locations=_locations(db, actor, schema, usual) if home else [],
        can_edit_paths=is_admin(db, actor),
    )


def _usual_location(schema: Schema, types: list[str], home: CatalogAsset) -> str | None:
    """Where the schema puts all of these, if that is one place."""
    rules = [rule for key in types for rule in schema.paths[key]]
    found = {home.location if rule.location == "parent" else rule.location for rule in rules}
    return found.pop() if len(found) == 1 else None


def _locations(
    db: Session, actor: Actor, schema: Schema, usual: str | None
) -> list[LocationChoice]:
    station = actor.workstation_id
    mounts = {} if station is None else db.get_one(Workstation, station).mounts
    return [
        LocationChoice(key=key, label=location.label)
        for key, location in schema.locations.items()
        if location.has_files and (key in mounts or key == usual)
    ]


def _types(db: Session, schema: Schema, types: list[str], home: CatalogAsset) -> list[TypeChoice]:
    return [
        TypeChoice(
            key=key,
            label=schema.types[key].label,
            fields=_fields(db, schema, key, home),
            paths=path_choices(db, schema, key),
            variables=variables(schema, key, home),
        )
        for key in types
    ]


def _copied_types(schema: Schema) -> list[str]:
    """Types whose files arrive as they are: nothing is in them, and they go in a plain folder."""
    homes = {home for rule in schema.types.values() for home in rule.belongs_to}
    return [
        key
        for key, rule in schema.types.items()
        if key not in homes and not rule.follows and _is_plain(schema, key)
    ]


def _is_plain(schema: Schema, key: str) -> bool:
    rules = schema.paths.get(key, [])
    return bool(rules) and all(is_plain(schema, rule) for rule in rules)


def _homes_of(schema: Schema, copied: list[str]) -> list[str]:
    """Every type on the way down to something that can be copied."""
    found: set[str] = set()
    todo = set(copied)
    while todo:
        todo = {home for key in todo for home in schema.types[key].belongs_to} - found
        found |= todo
    return [key for key in schema.types if key in found]


def _fits_in(schema: Schema, key: str, home: CatalogAsset | None) -> bool:
    belongs_to = schema.types[key].belongs_to
    return home.type in belongs_to if home else not belongs_to


def _homes(db: Session, home: CatalogAsset | None, types: list[str]) -> list[HomeChoice]:
    stmt = select(CatalogAsset).where(
        CatalogAsset.type.in_(types),
        CatalogAsset.home_id == (home.id if home else None),
        CatalogAsset.status == CatalogAssetStatus.ACTIVE,
    )
    rows = db.scalars(stmt.order_by(CatalogAsset.name, CatalogAsset.id))
    return [HomeChoice(id=row.uuid, name=row.name, folder=row.folder) for row in rows]


def _fields(db: Session, schema: Schema, key: str, home: CatalogAsset) -> list[FieldChoice]:
    source = named_after(schema, key)
    return [
        FieldChoice(
            key=name,
            label=name.replace("_", " ").capitalize(),
            kind=schema.fields[name].kind,
            choices=schema.fields[name].choices,
            names_folder=name == source,
            known=_known(db, home, name) if schema.fields[name].kind == "text" else [],
        )
        for name in schema.types[key].fields
    ]


def _known(db: Session, home: CatalogAsset, name: str) -> list[str]:
    value = CatalogAsset.fields[name].as_string()
    stmt = select(value).where(
        CatalogAsset.home_id == home.id,
        CatalogAsset.status == CatalogAssetStatus.ACTIVE,
        value.is_not(None),
    )
    return list(db.scalars(stmt.distinct().order_by(value)))
