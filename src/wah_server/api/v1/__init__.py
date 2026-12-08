"""All /api/v1 routes."""

from fastapi import APIRouter

from wah_server.api.v1 import (
    admin,
    admin_system,
    asset_types,
    audit,
    auth,
    copy_rules,
    offloads,
    path_profiles,
    project_assets,
    projects,
    rolls,
    shoot_metadata,
    system,
)

router = APIRouter(prefix="/api/v1")
for module in (
    system,
    auth,
    admin,
    admin_system,
    audit,
    projects,
    shoot_metadata,
    rolls,
    asset_types,
    path_profiles,
    project_assets,
    copy_rules,
    offloads,
):
    router.include_router(module.router)
