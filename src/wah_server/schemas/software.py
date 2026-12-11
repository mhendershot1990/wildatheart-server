"""Published software builds (dev-docs/04 Software)."""

import datetime as dt

from pydantic import BaseModel

from wah_server.models.enums import SoftwarePackage, SoftwareStatus


class SoftwareOut(BaseModel):
    uuid: str
    package: SoftwarePackage
    version: str
    artifact_name: str
    nas_relative_path: str  # relative to the NAS share: join with the workstation's mount
    sha256: str
    size_bytes: int
    min_server_api: str
    status: SoftwareStatus
    promoted_at: dt.datetime | None
    synced_at: dt.datetime


class SyncStarted(BaseModel):
    status: str = "started"
