"""Request/response models for storage roots and workstation mounts."""

import datetime as dt
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from wah_server.schemas.common import NotNull
from wah_server.schemas.users import Strict

ROOT_KEY = r"^[a-z0-9_]{2,32}$"
MountPath = Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00]+$")]


class StorageRootCreate(Strict):
    key: str = Field(pattern=ROOT_KEY, description="Permanent slug, e.g. `lucid`.")
    label: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)


class StorageRootUpdate(Strict):
    label: Annotated[str | None, NotNull] = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)


class StorageRootOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    key: str
    label: str
    description: str | None
    archived_at: dt.datetime | None
    version: int


class MountSet(Strict):
    mount_path: MountPath = Field(description="Where this workstation sees the root.")


class MountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    storage_root_key: str
    mount_path: str
