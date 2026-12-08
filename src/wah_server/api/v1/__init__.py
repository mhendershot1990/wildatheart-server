"""All /api/v1 routes."""

from fastapi import APIRouter

from wah_server.api.v1 import admin, audit, auth, system

router = APIRouter(prefix="/api/v1")
for module in (system, auth, admin, audit):
    router.include_router(module.router)
