"""What a copying tool can offer: where files can belong, what they can be, and their fields."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import CatalogAsset, CatalogAssetStatus
from wah_server.schemas.catalog import CopyChoices, FieldChoice, HomeChoice, TypeChoice
from wah_server.services.catalog.patterns import needed_tokens, tokens
from wah_server.services.catalog.schema_file import PathRule, Schema
from wah_server.services.catalog.schema_store import layout_for
from wah_server.services.common import get_by_uuid


def copy_choices(db: Session, home_id: UUID | None) -> CopyChoices:
    """What can be chosen inside `home`, or at the top without one."""
    home = get_by_uuid(db, CatalogAsset, str(home_id)) if home_id else None
    _, schema = layout_for(db, home)
    copied = _copied_types(schema)
    inside = [key for key in _homes_of(schema, copied) if _fits_in(schema, key, home)]
    return CopyChoices(
        homes_label=" / ".join(schema.types[key].label for key in inside) or None,
        homes=_homes(db, home, inside),
        types=[
            TypeChoice(
                key=key, label=schema.types[key].label, fields=_fields(db, schema, key, home)
            )
            for key in copied
            if home is not None and _fits_in(schema, key, home)
        ],
    )


def _copied_types(schema: Schema) -> list[str]:
    """Types whose files arrive as they are: nothing is in them, and they go in a plain folder."""
    homes = {home for rule in schema.types.values() for home in rule.belongs_to}
    return [
        key
        for key, rule in schema.types.items()
        if key not in homes and not rule.follows and _has_plain_folder(schema, key)
    ]


def _has_plain_folder(schema: Schema, key: str) -> bool:
    """Whether the folder is known before the files are: no new name, number or source."""
    rules = schema.paths.get(key, [])
    unknown = {"name", "source", *schema.counters}
    return bool(rules) and all(
        rule.folder
        and not rule.file
        and rule.location != "source"
        and not unknown.intersection(token.partition(".")[0] for token in tokens(rule.folder))
        for rule in rules
    )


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
    rule, paths = schema.types[key], schema.paths[key]
    return [
        FieldChoice(
            key=name,
            label=name.replace("_", " ").capitalize(),
            kind=schema.fields[name].kind,
            choices=schema.fields[name].choices,
            required=name not in rule.defaults and all(_needs(path, name) for path in paths),
            names_folder=any(_names_folder(path, name) for path in paths),
            known=_known(db, home, name) if schema.fields[name].kind == "text" else [],
        )
        for name in rule.fields
    ]


def _needs(path: PathRule, name: str) -> bool:
    return name in {token.partition(".")[0] for token in needed_tokens(path.folder or "")}


def _names_folder(path: PathRule, name: str) -> bool:
    return (path.folder or "").rpartition("/")[2] in {f"{{{name}}}", f"{{{name}?}}"}


def _known(db: Session, home: CatalogAsset, name: str) -> list[str]:
    value = CatalogAsset.fields[name].as_string()
    stmt = select(value).where(
        CatalogAsset.home_id == home.id,
        CatalogAsset.status == CatalogAssetStatus.ACTIVE,
        value.is_not(None),
    )
    return list(db.scalars(stmt.distinct().order_by(value)))
