"""Where each workstation mounts each storage root (dev-docs/02 workstation_mounts)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import PRIMARY_ROOT, StorageRoot, Workstation, WorkstationMount
from wah_server.services import audit
from wah_server.services.common import get_by_uuid
from wah_server.services.storage_roots import find_root, get_active_root


def list_mounts(db: Session, workstation: Workstation) -> list[WorkstationMount]:
    """A workstation's mounts, by root key."""
    stmt = select(WorkstationMount).where(WorkstationMount.workstation_id == workstation.id)
    return sorted(db.scalars(stmt), key=lambda m: m.storage_root.key)


def mounts_for(db: Session, workstation_uuid: str) -> list[WorkstationMount]:
    """A workstation's mounts, by its uuid."""
    return list_mounts(db, get_by_uuid(db, Workstation, workstation_uuid))


def own_mounts(db: Session, workstation_id: int) -> list[WorkstationMount]:
    """The calling workstation's mounts, by its internal id."""
    return list_mounts(db, db.get_one(Workstation, workstation_id))


def mount_path(db: Session, workstation_id: int, root: StorageRoot) -> str | None:
    """Where a workstation sees a root, or None if it doesn't mount it."""
    stmt = select(WorkstationMount.mount_path).where(
        WorkstationMount.workstation_id == workstation_id,
        WorkstationMount.storage_root_id == root.id,
    )
    return db.scalar(stmt)


def require_mount(db: Session, workstation_id: int, root: StorageRoot) -> str:
    """The mount path, or 409 root_not_mounted naming the root and workstation."""
    path = mount_path(db, workstation_id, root)
    if path is None:
        station = db.get_one(Workstation, workstation_id)
        raise AppError(
            409,
            "root_not_mounted",
            f"Storage root '{root.key}' isn't mounted on {station.display_name}.",
            {"storage_root": root.key, "workstation": station.uuid},
        )
    return path


def set_mount(
    db: Session, actor: Actor, workstation_uuid: str, root_key: str, path: str
) -> WorkstationMount:
    """Add or change where a workstation mounts a root."""
    station = get_by_uuid(db, Workstation, workstation_uuid)
    root = get_active_root(db, root_key)
    mount = _existing(db, station, root)
    before = None if mount is None else {"mount_path": mount.mount_path}
    if mount is None:
        mount = WorkstationMount(workstation=station, storage_root=root, mount_path=path)
        db.add(mount)
    mount.mount_path = path
    if root.key == PRIMARY_ROOT:
        station.nas_mount_path = path  # the deprecated column mirrors the primary mount
    db.flush()
    change = audit.Change(before, {"storage_root": root.key, "mount_path": path})
    audit.record(db, actor, "workstation.mount.set", station, change)
    return mount


def remove_mount(db: Session, actor: Actor, workstation_uuid: str, root_key: str) -> None:
    """Forget where a workstation mounts a root (no-op if it has none)."""
    station = get_by_uuid(db, Workstation, workstation_uuid)
    mount = _existing(db, station, find_root(db, root_key))
    if mount is None:
        return
    before = {"storage_root": root_key, "mount_path": mount.mount_path}
    db.delete(mount)
    db.flush()
    audit.record(db, actor, "workstation.mount.remove", station, audit.Change(before=before))


def mirror_primary(db: Session, station: Workstation) -> None:
    """Keep the `primary` mount in step with the deprecated nas_mount_path."""
    root = find_root(db, PRIMARY_ROOT)
    mount = _existing(db, station, root)
    if mount is None:
        mount = WorkstationMount(workstation=station, storage_root=root)
        db.add(mount)
    mount.mount_path = station.nas_mount_path
    db.flush()


def _existing(db: Session, station: Workstation, root: StorageRoot) -> WorkstationMount | None:
    stmt = select(WorkstationMount).where(
        WorkstationMount.workstation_id == station.id,
        WorkstationMount.storage_root_id == root.id,
    )
    return db.scalar(stmt)
