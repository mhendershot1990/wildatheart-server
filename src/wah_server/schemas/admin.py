"""Request/response models for API keys, workstations and the audit log."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.enums import ApiKeyKind, WorkstationOS
from wah_server.schemas.storage import MountOut
from wah_server.schemas.users import Strict


class ApiKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    name: str
    kind: ApiKeyKind
    key_prefix: str
    scopes: list[str]
    workstation_uuid: str | None = None
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class ApiKeyCreate(Strict):
    name: str = Field(min_length=1, max_length=100)
    kind: ApiKeyKind
    scopes: list[str] = Field(min_length=1)
    workstation_uuid: str | None = None
    expires_at: datetime | None = None


class ApiKeyCreated(BaseModel):
    api_key: ApiKeyOut
    key: str = Field(description="The full key. Shown once; it cannot be retrieved again.")


class WorkstationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    hostname: str
    display_name: str
    os: WorkstationOS
    nas_mount_path: str = Field(description="Deprecated: the `primary` mount.")
    mounts: list[MountOut]
    is_render_node: bool
    last_seen_at: datetime | None
    version: int


class WorkstationCreate(Strict):
    hostname: str = Field(min_length=1, max_length=255)
    display_name: str = Field(min_length=1, max_length=100)
    os: WorkstationOS
    nas_mount_path: str = Field(min_length=1, max_length=500)
    is_render_node: bool = False


class WorkstationUpdate(Strict):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    nas_mount_path: str | None = Field(default=None, min_length=1, max_length=500)
    is_render_node: bool | None = None


class AuditEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    occurred_at: datetime
    actor_label: str
    action: str
    entity_type: str
    entity_uuid: str | None
    before_json: dict[str, Any] | None
    after_json: dict[str, Any] | None
    request_id: str | None
    ip: str | None
