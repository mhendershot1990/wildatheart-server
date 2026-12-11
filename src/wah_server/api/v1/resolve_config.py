"""Render presets, job recipes and Resolve project references (dev-docs/04 Resolve jobs)."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, Response

from wah_server.api.deps import if_match, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.resolve_config import (
    PresetCreate,
    PresetOut,
    PresetUpdate,
    RecipeCreate,
    RecipeOut,
    RecipeUpdate,
)
from wah_server.schemas.resolve_projects import (
    ResolveProjectCreate,
    ResolveProjectOut,
    ResolveProjectUpdate,
)
from wah_server.services import job_recipes, render_presets, resolve_projects

router = APIRouter(tags=["resolve"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
PresetReader = Annotated[Principal, Depends(require("render_presets.read"))]
Manager = Annotated[Principal, Depends(require("pipeline.manage"))]
ProjectManager = Annotated[Principal, Depends(require("projects.manage"))]
Version = Annotated[int | None, Depends(if_match)]
FILENAME = r"^[A-Za-z0-9 ._()-]{1,200}$"


@router.get("/render-presets", response_model=list[PresetOut])
def list_presets(_: PresetReader, archived: bool = False) -> list[PresetOut]:
    with transaction(write=False) as db:
        rows = render_presets.list_presets(db, include_archived=archived)
        return [PresetOut.model_validate(p) for p in rows]


@router.post("/render-presets", response_model=PresetOut, status_code=201)
def create_preset(body: PresetCreate, principal: Manager) -> PresetOut:
    with transaction(write=True) as db:
        return PresetOut.model_validate(render_presets.create_preset(db, principal.actor, body))


@router.patch("/render-presets/{uuid}", response_model=PresetOut)
def update_preset(uuid: str, body: PresetUpdate, principal: Manager, version: Version) -> PresetOut:
    with transaction(write=True) as db:
        preset = render_presets.update_preset(db, principal.actor, uuid, body, version)
        return PresetOut.model_validate(preset)


@router.post("/render-presets/{uuid}/archive", response_model=PresetOut)
def archive_preset(uuid: str, principal: Manager, version: Version) -> PresetOut:
    with transaction(write=True) as db:
        preset = render_presets.archive_preset(db, principal.actor, uuid, version)
        return PresetOut.model_validate(preset)


@router.put("/render-presets/{uuid}/file", response_model=PresetOut)
def upload_preset_file(
    uuid: str,
    principal: Manager,
    content: Annotated[bytes, Body(media_type="application/xml")],
    filename: Annotated[str, Query(pattern=FILENAME)],
) -> PresetOut:
    """The exported Resolve preset (.xml), sent as the raw request body."""
    with transaction(write=True) as db:
        preset = render_presets.set_preset_file(db, principal.actor, uuid, filename, content)
        return PresetOut.model_validate(preset)


@router.get("/render-presets/{uuid}/file", response_class=Response)
def download_preset_file(uuid: str, _: PresetReader) -> Response:
    """For ImportRenderPreset; compare `preset_file_sha256` first to skip unchanged files."""
    with transaction(write=False) as db:
        name, content = render_presets.preset_file(db, uuid)
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    return Response(content, media_type="application/xml", headers=headers)


@router.get("/job-recipes", response_model=list[RecipeOut])
def list_recipes(_: Reader, archived: bool = False) -> list[RecipeOut]:
    with transaction(write=False) as db:
        rows = job_recipes.list_recipes(db, include_archived=archived)
        return [RecipeOut.model_validate(r) for r in rows]


@router.post("/job-recipes", response_model=RecipeOut, status_code=201)
def create_recipe(body: RecipeCreate, principal: Manager) -> RecipeOut:
    with transaction(write=True) as db:
        return RecipeOut.model_validate(job_recipes.create_recipe(db, principal.actor, body))


@router.patch("/job-recipes/{uuid}", response_model=RecipeOut)
def update_recipe(uuid: str, body: RecipeUpdate, principal: Manager, version: Version) -> RecipeOut:
    with transaction(write=True) as db:
        recipe = job_recipes.update_recipe(db, principal.actor, uuid, body, version)
        return RecipeOut.model_validate(recipe)


@router.post("/job-recipes/{uuid}/archive", response_model=RecipeOut)
def archive_recipe(uuid: str, principal: Manager, version: Version) -> RecipeOut:
    with transaction(write=True) as db:
        recipe = job_recipes.archive_recipe(db, principal.actor, uuid, version)
        return RecipeOut.model_validate(recipe)


@router.get("/projects/{uuid}/resolve-projects", response_model=list[ResolveProjectOut])
def list_resolve_projects(uuid: str, _: Reader, archived: bool = False) -> list[ResolveProjectOut]:
    with transaction(write=False) as db:
        rows = resolve_projects.list_for_project(db, uuid, include_archived=archived)
        return [ResolveProjectOut.model_validate(r) for r in rows]


@router.post("/projects/{uuid}/resolve-projects", response_model=ResolveProjectOut, status_code=201)
def create_resolve_project(
    uuid: str, body: ResolveProjectCreate, principal: ProjectManager
) -> ResolveProjectOut:
    with transaction(write=True) as db:
        reference = resolve_projects.create_reference(db, principal.actor, uuid, body)
        return ResolveProjectOut.model_validate(reference)


@router.patch("/resolve-projects/{uuid}", response_model=ResolveProjectOut)
def update_resolve_project(
    uuid: str, body: ResolveProjectUpdate, principal: ProjectManager, version: Version
) -> ResolveProjectOut:
    with transaction(write=True) as db:
        reference = resolve_projects.update_reference(db, principal.actor, uuid, body, version)
        return ResolveProjectOut.model_validate(reference)


@router.post("/resolve-projects/{uuid}/archive", response_model=ResolveProjectOut)
def archive_resolve_project(
    uuid: str, principal: ProjectManager, version: Version
) -> ResolveProjectOut:
    with transaction(write=True) as db:
        reference = resolve_projects.archive_reference(db, principal.actor, uuid, version)
        return ResolveProjectOut.model_validate(reference)
