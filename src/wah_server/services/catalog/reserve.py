"""Holding a path, and a number, before a tool writes a file."""

from dataclasses import replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import CatalogAsset, CatalogAssetStatus, CatalogFile, CatalogFileStatus
from wah_server.schemas.catalog import ReserveIn, ReservePreview
from wah_server.services.catalog.assets import NewAsset, create_asset, find_sent
from wah_server.services.catalog.drafts import check_draft, check_required, refused
from wah_server.services.catalog.files import LIVE
from wah_server.services.catalog.patterns import compare_key
from wah_server.services.catalog.places import counter_of, file_paths, mounted, path_rule
from wah_server.services.catalog.roles import require_create
from wah_server.services.catalog.schema_store import current_schema, layout_for
from wah_server.services.catalog.unique import count_key, next_number


def reserve(db: Session, actor: Actor, message: ReserveIn) -> CatalogAsset:
    """Give a new asset its paths and hold them. Asking again gives the same answer."""
    known = find_sent(db, message.id, message.type)
    if known is not None:
        if known.status is CatalogAssetStatus.DELETED:
            raise AppError(409, "released", "Those paths were released. Ask with a new id.")
        return known
    new, paths = _next_free(db, message)
    mounted(db, actor, new.place.location or "")
    asset = create_asset(db, actor, new)
    asset.files = [
        CatalogFile(
            location=new.place.location,
            path=path,
            path_key=compare_key(path),
            status=CatalogFileStatus.RESERVED,
        )
        for path in paths
    ]
    db.flush()
    return asset


def preview(db: Session, actor: Actor, message: ReserveIn) -> ReservePreview:
    """The paths it would get right now, refused for the same reasons. Holds nothing."""
    new, paths = _next_free(db, message)
    require_create(db, actor, current_schema(db).types[message.type])
    root = mounted(db, actor, new.place.location or "")
    return ReservePreview(paths=[f"{root}/{path}" for path in paths])


def _next_free(db: Session, message: ReserveIn) -> tuple[NewAsset, list[str]]:
    """The asset with its paths. With a counter: the next number whose paths are free."""
    subject = check_draft(db, current_schema(db), message)
    _, schema = layout_for(db, subject.home)
    check_required(schema.types[message.type], subject)
    held = CatalogAssetStatus.RESERVED
    counter = counter_of(schema, path_rule(db, schema, message.type, subject))
    if counter is None:
        place, paths = file_paths(db, schema, message.type, subject, message.file_names)
        owner = _owner(db, place.location, paths)
        if owner is not None:
            raise AppError(409, "path_taken", f"'{owner.name}' already has a file there.")
        return NewAsset(message, message.id, subject, place, held), paths
    key = count_key(schema, counter, message.type, subject)
    number = next_number(db, key, schema.counters[counter].start)
    while True:
        counted = replace(subject, numbers={counter: number})
        place, paths = file_paths(db, schema, message.type, counted, message.file_names)
        if _owner(db, place.location, paths) is None:
            return NewAsset(message, message.id, counted, place, held, key, number), paths
        number += 1


def _owner(db: Session, location: str | None, paths: list[str]) -> CatalogAsset | None:
    """The asset that already has one of these paths."""
    keys = {compare_key(path) for path in paths}
    if len(keys) < len(paths):
        raise refused("Two of these files would get the same name.")
    stmt = (
        select(CatalogAsset)
        .join(CatalogAsset.files)
        .where(
            CatalogFile.location == location,
            CatalogFile.path_key.in_(keys),
            CatalogFile.status.in_(LIVE),
        )
    )
    return db.scalars(stmt).first()
