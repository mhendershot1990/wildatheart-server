"""Software distribution endpoints (dev-docs/04 Software, 07 Software distribution)."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends

from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.models import SoftwareRelease
from wah_server.schemas.software import SoftwareOut, SyncStarted
from wah_server.services import software, software_sync

router = APIRouter(tags=["software"])
Reader = Annotated[Principal, Depends(require("software.read"))]
AdminReader = Annotated[Principal, Depends(require("admin.read"))]
Syncer = Annotated[Principal, Depends(require("software.sync"))]
Manager = Annotated[Principal, Depends(require("software.manage"))]


def _out(row: SoftwareRelease) -> SoftwareOut:
    share = get_settings().software_share_path.strip("/")
    return SoftwareOut(
        uuid=row.uuid,
        package=row.package,
        version=row.version,
        artifact_name=row.artifact_name,
        nas_relative_path=f"{share}/{row.nas_relative_path}",
        sha256=row.sha256,
        size_bytes=row.size_bytes,
        min_server_api=row.min_server_api,
        status=row.status,
        promoted_at=row.promoted_at,
        synced_at=row.synced_at,
    )


@router.get("/software", response_model=list[SoftwareOut])
def promoted_software(_: Reader) -> list[SoftwareOut]:
    """What every workstation should be running. Clients verify downloads against `sha256`."""
    with transaction(write=False) as db:
        return [_out(row) for row in software.promoted(db)]


@router.get("/admin/software", response_model=list[SoftwareOut])
def all_software(_: AdminReader) -> list[SoftwareOut]:
    with transaction(write=False) as db:
        return [_out(row) for row in software.list_releases(db)]


@router.post("/admin/software/sync", response_model=SyncStarted, status_code=202)
def start_sync(principal: Syncer, background: BackgroundTasks) -> SyncStarted:
    settings = get_settings()
    software_sync.check_ready(settings)  # missing folder/token is a 409 now, not a log line
    background.add_task(software_sync.sync_in_background, principal.actor)
    return SyncStarted()


@router.post("/admin/software/{uuid}/promote", response_model=SoftwareOut)
def promote(uuid: str, principal: Manager) -> SoftwareOut:
    with transaction(write=True) as db:
        return _out(software.promote(db, principal.actor, uuid))


@router.post("/admin/software/{uuid}/retire", response_model=SoftwareOut)
def retire(uuid: str, principal: Manager) -> SoftwareOut:
    with transaction(write=True) as db:
        return _out(software.retire(db, principal.actor, uuid))
