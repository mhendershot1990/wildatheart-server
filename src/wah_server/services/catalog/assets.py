"""Recording assets and their files, and listing them."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import CatalogAsset, CatalogAssetStatus, CatalogLinkKind
from wah_server.schemas.catalog import AssetDraft, AssetIn, PlaceOut
from wah_server.services import audit
from wah_server.services.catalog.drafts import check_draft, check_required, refused
from wah_server.services.catalog.files import record_files
from wah_server.services.catalog.links import set_links
from wah_server.services.catalog.patterns import Subject
from wah_server.services.catalog.places import Place, find_place, mounted
from wah_server.services.catalog.roles import require_create
from wah_server.services.catalog.schema_store import current_schema, layout_for
from wah_server.services.catalog.unique import check_unique, unique_key
from wah_server.services.common import PageRequest


@dataclass(frozen=True)
class NewAsset:
    """A checked draft, ready to be saved."""

    draft: AssetDraft
    id: UUID
    subject: Subject
    place: Place
    status: CatalogAssetStatus = CatalogAssetStatus.ACTIVE
    count_key: str | None = None
    number: int | None = None


@dataclass(frozen=True)
class AssetFilter:
    type: str | None = None
    belongs_to: UUID | None = None
    status: CatalogAssetStatus = CatalogAssetStatus.ACTIVE


def ask_place(db: Session, actor: Actor, draft: AssetDraft) -> PlaceOut:
    """The folder where an asset's files go, on the Mac that asks. Can be refused."""
    subject = check_draft(db, current_schema(db), draft)
    _, schema = layout_for(db, subject.home)
    require_create(db, actor, schema.types[draft.type])
    check_required(schema.types[draft.type], subject)
    place = find_place(db, schema, draft.type, subject)
    if place.location is None or place.folder is None:
        raise refused(f"{schema.types[draft.type].label} has no folder of its own.")
    absolute = f"{mounted(db, actor, place.location)}/{place.folder}"
    return PlaceOut(location=place.location, folder=place.folder, absolute_folder=absolute)


def save_asset(
    db: Session, actor: Actor, message: AssetIn, place: Place | None = None
) -> tuple[CatalogAsset, bool]:
    """Record an asset and its files; True if it is new. Sending it again adds nothing twice.

    After the first time only files and metadata change: the server's name and fields count.
    `place`: where its files belong, when that isn't up to its own type.
    """
    asset = find_sent(db, message.id, message.type)
    if asset is None:
        schema = current_schema(db)
        subject = check_draft(db, schema, message)
        if not message.files:
            check_required(schema.types[message.type], subject)
        place = place or place_for(db, message, subject)
        asset = create_asset(db, actor, NewAsset(message, message.id, subject, place))
        asset.details = message.metadata
        record_files(db, asset, message.files)
        return asset, True
    changed = record_files(db, asset, message.files)
    if message.metadata and message.metadata != asset.details:
        asset.details = message.metadata
        changed = True
    if changed:
        audit.record(db, actor, "catalog.asset.update", asset)
    return asset, False


def find_sent(db: Session, asset_id: UUID, type_key: str) -> CatalogAsset | None:
    """The asset a tool told the server about before, or 409 if its id is another type's."""
    asset = db.scalar(select(CatalogAsset).where(CatalogAsset.uuid == str(asset_id)))
    if asset is not None and asset.type != type_key:
        raise AppError(409, "id_taken", f"That id already belongs to '{asset.name}'.")
    return asset


def create_asset(db: Session, actor: Actor, new: NewAsset) -> CatalogAsset:
    """Save a new asset with its links."""
    layout_id, schema = layout_for(db, new.subject.home)
    type_key, subject = new.draft.type, new.subject
    rule = schema.types[type_key]
    require_create(db, actor, rule)
    if subject.name is None:
        raise refused(f"{rule.label} needs a name.")
    key = unique_key(schema, type_key, subject)
    check_unique(db, schema, type_key, key)
    asset = CatalogAsset(
        uuid=str(new.id),
        type=type_key,
        name=subject.name,
        status=new.status,
        home=subject.home,
        schema_id=layout_id,
        location=new.place.location,
        folder=new.place.folder,
        path_name=subject.path_name,
        unique_key=key,
        count_key=new.count_key,
        number=new.number,
        fields=subject.fields,
        details={},
    )
    db.add(asset)
    db.flush()
    set_links(db, asset, CatalogLinkKind.MADE_FROM, subject.sources)
    set_links(db, asset, CatalogLinkKind.USED_IN, subject.used_in)
    after = {"type": asset.type, "name": asset.name, "folder": asset.folder, **asset.fields}
    audit.record(db, actor, "catalog.asset.create", asset, audit.Change(after=after))
    return asset


def list_assets(
    db: Session, wanted: AssetFilter, page: PageRequest
) -> tuple[Sequence[CatalogAsset], str | None]:
    """Assets, newest first; the cursor is the last row id. Sidecars only when asked for."""
    stmt = (
        select(CatalogAsset)
        .where(CatalogAsset.status == wanted.status)
        .order_by(CatalogAsset.id.desc())
        .limit(page.limit + 1)
    )
    if wanted.type is not None:
        stmt = stmt.where(CatalogAsset.type == wanted.type)
    else:
        types = current_schema(db).types.items()
        stmt = stmt.where(CatalogAsset.type.not_in([key for key, rule in types if rule.follows]))
    if wanted.belongs_to is not None:
        home = select(CatalogAsset.id).where(CatalogAsset.uuid == str(wanted.belongs_to))
        stmt = stmt.where(CatalogAsset.home_id == home.scalar_subquery())
    if page.cursor is not None and page.cursor.isdigit():
        stmt = stmt.where(CatalogAsset.id < int(page.cursor))
    rows = db.scalars(stmt).all()
    more = len(rows) > page.limit
    return rows[: page.limit], str(rows[page.limit - 1].id) if more else None


def place_for(db: Session, message: AssetIn, subject: Subject) -> Place:
    """Files that already exist are recorded even when their folder can't be worked out."""
    _, schema = layout_for(db, subject.home)
    try:
        return find_place(db, schema, message.type, subject)
    except AppError:
        if message.files:
            return Place()
        raise
