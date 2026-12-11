"""All /api/v1 routes."""

from fastapi import APIRouter

from wah_server.api.v1 import (
    admin,
    admin_system,
    audit,
    auth,
    projects,
    rolls,
    shoot_metadata,
    system,
)

router = APIRouter(prefix="/api/v1")
for module in (system, auth, admin, admin_system, audit, projects, shoot_metadata, rolls):
    router.include_router(module.router)
