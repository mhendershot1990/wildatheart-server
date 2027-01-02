"""Which audited changes become live events (dev-docs/04 Live events)."""

from sqlalchemy.orm import Session

from wah_server.models import SoftwareRelease
from wah_server.services import events

BACKUP_STATUS = {"backup.completed": "ok", "backup.failed": "failed"}


def from_audit(db: Session, action: str, entity: object) -> None:
    """Stage the live event an audited change implies, if any."""
    if isinstance(entity, SoftwareRelease) and action == "software.promoted":
        data = {"uuid": entity.uuid, "package": entity.package.value, "version": entity.version}
        events.stage(db, "software.promoted", data)
    elif action in BACKUP_STATUS:
        events.stage(db, "system.backup", {"status": BACKUP_STATUS[action]})
