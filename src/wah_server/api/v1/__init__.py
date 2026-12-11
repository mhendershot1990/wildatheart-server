"""All /api/v1 routes."""

from fastapi import APIRouter

from wah_server.api.v1 import (
    admin,
    admin_system,
    admin_transfers,
    asset_types,
    audit,
    auth,
    clips,
    copy_rules,
    events,
    issues,
    offloads,
    path_profiles,
    pipeline,
    project_assets,
    project_fields,
    projects,
    resolve_config,
    resolve_jobs,
    resolve_worker,
    rolls,
    shoot_metadata,
    software,
    storage_roots,
    system,
)

router = APIRouter(prefix="/api/v1")
for module in (
    system,
    auth,
    admin,
    admin_system,
    audit,
    project_fields,
    projects,
    shoot_metadata,
    rolls,
    asset_types,
    path_profiles,
    project_assets,
    copy_rules,
    offloads,
    issues,
    admin_transfers,
    clips,
    software,
    storage_roots,
    pipeline,
    resolve_config,
    resolve_jobs,
    resolve_worker,
    events,
):
    router.include_router(module.router)
