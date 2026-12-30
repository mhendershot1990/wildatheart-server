"""Request/response models for API keys, workstations and the audit log."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from wah_server.models.enums import TokenKind, WorkstationOS
from wah_server.schemas.storage import MountOut, MountPath
from wah_server.schemas.users import Strict

# Every token kind but `session`: a login can't be created or listed as a key.
ApiKeyKind = Literal[
    TokenKind.COPY_AGENT, TokenKind.RESOLVE_WORKER, TokenKind.MENUBAR, TokenKind.SCRIPT
]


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
    mounts: list[MountOut]
    is_render_node: bool
    uses_launcher: bool
    last_seen_at: datetime | None
    version: int

    @field_validator("mounts", mode="before")
    @classmethod
    def _list_mounts(cls, stored: dict[str, str]) -> list[dict[str, str]]:
        return [{"storage_root_key": k, "mount_path": v} for k, v in sorted(stored.items())]


class WorkstationCreate(Strict):
    hostname: str = Field(min_length=1, max_length=255)
    display_name: str = Field(min_length=1, max_length=100)
    os: WorkstationOS
    mounts: dict[str, MountPath] = Field(
        default_factory=dict, description="Storage root key → where this machine sees it."
    )
    is_render_node: bool = False


class WorkstationRegister(Strict):
    """What a launcher tells the server about the machine it runs on."""

    hostname: str = Field(min_length=1, max_length=255)
    display_name: str = Field(min_length=1, max_length=100)
    os: WorkstationOS


class WorkstationUpdate(Strict):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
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
