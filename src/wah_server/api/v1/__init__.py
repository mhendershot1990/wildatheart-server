"""All /api/v1 routes: the server itself (people, Macs, locations, software, backups)."""

from fastapi import APIRouter

from wah_server.api.v1 import (
    admin,
    admin_system,
    audit,
    auth,
    events,
    software,
    storage_roots,
    system,
    workstation,
)

router = APIRouter(prefix="/api/v1")
for module in (
    system,
    auth,
    admin,
    admin_system,
    audit,
    software,
    storage_roots,
    workstation,
    events,
):
    router.include_router(module.router)
