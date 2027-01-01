"""Correcting an asset, and removing one that was added by mistake."""

from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import (
    CatalogAsset,
    CatalogAssetStatus,
    CatalogFileStatus,
    CatalogLink,
    CatalogLinkKind,
)
from wah_server.schemas.catalog import AssetDraft, AssetEdit
from wah_server.services import audit
from wah_server.services.catalog.drafts import check_draft, check_required
from wah_server.services.catalog.files import drop_file
from wah_server.services.catalog.links import set_links
from wah_server.services.catalog.patterns import Subject
from wah_server.services.catalog.places import find_place
from wah_server.services.catalog.roles import require_create
from wah_server.services.catalog.schema_file import Schema
from wah_server.services.catalog.schema_store import current_schema, layout_for
from wah_server.services.catalog.unique import check_unique, unique_key
from wah_server.services.common import ensure_version, get_by_uuid

AUDITED = ["name", "folder", "path_name", "fields"]


def edit_asset(
    db: Session, actor: Actor, uuid: str, edit: AssetEdit, expected_version: int | None
) -> CatalogAsset:
    """Correct a name, fields or links. Its folder only follows while nothing is in it."""
    asset = _open(db, uuid, expected_version)
    _, schema = layout_for(db, asset)
    subject = check_draft(db, schema, _edited(asset, edit))
    check_required(schema.types[asset.type], subject)
    before = audit.snapshot(asset, AUDITED)
    settled = _has_files(asset, but=CatalogFileStatus.DELETED) or _has_children(db, asset)
    if settled:
        _refuse_locked(schema, asset, subject)
    key = unique_key(schema, asset.type, subject)
    check_unique(db, schema, asset.type, key, but=asset.id)
    if not settled:
        place = find_place(db, schema, asset.type, subject)
        asset.location, asset.folder = place.location, place.folder
        asset.path_name = subject.path_name
    asset.name = subject.name or asset.name
    asset.fields = subject.fields
    asset.unique_key = key
    set_links(db, asset, CatalogLinkKind.MADE_FROM, subject.sources)
    set_links(db, asset, CatalogLinkKind.USED_IN, subject.used_in)
    db.flush()
    change = audit.diff(before, audit.snapshot(asset, AUDITED))
    audit.record(db, actor, "catalog.asset.edit", asset, change)
    return asset


def remove_asset(db: Session, actor: Actor, uuid: str, expected_version: int | None) -> None:
    """Take away an asset nothing depends on, and free the paths held for it."""
    asset = _open(db, uuid, expected_version)
    require_create(db, actor, current_schema(db).types[asset.type])
    if _has_files(asset, but=CatalogFileStatus.RESERVED):
        raise _in_use(asset, "it has files")
    if _has_children(db, asset):
        raise _in_use(asset, "there are things in it")
    if _is_used(db, asset):
        raise _in_use(asset, "something else was made from it or uses it")
    for file in asset.files:
        drop_file(file)
    asset.status = CatalogAssetStatus.DELETED
    asset.unique_key = None  # so its code can be used again
    db.flush()
    audit.record(db, actor, "catalog.asset.remove", asset)


def use_new_layout(db: Session, actor: Actor, uuid: str, expected_version: int | None) -> None:
    """New files of this asset, and of everything in it, follow the schema in use now."""
    asset = _open(db, uuid, expected_version)
    asset.schema_id, _ = layout_for(db, None)
    inside = CatalogAsset.home_id == asset.id
    while homes := list(db.scalars(select(CatalogAsset.id).where(inside))):
        inside = CatalogAsset.home_id.in_(homes)
        moved = update(CatalogAsset).where(CatalogAsset.id.in_(homes))
        db.execute(moved.values(schema_id=asset.schema_id))
    db.flush()
    audit.record(db, actor, "catalog.asset.new_layout", asset)


def _open(db: Session, uuid: str, expected_version: int | None) -> CatalogAsset:
    asset = get_by_uuid(db, CatalogAsset, uuid)
    if asset.status is CatalogAssetStatus.DELETED:
        raise AppError(409, "removed", f"'{asset.name}' was removed.")
    ensure_version(asset, expected_version)
    return asset


def _edited(asset: CatalogAsset, edit: AssetEdit) -> AssetDraft:
    """The asset as it would be: what the edit leaves out stays the same."""
    made_from = [UUID(a.uuid) for a in asset.linked(CatalogLinkKind.MADE_FROM)]
    used_in = [UUID(a.uuid) for a in asset.linked(CatalogLinkKind.USED_IN)]
    return AssetDraft(
        type=asset.type,
        belongs_to=UUID(asset.home.uuid) if asset.home else None,
        name=edit.name or asset.name,
        made_from=made_from if edit.made_from is None else edit.made_from,
        used_in=used_in if edit.used_in is None else edit.used_in,
        fields={**asset.fields, **edit.fields},
        path_name=edit.path_name if "path_name" in edit.model_fields_set else asset.path_name,
    )


def _refuse_locked(schema: Schema, asset: CatalogAsset, subject: Subject) -> None:
    """Codes are in paths, so they are fixed once files or other assets use them."""
    if subject.path_name != asset.path_name:
        message = f"The path of '{asset.name}' can't change: it is already in use."
        raise AppError(409, "field_locked", message, {"field": "path_name"})
    for key in schema.types[asset.type].unique:
        if key in subject.fields and subject.fields[key] != asset.fields.get(key):
            message = f"The {key} of '{asset.name}' can't change: it is already in use."
            raise AppError(409, "field_locked", message, {"field": key})


def _has_files(asset: CatalogAsset, *, but: CatalogFileStatus) -> bool:
    return any(f.status not in {but, CatalogFileStatus.DELETED} for f in asset.files)


def _has_children(db: Session, asset: CatalogAsset) -> bool:
    stmt = select(CatalogAsset.id).where(
        CatalogAsset.home_id == asset.id, CatalogAsset.status != CatalogAssetStatus.DELETED
    )
    return db.scalar(stmt.limit(1)) is not None


def _is_used(db: Session, asset: CatalogAsset) -> bool:
    stmt = (
        select(CatalogLink.asset_id)
        .join(CatalogAsset, CatalogAsset.id == CatalogLink.asset_id)
        .where(CatalogLink.other_id == asset.id, CatalogAsset.status != CatalogAssetStatus.DELETED)
    )
    return db.scalar(stmt.limit(1)) is not None


def _in_use(asset: CatalogAsset, why: str) -> AppError:
    return AppError(409, "in_use", f"'{asset.name}' can't be removed: {why}.")
