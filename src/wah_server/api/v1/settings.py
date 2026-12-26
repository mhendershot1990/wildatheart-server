"""Studio-wide settings (dev-docs/04 Settings)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.app_settings import (
    AutomaticTagsIn,
    AutomaticTagsOut,
    CodeTemplateIn,
    CodeTemplateOut,
    ProjectFolderIn,
    ProjectFolderOut,
)
from wah_server.services import automatic_tags, project_code, project_root

router = APIRouter(prefix="/settings", tags=["settings"])
Manager = Annotated[Principal, Depends(require("pipeline.manage"))]
Version = Annotated[int | None, Depends(if_match)]


@router.get("/project-code-template", response_model=CodeTemplateOut)
def get_code_template(_: Manager) -> CodeTemplateOut:
    with transaction(write=False) as db:
        return CodeTemplateOut(**vars(project_code.describe_template(db)))


@router.put("/project-code-template", response_model=CodeTemplateOut)
def put_code_template(
    body: CodeTemplateIn, principal: Manager, version: Version
) -> CodeTemplateOut:
    """Set the template New project suggests codes from; null goes back to typed codes."""
    with transaction(write=True) as db:
        saved = project_code.set_code_template(db, principal.actor, body.template, version)
        return CodeTemplateOut(**vars(saved))


@router.get("/project-folder", response_model=ProjectFolderOut)
def get_project_folder(_: Manager) -> ProjectFolderOut:
    with transaction(write=False) as db:
        return ProjectFolderOut(**vars(project_root.describe_project_folder(db)))


@router.put("/project-folder", response_model=ProjectFolderOut)
def put_project_folder(
    body: ProjectFolderIn, principal: Manager, version: Version
) -> ProjectFolderOut:
    """Choose the path template that names new project folders."""
    with transaction(write=True) as db:
        key = body.path_template
        saved = project_root.set_project_folder(db, principal.actor, key, version)
        return ProjectFolderOut(**vars(saved))


@router.get("/automatic-tags", response_model=AutomaticTagsOut)
def get_automatic_tags(_: Manager) -> AutomaticTagsOut:
    with transaction(write=False) as db:
        return AutomaticTagsOut(**vars(automatic_tags.describe_automatic_tags(db)))


@router.put("/automatic-tags", response_model=AutomaticTagsOut)
def put_automatic_tags(
    body: AutomaticTagsIn, principal: Manager, version: Version
) -> AutomaticTagsOut:
    """Replace the list that tags files on every offload."""
    with transaction(write=True) as db:
        saved = automatic_tags.set_automatic_tags(db, principal.actor, body.rows, version)
        return AutomaticTagsOut(**vars(saved))
