"""Storage roots and workstation mounts (dev-docs/04 Storage roots and mounts)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from wah_server.api.deps import if_match, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.schemas.storage import (
    MountOut,
    MountSet,
    StorageRootCreate,
    StorageRootOut,
    StorageRootUpdate,
)
from wah_server.services import storage_roots, workstation_mounts

router = APIRouter(tags=["pipeline"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Manager = Annotated[Principal, Depends(require("pipeline.manage"))]
StationsAdmin = Annotated[Principal, Depends(require("workstations.manage"))]
Anyone = Annotated[Principal, Depends(require("me"))]
Version = Annotated[int | None, Depends(if_match)]


@router.get("/storage-roots", response_model=list[StorageRootOut])
def list_roots(_: Reader, archived: bool = False) -> list[StorageRootOut]:
    with transaction(write=False) as db:
        rows = storage_roots.list_roots(db, include_archived=archived)
        return [StorageRootOut.model_validate(r) for r in rows]


@router.post("/storage-roots", response_model=StorageRootOut, status_code=201)
def create_root(body: StorageRootCreate, principal: Manager) -> StorageRootOut:
    with transaction(write=True) as db:
        return StorageRootOut.model_validate(storage_roots.create_root(db, principal.actor, body))


@router.patch("/storage-roots/{uuid}", response_model=StorageRootOut)
def update_root(
    uuid: str, body: StorageRootUpdate, principal: Manager, version: Version
) -> StorageRootOut:
    with transaction(write=True) as db:
        root = storage_roots.update_root(db, principal.actor, uuid, body, version)
        return StorageRootOut.model_validate(root)


@router.post("/storage-roots/{uuid}/archive", response_model=StorageRootOut)
def archive_root(uuid: str, principal: Manager, version: Version) -> StorageRootOut:
    with transaction(write=True) as db:
        root = storage_roots.archive_root(db, principal.actor, uuid, version)
        return StorageRootOut.model_validate(root)


@router.get("/workstation/mounts", response_model=list[MountOut])
def my_mounts(principal: Anyone) -> list[MountOut]:
    """The calling workstation's mounts (from X-WAH-Workstation), e.g. for the launcher."""
    if principal.actor.workstation_id is None:
        raise AppError(422, "workstation_required", "Send X-WAH-Workstation.")
    with transaction(write=False) as db:
        rows = workstation_mounts.own_mounts(db, principal.actor.workstation_id)
        return [MountOut.model_validate(m) for m in rows]


@router.get("/admin/workstations/{uuid}/mounts", response_model=list[MountOut])
def list_mounts(uuid: str, _: StationsAdmin) -> list[MountOut]:
    with transaction(write=False) as db:
        return [MountOut.model_validate(m) for m in workstation_mounts.mounts_for(db, uuid)]


@router.put("/admin/workstations/{uuid}/mounts/{root_key}", response_model=MountOut)
def set_mount(uuid: str, root_key: str, body: MountSet, principal: StationsAdmin) -> MountOut:
    with transaction(write=True) as db:
        mount = workstation_mounts.set_mount(db, principal.actor, uuid, root_key, body.mount_path)
        return MountOut.model_validate(mount)


@router.delete("/admin/workstations/{uuid}/mounts/{root_key}", status_code=204)
def remove_mount(uuid: str, root_key: str, principal: StationsAdmin) -> Response:
    with transaction(write=True) as db:
        workstation_mounts.remove_mount(db, principal.actor, uuid, root_key)
    return Response(status_code=204)
