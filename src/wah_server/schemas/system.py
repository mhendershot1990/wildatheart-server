"""Response models for the admin system endpoints (summary, backups)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from wah_server.backup.manifest import Kind


class AdminSummary(BaseModel):
    """What the menu bar app shows. Offloads, issues and proxy jobs are added with those phases."""

    version: str
    started_at: datetime
    db_ok: bool
    schema_revision: str | None
    last_backup_at: datetime | None
    last_backup_ok: bool | None
    last_backup_error: str | None
    active_users: int
    active_api_keys: int
    workstations: int


class BackupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    file: str
    sha256: str
    bytes: int
    schema_rev: str | None
    server_version: str
    created_at: datetime
    kind: Kind
