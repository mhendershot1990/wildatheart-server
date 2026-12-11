"""Project field endpoints (dev-docs/04 Project fields)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.project_fields import (
    OptionCreate,
    OptionOut,
    OptionUpdate,
    ProjectFieldCreate,
    ProjectFieldOut,
    ProjectFieldUpdate,
)
from wah_server.services import project_field_options, project_fields, project_variables

router = APIRouter(tags=["pipeline"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Manager = Annotated[Principal, Depends(require("pipeline.manage"))]
Version = Annotated[int | None, Depends(if_match)]


@router.get("/project-fields", response_model=list[ProjectFieldOut])
def list_fields(_: Reader, archived: bool = False) -> list[ProjectFieldOut]:
    with transaction(write=False) as db:
        rows = project_fields.list_fields(db, include_archived=archived)
        return [ProjectFieldOut.model_validate(f) for f in rows]


@router.post("/project-fields", response_model=ProjectFieldOut, status_code=201)
def create_field(body: ProjectFieldCreate, principal: Manager) -> ProjectFieldOut:
    with transaction(write=True) as db:
        field = project_fields.create_field(db, principal.actor, body)
        return ProjectFieldOut.model_validate(field)


@router.patch("/project-fields/{uuid}", response_model=ProjectFieldOut)
def update_field(
    uuid: str, body: ProjectFieldUpdate, principal: Manager, version: Version
) -> ProjectFieldOut:
    with transaction(write=True) as db:
        field = project_fields.update_field(db, principal.actor, uuid, body, version)
        return ProjectFieldOut.model_validate(field)


@router.post("/project-fields/{uuid}/archive", response_model=ProjectFieldOut)
def archive_field(uuid: str, principal: Manager, version: Version) -> ProjectFieldOut:
    with transaction(write=True) as db:
        field = project_fields.archive_field(db, principal.actor, uuid, version)
        return ProjectFieldOut.model_validate(field)


@router.post("/project-fields/{uuid}/options", response_model=OptionOut, status_code=201)
def create_option(uuid: str, body: OptionCreate, principal: Manager) -> OptionOut:
    with transaction(write=True) as db:
        option = project_field_options.create_option(db, principal.actor, uuid, body)
        return OptionOut.model_validate(option)


@router.patch("/project-field-options/{uuid}", response_model=OptionOut)
def update_option(uuid: str, body: OptionUpdate, principal: Manager, version: Version) -> OptionOut:
    with transaction(write=True) as db:
        option = project_field_options.update_option(db, principal.actor, uuid, body, version)
        return OptionOut.model_validate(option)


@router.post("/project-field-options/{uuid}/archive", response_model=OptionOut)
def archive_option(uuid: str, principal: Manager, version: Version) -> OptionOut:
    with transaction(write=True) as db:
        option = project_field_options.archive_option(db, principal.actor, uuid, version)
        return OptionOut.model_validate(option)


@router.get("/projects/{uuid}/variables", response_model=dict[str, Any])
def project_variables_of(uuid: str, _: Reader) -> dict[str, Any]:
    """The template variables this project fills in, e.g. for a path preview."""
    with transaction(write=False) as db:
        return project_variables.variables_for(db, uuid)
