"""Pipeline config export/import, admins only (dev-docs/04 Pipeline config)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse

from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.pipeline import ImportReport, PipelineConfig
from wah_server.services.pipeline_config.export import export_dict
from wah_server.services.pipeline_config.importer import run_import
from wah_server.services.pipeline_config.yaml_io import export_yaml, parse_yaml

router = APIRouter(prefix="/admin/pipeline", tags=["admin"])
Admin = Annotated[Principal, Depends(require("pipeline.config"))]


@router.get("/export", response_model=PipelineConfig)
def export_json(_: Admin) -> dict[str, Any]:
    with transaction(write=False) as db:
        return export_dict(db)


@router.get("/export.yaml", response_class=PlainTextResponse)
def export_as_yaml(_: Admin) -> PlainTextResponse:
    with transaction(write=False) as db:
        return PlainTextResponse(export_yaml(db), media_type="application/yaml")


@router.post("/import", response_model=ImportReport)
def import_json(
    body: PipelineConfig, principal: Admin, dry_run: bool = False, archive_missing: bool = False
) -> ImportReport:
    changes = run_import(principal.actor, body, dry_run=dry_run, archive=archive_missing)
    return ImportReport(dry_run=dry_run, changes=changes)


@router.post("/import.yaml", response_model=ImportReport)
async def import_yaml(
    request: Request, principal: Admin, dry_run: bool = False, archive_missing: bool = False
) -> ImportReport:
    """The same, with the YAML file as the request body."""
    config = parse_yaml((await request.body()).decode("utf-8", errors="replace"))
    changes = run_import(principal.actor, config, dry_run=dry_run, archive=archive_missing)
    return ImportReport(dry_run=dry_run, changes=changes)
