"""Resolve project references: where a project's Resolve work happens (dev-docs/10)."""

import datetime as dt
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from wah_server.models.resolve import DEFAULT_RESOLVE_PROJECT_NAME
from wah_server.models.resolve_enums import CloudSyncMode, ResolveDbType, ResolveProjectKind
from wah_server.schemas.assets import PROFILE_KEY
from wah_server.schemas.common import NotNull
from wah_server.schemas.resolve_config import KEY, Label, Template
from wah_server.schemas.users import Strict

LOCAL_ONLY = ("db_type", "db_name", "db_ip", "folder_path")


class ResolveProjectFields(Strict):
    """Everything but the key; checked as a whole on create and after every update."""

    label: Label
    kind: ResolveProjectKind
    is_main: bool = False
    project_name: Template = Field(
        default=DEFAULT_RESOLVE_PROJECT_NAME,
        description="Resolve project name: a template over the project's variables.",
    )
    create_if_missing: bool = True
    db_type: ResolveDbType | None = Field(default=None, description="Local only.")
    db_name: str | None = Field(default=None, min_length=1, max_length=100)
    db_ip: str | None = Field(default=None, min_length=1, max_length=100)
    folder_path: str | None = Field(
        default=None, min_length=1, max_length=500, description="Project manager folder."
    )
    cloud_media_profile: str | None = Field(
        default=None,
        pattern=PROFILE_KEY,
        description="Cloud only: profile whose folder is the media path on each worker.",
    )
    cloud_sync_mode: CloudSyncMode = CloudSyncMode.NONE
    cloud_is_collab: bool = False

    @model_validator(mode="after")
    def _kind_fields(self) -> ResolveProjectFields:
        if self.kind is ResolveProjectKind.LOCAL:
            _check_local(self)
        else:
            _check_cloud(self)
        return self


def _check_local(fields: ResolveProjectFields) -> None:
    if fields.db_type is None or fields.db_name is None:
        raise ValueError("a local Resolve project needs db_type and db_name")
    if fields.db_type is ResolveDbType.POSTGRESQL and fields.db_ip is None:
        raise ValueError("a PostgreSQL project library needs db_ip")
    if fields.cloud_media_profile is not None:
        raise ValueError("cloud_media_profile is for cloud projects only")


def _check_cloud(fields: ResolveProjectFields) -> None:
    if fields.cloud_media_profile is None:
        raise ValueError("a cloud Resolve project needs cloud_media_profile")
    local = [name for name in LOCAL_ONLY if getattr(fields, name) is not None]
    if local:
        raise ValueError(f"{', '.join(local)}: local projects only")


class ResolveProjectCreate(ResolveProjectFields):
    key: str = Field(pattern=KEY, description="e.g. `edit`, `dailies`; unique per project.")


class ResolveProjectUpdate(Strict):
    label: Annotated[Label | None, NotNull] = None
    is_main: Annotated[bool | None, NotNull] = None
    project_name: Annotated[Template | None, NotNull] = None
    create_if_missing: Annotated[bool | None, NotNull] = None
    db_type: ResolveDbType | None = None
    db_name: str | None = Field(default=None, min_length=1, max_length=100)
    db_ip: str | None = Field(default=None, min_length=1, max_length=100)
    folder_path: str | None = Field(default=None, min_length=1, max_length=500)
    cloud_media_profile: str | None = Field(default=None, pattern=PROFILE_KEY)
    cloud_sync_mode: Annotated[CloudSyncMode | None, NotNull] = None
    cloud_is_collab: Annotated[bool | None, NotNull] = None


class ResolveProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str
    key: str
    label: str
    kind: ResolveProjectKind
    is_main: bool
    project_name: str
    create_if_missing: bool
    db_type: ResolveDbType | None
    db_name: str | None
    db_ip: str | None
    folder_path: str | None
    cloud_media_profile: str | None
    cloud_sync_mode: CloudSyncMode
    cloud_is_collab: bool
    archived_at: dt.datetime | None
    version: int
