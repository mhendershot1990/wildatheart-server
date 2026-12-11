"""Health and identity endpoints."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text

from wah_server import API_VERSION, __version__
from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.backup.state import read_state
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.db.migrate import current_revision
from wah_server.models.enums import Role

log = logging.getLogger(__name__)
router = APIRouter(tags=["system"])


class Health(BaseModel):
    status: str
    version: str
    schema_revision: str | None
    db_ok: bool
    last_backup_at: str | None
    last_backup_ok: bool | None
    min_client_version: str
    api_version: str


class Me(BaseModel):
    actor: str
    user_uuid: str | None
    role: Role | None
    scopes: list[str]
    must_change_password: bool


def _db_status() -> tuple[bool, str | None]:
    try:
        with transaction(write=False) as db:
            db.execute(text("SELECT 1"))
        return True, current_revision()
    except Exception:
        log.exception("Health check: database unavailable")
        return False, None


@router.get("/health", response_model=Health)
def health() -> Health:
    """Public; contains no data. Used by the menu bar app, deploys and monitoring."""
    settings = get_settings()
    db_ok, revision = _db_status()
    backup = read_state(settings.backup_state_path)
    return Health(
        status="ok" if db_ok else "error",
        version=__version__,
        schema_revision=revision,
        db_ok=db_ok,
        last_backup_at=backup.last_success_at,
        last_backup_ok=backup.last_ok,
        min_client_version=settings.min_client_version,
        api_version=API_VERSION,
    )


@router.get("/me", response_model=Me)
def me(principal: Annotated[Principal, Depends(require("me"))]) -> Me:
    return Me(
        actor=principal.actor.label,
        user_uuid=principal.user_uuid,
        role=principal.role,
        scopes=sorted(principal.scopes),
        must_change_password=principal.must_change_password,
    )
