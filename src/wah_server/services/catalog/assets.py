"""Recording assets and their files, and telling tools where files go."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import CatalogAsset
from wah_server.schemas.catalog import AssetDraft, AssetIn, PlaceOut
from wah_server.services import audit
from wah_server.services.catalog.drafts import Place, check_draft, find_place, refused
from wah_server.services.catalog.files import record_files
from wah_server.services.catalog.patterns import Subject, compare_key
from wah_server.services.catalog.schema_file import Schema
from wah_server.services.catalog.schema_store import current_schema
from wah_server.services.common import PageRequest
from wah_server.services.storage_roots import get_active_root
from wah_server.services.workstation_mounts import require_mount


def ask_place(db: Session, actor: Actor, draft: AssetDraft) -> PlaceOut:
    """Where new files of an asset go, on the Mac that asks. Can be refused."""
    schema = current_schema(db)
    place = find_place(schema, draft.type, check_draft(db, schema, draft))
    if place.location is None or place.folder is None:
        raise refused(f"{schema.types[draft.type].label} has no folder of its own.")
    if actor.workstation_id is None:
        raise AppError(409, "no_workstation", "The server doesn't know this Mac yet.")
    mount = require_mount(db, actor.workstation_id, get_active_root(db, place.location))
    absolute = f"{mount.rstrip('/')}/{place.folder}"
    return PlaceOut(location=place.location, folder=place.folder, absolute_folder=absolute)


def save_asset(db: Session, actor: Actor, message: AssetIn) -> tuple[CatalogAsset, bool]:
    """Record an asset and its files; True if it is new. Sending it again adds nothing twice.

    After the first time only files and metadata change: the server's name and fields count.
    """
    asset = db.scalar(select(CatalogAsset).where(CatalogAsset.uuid == str(message.id)))
    if asset is None:
        asset = _create(db, actor, message)
        record_files(db, asset, message.files)
        return asset, True
    if asset.type != message.type:
        raise AppError(409, "id_taken", f"That id already belongs to '{asset.name}'.")
    changed = record_files(db, asset, message.files)
    if message.metadata and message.metadata != asset.details:
        asset.details = message.metadata
        changed = True
    if changed:
        audit.record(db, actor, "catalog.asset.update", asset)
    return asset, False


def list_assets(
    db: Session, type_key: str | None, belongs_to: UUID | None, page: PageRequest
) -> tuple[Sequence[CatalogAsset], str | None]:
    """Assets, newest first; the cursor is the last row id."""
    stmt = select(CatalogAsset).order_by(CatalogAsset.id.desc()).limit(page.limit + 1)
    if type_key is not None:
        stmt = stmt.where(CatalogAsset.type == type_key)
    if belongs_to is not None:
        home = select(CatalogAsset.id).where(CatalogAsset.uuid == str(belongs_to))
        stmt = stmt.where(CatalogAsset.home_id == home.scalar_subquery())
    if page.cursor is not None and page.cursor.isdigit():
        stmt = stmt.where(CatalogAsset.id < int(page.cursor))
    rows = db.scalars(stmt).all()
    more = len(rows) > page.limit
    return rows[: page.limit], str(rows[page.limit - 1].id) if more else None


def _create(db: Session, actor: Actor, message: AssetIn) -> CatalogAsset:
    schema = current_schema(db)
    subject = check_draft(db, schema, message)
    if subject.name is None:
        raise refused(f"{schema.types[message.type].label} needs a name.")
    place = _place_for(schema, message, subject)
    asset = CatalogAsset(
        uuid=str(message.id),
        type=message.type,
        name=subject.name,
        home=subject.home,
        sources=subject.sources,
        location=place.location,
        folder=place.folder,
        unique_key=_unique_key(db, schema, message.type, subject),
        fields=subject.fields,
        details=message.metadata,
    )
    db.add(asset)
    db.flush()
    after = {"type": asset.type, "name": asset.name, "folder": asset.folder, **asset.fields}
    audit.record(db, actor, "catalog.asset.create", asset, audit.Change(after=after))
    return asset


def _place_for(schema: Schema, message: AssetIn, subject: Subject) -> Place:
    """Files that already exist are recorded even when their folder can't be worked out."""
    try:
        return find_place(schema, message.type, subject)
    except AppError:
        if message.files:
            return Place()
        raise


def _unique_key(db: Session, schema: Schema, type_key: str, subject: Subject) -> str | None:
    rule = schema.types[type_key]
    if not rule.unique:
        return None
    home = subject.home.uuid if subject.home else ""
    known = {"parent": home, "name": subject.name, **subject.fields}
    for part in rule.unique:
        if not known.get(part):
            raise refused(f"{rule.label} needs a {part}.")
    key = compare_key("/".join(str(known[part]) for part in rule.unique))
    taken = select(CatalogAsset.name).where(
        CatalogAsset.type == type_key, CatalogAsset.unique_key == key
    )
    name = db.scalar(taken)
    if name is not None:
        same = " and ".join(part for part in rule.unique if part != "parent")
        raise AppError(409, "not_unique", f"'{name}' already has the same {same}.")
    return key
