"""All /api/v2 routes: the generic asset system (dev-docs/17)."""

from fastapi import APIRouter

from wah_server.api.v2 import assets

router = APIRouter(prefix="/api/v2")
router.include_router(assets.router)
