"""Storage roots: the shares files are written to (dev-docs/02 storage_roots)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import PRIMARY_ROOT, StorageRoot
from wah_server.schemas.storage import StorageRootCreate, StorageRootUpdate
from wah_server.services import audit
from wah_server.services.common import ensure_version, get_by_uuid

AUDITED_FIELDS = ["key", "label", "description", "archived_at"]


def list_roots(db: Session, *, include_archived: bool = False) -> list[StorageRoot]:
    """Every storage root by key; archived ones only when asked for."""
    stmt = select(StorageRoot).order_by(StorageRoot.key)
    if not include_archived:
        stmt = stmt.where(StorageRoot.archived_at.is_(None))
    return list(db.scalars(stmt))


def find_root(db: Session, key: str) -> StorageRoot:
    """A storage root by key, archived or not (404 if unknown)."""
    root = db.scalar(select(StorageRoot).where(StorageRoot.key == key))
    if root is None:
        raise AppError(404, "unknown_storage_root", f"No storage root '{key}'.", {"key": key})
    return root


def get_active_root(db: Session, key: str) -> StorageRoot:
    """A storage root new path templates and mounts may use (404 unknown, 409 archived)."""
    root = find_root(db, key)
    if root.archived_at is not None:
        raise AppError(409, "storage_root_archived", f"Storage root '{key}' is archived.")
    return root


def create_root(db: Session, actor: Actor, data: StorageRootCreate) -> StorageRoot:
    """Add a storage root; its key is permanent."""
    if db.scalar(select(StorageRoot.id).where(StorageRoot.key == data.key)) is not None:
        raise AppError(409, "storage_root_key_taken", f"Storage root '{data.key}' exists.")
    root = StorageRoot(**data.model_dump())
    db.add(root)
    db.flush()
    after = audit.snapshot(root, AUDITED_FIELDS)
    audit.record(db, actor, "storage_root.create", root, audit.Change(after=after))
    return root


def update_root(
    db: Session, actor: Actor, uuid: str, data: StorageRootUpdate, expected_version: int | None
) -> StorageRoot:
    """Edit a root's label or description."""
    root = get_by_uuid(db, StorageRoot, uuid)
    ensure_version(root, expected_version)
    before = audit.snapshot(root, AUDITED_FIELDS)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(root, field, value)
    db.flush()
    change = audit.diff(before, audit.snapshot(root, AUDITED_FIELDS))
    audit.record(db, actor, "storage_root.update", root, change)
    return root


def archive_root(db: Session, actor: Actor, uuid: str, expected_version: int | None) -> StorageRoot:
    """Stop new path templates using a root. Files and path templates already on it keep it."""
    root = get_by_uuid(db, StorageRoot, uuid)
    if root.archived_at is not None:
        return root
    ensure_version(root, expected_version)
    if root.key == PRIMARY_ROOT:
        raise AppError(409, "system_storage_root", "The primary storage root is required.")
    before = audit.snapshot(root, AUDITED_FIELDS)
    root.archived_at = utcnow()
    db.flush()
    change = audit.diff(before, audit.snapshot(root, AUDITED_FIELDS))
    audit.record(db, actor, "storage_root.archive", root, change)
    return root
