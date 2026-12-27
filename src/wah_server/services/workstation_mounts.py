"""Where each workstation mounts each storage root (dev-docs/02 workstations.mounts)."""

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import StorageRoot, Workstation
from wah_server.services import audit
from wah_server.services.common import get_by_uuid
from wah_server.services.storage_roots import find_root, get_active_root


@dataclass(frozen=True)
class Mount:
    storage_root_key: str
    mount_path: str


def mounts_for(db: Session, workstation_uuid: str) -> list[Mount]:
    """A workstation's mounts by root key, by its uuid."""
    return _listed(get_by_uuid(db, Workstation, workstation_uuid))


def own_mounts(db: Session, workstation_id: int) -> list[Mount]:
    """The calling workstation's mounts, by its internal id."""
    return _listed(db.get_one(Workstation, workstation_id))


def _listed(station: Workstation) -> list[Mount]:
    return [Mount(key, path) for key, path in sorted(station.mounts.items())]


def mount_path(db: Session, workstation_id: int, root: StorageRoot) -> str | None:
    """Where a workstation sees a root, or None if it doesn't mount it."""
    return db.get_one(Workstation, workstation_id).mounts.get(root.key)


def absolute_path(
    db: Session, workstation_id: int | None, root: StorageRoot | None, path: str | None
) -> str | None:
    """A path on a root as the workstation sees it, or None if it doesn't mount it."""
    if workstation_id is None or root is None or path is None:
        return None
    mount = mount_path(db, workstation_id, root)
    return None if mount is None else f"{mount.rstrip('/')}/{path}"


def require_mount(db: Session, workstation_id: int, root: StorageRoot) -> str:
    """The mount path, or 409 root_not_mounted naming the root and workstation."""
    path = mount_path(db, workstation_id, root)
    if path is None:
        station = db.get_one(Workstation, workstation_id)
        raise AppError(
            409,
            "root_not_mounted",
            f"Location '{root.key}' isn't mounted on {station.display_name}.",
            {"storage_root": root.key, "workstation": station.uuid},
        )
    return path


def check_roots(db: Session, root_keys: Iterable[str]) -> None:
    """Every key must be an active storage root (404 unknown, 409 archived)."""
    for key in root_keys:
        get_active_root(db, key)


def set_mount(db: Session, actor: Actor, workstation_uuid: str, root_key: str, path: str) -> Mount:
    """Add or change where a workstation mounts a root."""
    station = get_by_uuid(db, Workstation, workstation_uuid)
    check_roots(db, [root_key])
    old = station.mounts.get(root_key)
    station.mounts = {**station.mounts, root_key: path}
    db.flush()
    change = audit.Change(
        None if old is None else {"mount_path": old},
        {"storage_root": root_key, "mount_path": path},
    )
    audit.record(db, actor, "workstation.mount.set", station, change)
    return Mount(root_key, path)


def remove_mount(db: Session, actor: Actor, workstation_uuid: str, root_key: str) -> None:
    """Forget where a workstation mounts a root (no-op if it has none)."""
    station = get_by_uuid(db, Workstation, workstation_uuid)
    find_root(db, root_key)
    if root_key not in station.mounts:
        return
    before = {"storage_root": root_key, "mount_path": station.mounts[root_key]}
    station.mounts = {k: v for k, v in station.mounts.items() if k != root_key}
    db.flush()
    audit.record(db, actor, "workstation.mount.remove", station, audit.Change(before=before))
