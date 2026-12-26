"""Resolve project references: where a project's Resolve work happens (dev-docs/10)."""

import datetime as dt
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.config_bodies import ResolveProjectBody
from wah_server.models.config_bodies.base import KEY, PATH_TEMPLATE_KEY, Label
from wah_server.models.config_bodies.resolve import Template
from wah_server.models.resolve_enums import CloudSyncMode, ResolveDbType, ResolveProjectKind
from wah_server.schemas.common import NotNull
from wah_server.schemas.users import Strict


class ResolveProjectCreate(ResolveProjectBody):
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
    cloud_media_template: str | None = Field(default=None, pattern=PATH_TEMPLATE_KEY)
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
    cloud_media_template: str | None
    cloud_sync_mode: CloudSyncMode
    cloud_is_collab: bool
    archived_at: dt.datetime | None
    version: int
