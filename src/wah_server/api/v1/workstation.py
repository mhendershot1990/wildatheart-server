"""The calling workstation's own setup, from its launcher (dev-docs/04 This Mac)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.admin import WorkstationOut, WorkstationRegister, WorkstationUpdate
from wah_server.schemas.storage import MountOut, MountSet
from wah_server.services import workstation_mounts, workstations
from wah_server.services.own_workstation import own_workstation, register_own

router = APIRouter(prefix="/workstation", tags=["workstation"])
Anyone = Annotated[Principal, Depends(require("me"))]
Owner = Annotated[Principal, Depends(require("workstation.own"))]


@router.get("", response_model=WorkstationOut)
def get_own(principal: Anyone) -> WorkstationOut:
    with transaction(write=False) as db:
        return WorkstationOut.model_validate(own_workstation(db, principal.actor))


@router.post("", response_model=WorkstationOut)
def register(body: WorkstationRegister, principal: Owner) -> WorkstationOut:
    """Find or add the calling workstation. Safe to repeat: the launcher does at each sign-in."""
    with transaction(write=True) as db:
        return WorkstationOut.model_validate(register_own(db, principal.actor, body))


@router.patch("", response_model=WorkstationOut)
def update_own(body: WorkstationUpdate, principal: Owner) -> WorkstationOut:
    with transaction(write=True) as db:
        uuid = own_workstation(db, principal.actor).uuid
        station = workstations.update_workstation(db, principal.actor, uuid, body, None)
        return WorkstationOut.model_validate(station)


@router.get("/mounts", response_model=list[MountOut])
def list_own_mounts(principal: Anyone) -> list[MountOut]:
    with transaction(write=False) as db:
        uuid = own_workstation(db, principal.actor).uuid
        return [MountOut.model_validate(m) for m in workstation_mounts.mounts_for(db, uuid)]


@router.put("/mounts/{root_key}", response_model=MountOut)
def set_own_mount(root_key: str, body: MountSet, principal: Owner) -> MountOut:
    with transaction(write=True) as db:
        uuid = own_workstation(db, principal.actor).uuid
        path = body.mount_path
        mount = workstation_mounts.set_mount(db, principal.actor, uuid, root_key, path)
        return MountOut.model_validate(mount)


@router.delete("/mounts/{root_key}", status_code=204)
def remove_own_mount(root_key: str, principal: Owner) -> Response:
    with transaction(write=True) as db:
        uuid = own_workstation(db, principal.actor).uuid
        workstation_mounts.remove_mount(db, principal.actor, uuid, root_key)
    return Response(status_code=204)
