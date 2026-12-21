"""Project endpoints (dev-docs/04 Projects and shoot metadata)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, page_request, require
from wah_server.auth import permissions
from wah_server.auth.principal import Principal
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.models import ProjectStatus
from wah_server.schemas.common import Page
from wah_server.schemas.projects import (
    ProjectCreate,
    ProjectDetail,
    ProjectFolderPreview,
    ProjectFolderPreviewRequest,
    ProjectOut,
    ProjectUpdate,
    SkeletonCreated,
    SkeletonFolderOut,
)
from wah_server.services import project_root, projects, skeleton
from wah_server.services.common import PageRequest

router = APIRouter(prefix="/projects", tags=["projects"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Manager = Annotated[Principal, Depends(require("projects.manage"))]
Version = Annotated[int | None, Depends(if_match)]
Paging = Annotated[PageRequest, Depends(page_request)]


@router.get("", response_model=Page[ProjectOut])
def list_projects(_: Reader, page: Paging, status: ProjectStatus | None = None) -> Page[ProjectOut]:
    with transaction(write=False) as db:
        rows, next_cursor = projects.list_projects(db, status, page)
        items = [ProjectOut.model_validate(p) for p in rows]
    return Page[ProjectOut](items=items, next_cursor=next_cursor)


@router.post("", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectCreate, principal: Manager) -> ProjectOut:
    if body.root_path is not None:
        permissions.check(principal, "projects.root_path")
    with transaction(write=True) as db:
        return ProjectOut.model_validate(projects.create_project(db, principal.actor, body))


@router.post("/folder-preview", response_model=ProjectFolderPreview)
def preview_folder(body: ProjectFolderPreviewRequest, principal: Manager) -> ProjectFolderPreview:
    """Where New project would put the folder with these values. Creates nothing."""
    if body.root_path is not None:
        permissions.check(principal, "projects.root_path")
    with transaction(write=False) as db:
        found = project_root.preview_project_folder(
            db, body.code, body.name, body.fields, body.root_path
        )
        return ProjectFolderPreview(
            storage_root=found.storage_root.key,
            storage_root_label=found.storage_root.label,
            root_path=found.root_path,
            missing=found.missing,
            problem=found.problem,
            taken=found.taken,
            suggested_code=found.suggested_code,
        )


@router.get("/{uuid}", response_model=ProjectDetail)
def get_project(uuid: str, _: Reader) -> ProjectDetail:
    with transaction(write=False) as db:
        summary = projects.get_project_summary(db, uuid)
        project = ProjectOut.model_validate(summary.project)
    return ProjectDetail(
        **project.model_dump(),
        rolls_total=sum(summary.rolls_by_status.values()),
        rolls_by_status=summary.rolls_by_status,
    )


@router.patch("/{uuid}", response_model=ProjectOut)
def update_project(
    uuid: str, body: ProjectUpdate, principal: Manager, version: Version
) -> ProjectOut:
    if body.root_path is not None:
        permissions.check(principal, "projects.root_path")
    with transaction(write=True) as db:
        project = projects.update_project(db, principal.actor, uuid, body, version)
        return ProjectOut.model_validate(project)


@router.post("/{uuid}/archive", response_model=ProjectOut)
def archive_project(uuid: str, principal: Manager, version: Version) -> ProjectOut:
    with transaction(write=True) as db:
        project = projects.archive_project(db, principal.actor, uuid, version)
        return ProjectOut.model_validate(project)


@router.get("/{uuid}/skeleton", response_model=list[SkeletonFolderOut])
def get_skeleton(uuid: str, principal: Reader) -> list[SkeletonFolderOut]:
    """The empty folders a new project needs, for the launcher to create."""
    with transaction(write=False) as db:
        folders = skeleton.project_skeleton(db, uuid, principal.actor.workstation_id)
        return [SkeletonFolderOut(**vars(f)) for f in folders]


@router.post("/{uuid}/skeleton", response_model=SkeletonCreated)
def create_skeleton(uuid: str, principal: Manager) -> SkeletonCreated:
    """Create the folders on the roots this server mounts (WAH_SERVER_MOUNTS)."""
    mounts = get_settings().server_mounts
    with transaction(write=True) as db:
        result = skeleton.create_skeleton(db, principal.actor, uuid, mounts)
        return SkeletonCreated(**vars(result))
