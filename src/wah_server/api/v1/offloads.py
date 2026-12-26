"""Offload registration endpoints (dev-docs/04 Offloads)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.models import Offload
from wah_server.schemas.offloads import (
    CommitOut,
    JobsAdded,
    ManifestCommit,
    ManifestPage,
    OffloadOut,
    OffloadStart,
    OffloadUpdate,
)
from wah_server.services import (
    offload_actions,
    offload_commit,
    offload_edit,
    offload_jobs,
    offload_register,
    staged_manifest,
)
from wah_server.services.common import get_by_uuid
from wah_server.services.offload_commit import Committed

router = APIRouter(tags=["offloads"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Writer = Annotated[Principal, Depends(require("offloads.write"))]


@router.post("/offloads", response_model=OffloadOut, status_code=201)
def start_offload(body: OffloadStart, principal: Writer) -> OffloadOut:
    with transaction(write=True) as db:
        return OffloadOut.model_validate(offload_register.start_offload(db, principal, body))


@router.get("/offloads/{uuid}", response_model=OffloadOut)
def get_offload(uuid: str, _: Reader) -> OffloadOut:
    with transaction(write=False) as db:
        return OffloadOut.model_validate(get_by_uuid(db, Offload, uuid))


@router.patch("/offloads/{uuid}", response_model=OffloadOut)
def update_offload(uuid: str, body: OffloadUpdate, principal: Writer) -> OffloadOut:
    with transaction(write=True) as db:
        return OffloadOut.model_validate(offload_edit.update_offload(db, principal, uuid, body))


@router.post("/offloads/{uuid}/manifest")
def add_manifest_page(uuid: str, body: ManifestPage, _: Writer) -> dict[str, int]:
    with transaction(write=True) as db:
        return {"staged": staged_manifest.add_manifest_page(db, uuid, body)}


@router.post("/offloads/{uuid}/manifest/commit", response_model=CommitOut)
def commit_manifest(uuid: str, body: ManifestCommit, principal: Writer) -> CommitOut:
    with transaction(write=True) as db:
        return _committed(offload_commit.commit_manifest(db, principal, uuid, body))


@router.post("/offloads/{uuid}/copy-jobs", response_model=CommitOut)
def add_copy_jobs(uuid: str, body: JobsAdded, principal: Writer) -> CommitOut:
    with transaction(write=True) as db:
        return _committed(offload_jobs.add_jobs(db, principal, uuid, body))


@router.post("/offloads/{uuid}/cancel", response_model=OffloadOut)
def cancel_offload(uuid: str, principal: Writer) -> OffloadOut:
    with transaction(write=True) as db:
        return OffloadOut.model_validate(offload_actions.cancel_offload(db, principal.actor, uuid))


def _committed(done: Committed) -> CommitOut:
    return CommitOut(
        offload=OffloadOut.model_validate(done.offload),
        card_format=done.card_format,
        clip_count=done.clip_count,
        files_by_plan_state=dict(done.by_state),
        plan_pages=done.plan_pages,
    )
