"""Studio-wide settings (dev-docs/04 Settings)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.app_settings import CodeTemplateIn, CodeTemplateOut
from wah_server.services import project_code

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
