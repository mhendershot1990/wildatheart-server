"""Counts and status for GET /admin/summary (the menu bar app)."""

from datetime import datetime

from sqlalchemy import ColumnExpressionArgument, func, or_, select
from sqlalchemy.orm import Session

from wah_server import __version__
from wah_server.backup.state import read_state
from wah_server.config import Settings
from wah_server.db.migrate import current_revision
from wah_server.db.types import utcnow
from wah_server.models import AccessToken, TokenKind, User, Workstation
from wah_server.schemas.system import AdminSummary

STARTED_AT = utcnow()  # when this server process imported its services: "up since"


def _count(db: Session, model: type, *conditions: ColumnExpressionArgument[bool]) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


def _active_api_keys(db: Session) -> int:
    not_expired = or_(AccessToken.expires_at.is_(None), AccessToken.expires_at > utcnow())
    return _count(
        db,
        AccessToken,
        AccessToken.kind != TokenKind.SESSION,
        AccessToken.revoked_at.is_(None),
        not_expired,
    )


def _parse(timestamp: str | None) -> datetime | None:
    return datetime.fromisoformat(timestamp) if timestamp else None


def admin_summary(db: Session, settings: Settings) -> AdminSummary:
    """Server version, schema, last backup and identity counts."""
    backup = read_state(settings.backup_state_path)
    return AdminSummary(
        version=__version__,
        started_at=STARTED_AT,
        db_ok=True,  # the counts below ran; a broken DB fails the request (and /health) instead
        schema_revision=current_revision(),
        last_backup_at=_parse(backup.last_success_at),
        last_backup_ok=backup.last_ok,
        last_backup_error=backup.last_error,
        active_users=_count(db, User, User.is_active),
        active_api_keys=_active_api_keys(db),
        workstations=_count(db, Workstation),
    )
