"""All /api/v2 routes: the generic asset system (dev-docs/17)."""

from fastapi import APIRouter

from wah_server.api.v2 import assets, schema

router = APIRouter(prefix="/api/v2")
router.include_router(assets.router)
router.include_router(schema.router)
