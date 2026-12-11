"""Admin system endpoints: summary and backups (dev-docs/04 Administration)."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query

from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.schemas.system import AdminSummary, BackupOut
from wah_server.services import backups, summary

router = APIRouter(prefix="/admin", tags=["admin"])
Reader = Annotated[Principal, Depends(require("admin.read"))]
BackupRunner = Annotated[Principal, Depends(require("admin.backup"))]


@router.get("/summary", response_model=AdminSummary)
def admin_summary(_: Reader) -> AdminSummary:
    with transaction(write=False) as db:
        return summary.admin_summary(db, get_settings())


@router.get("/backups", response_model=list[BackupOut])
def list_backups(_: Reader, limit: Annotated[int, Query(ge=1, le=200)] = 20) -> list[BackupOut]:
    records = backups.recent_backups(get_settings(), limit)
    return [BackupOut.model_validate(r) for r in records]


@router.post("/backups", status_code=202)
def start_backup(principal: BackupRunner, tasks: BackgroundTasks) -> dict[str, str]:
    """Back up now. Runs after the response; the result shows in /health and the audit log."""
    with transaction(write=True) as db:
        backups.request_backup(db, principal.actor)
    tasks.add_task(backups.run_requested_backup, get_settings(), principal.actor)
    return {"status": "started"}
