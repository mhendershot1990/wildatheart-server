"""What already exists that a new schema.yml would break."""

from collections import Counter
from collections.abc import Iterator

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from wah_server.errors import AppError
from wah_server.models import (
    ADMIN_ROLE,
    Asset,
    AssetFile,
    AssetLink,
    AssetStatus,
    FileStatus,
    User,
)
from wah_server.services.catalog.drafts import fits
from wah_server.services.catalog.patterns import Subject
from wah_server.services.catalog.presets import all_presets, preset_problems
from wah_server.services.catalog.schema_file import Schema
from wah_server.services.catalog.unique import unique_key

EXISTS = Asset.status != AssetStatus.DELETED


def conflicts(db: Session, old: Schema | None, new: Schema) -> list[str]:
    """Every reason the schema can't be used yet; the assets have to be corrected first."""
    found = [*_roles(db, new), *_types(db, new), *_locations(db, new)]
    if found or old is None:
        return found
    found = [*_homes(db, new), *_links(db, new), *_fields(db, old, new), *_presets(db, new)]
    return found or _repeats(db, old, new)


def new_unique_keys(db: Session, old: Schema, new: Schema) -> Iterator[tuple[Asset, str | None]]:
    """The key of every asset whose type changes what must be unique."""
    kept = new.types.keys() & old.types.keys()
    changed = [key for key in kept if new.types[key].unique != old.types[key].unique]
    for asset in db.scalars(select(Asset).where(EXISTS, Asset.type.in_(changed))):
        yield asset, unique_key(new, asset.type, Subject.of(asset))


def _roles(db: Session, new: Schema) -> Iterator[str]:
    stmt = select(User.username, User.role).where(User.is_active).order_by(User.username)
    for username, role in db.execute(stmt):
        if role != ADMIN_ROLE and role not in new.roles:
            yield f"roles: {username} still has the role '{role}'"


def _types(db: Session, new: Schema) -> Iterator[str]:
    used = select(Asset.type, func.count()).where(EXISTS).group_by(Asset.type)
    for key, count in db.execute(used):
        if key not in new.types:
            yield f"types: '{key}' can't be removed, {count} assets use it"


def _locations(db: Session, new: Schema) -> Iterator[str]:
    files = select(AssetFile.location).where(AssetFile.status != FileStatus.DELETED)
    assets = select(Asset.location).where(EXISTS, Asset.location.is_not(None))
    for key in sorted(set(db.scalars(files)) | {key for key in db.scalars(assets) if key}):
        if key not in new.locations:
            yield f"locations: '{key}' can't be removed, it is in use"


def _homes(db: Session, new: Schema) -> Iterator[str]:
    home = aliased(Asset)
    stmt = (
        select(Asset.type, home.type, func.count())
        .outerjoin(home, home.id == Asset.home_id)
        .where(EXISTS)
        .group_by(Asset.type, home.type)
    )
    for key, home_type, count in db.execute(stmt):
        allowed = new.types[key].belongs_to
        if home_type is None and allowed:
            yield f"{key}: {count} assets don't belong to anything yet"
        elif home_type is not None and home_type not in allowed:
            yield f"{key}: {count} assets belong to a '{home_type}'"


def _links(db: Session, new: Schema) -> Iterator[str]:
    other = aliased(Asset)
    stmt = (
        select(Asset.type, AssetLink.kind, other.type, func.count())
        .join(AssetLink, AssetLink.asset_id == Asset.id)
        .join(other, other.id == AssetLink.other_id)
        .where(EXISTS)
        .group_by(Asset.type, AssetLink.kind, other.type)
    )
    for key, kind, other_type, count in db.execute(stmt):
        if other_type not in getattr(new.types[key], kind.value):
            yield f"{key}: {count} are linked to a '{other_type}' ({kind.value})"


def _fields(db: Session, old: Schema, new: Schema) -> Iterator[str]:
    changed = [key for key in new.types if key in old.types and _fields_differ(old, new, key)]
    stmt = select(Asset.type, Asset.fields).where(EXISTS, Asset.type.in_(changed))
    broken: Counter[tuple[str, str]] = Counter()
    for key, fields in db.execute(stmt.execution_options(yield_per=1000)):
        for name, value in fields.items():
            if name not in new.types[key].fields or not fits(new.fields[name], value):
                broken[key, name] += 1
    for (key, name), count in broken.items():
        yield f"{key}: {count} assets have a '{name}' the new schema doesn't allow"


def _presets(db: Session, new: Schema) -> Iterator[str]:
    """Paths people made that use something the new schema doesn't have."""
    for key, named in all_presets(db).items():
        for name, preset in named.items():
            for problem in preset_problems(new, key, preset):
                yield f"{key}: the path '{name}': {problem}"


def _fields_differ(old: Schema, new: Schema, key: str) -> bool:
    before = {name: old.fields[name] for name in old.types[key].fields}
    return before != {name: new.fields[name] for name in new.types[key].fields}


def _repeats(db: Session, old: Schema, new: Schema) -> list[str]:
    seen: dict[tuple[str, str | None], str] = {}
    found: list[str] = []
    try:
        for asset, key in new_unique_keys(db, old, new):
            if key is not None and (asset.type, key) in seen:
                other = seen[asset.type, key]
                found.append(f"{asset.type}: '{other}' and '{asset.name}' would be the same")
            seen[asset.type, key] = asset.name
    except AppError as error:  # a value that has to be unique is blank
        found.append(error.message)
    return found
