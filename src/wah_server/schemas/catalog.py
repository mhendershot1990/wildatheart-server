"""Messages of /api/v2, the generic asset system (dev-docs/17 "What a tool sends")."""

import datetime as dt
from typing import Annotated, Any
from uuid import UUID

from pydantic import AwareDatetime, Field, StringConstraints

from wah_server.models import CatalogFileStatus
from wah_server.schemas.users import Strict

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class AssetDraft(Strict):
    """What an asset is and where it belongs: enough to work out its folder."""

    type: str
    belongs_to: UUID | None = None
    name: Name | None = None
    made_from: list[UUID] = Field(default=[], max_length=1000)
    fields: dict[str, Any] = Field(default={})


class PlaceOut(Strict):
    location: str
    folder: str
    absolute_folder: str


class FileIn(Strict):
    location: str
    path: str = Field(min_length=1, max_length=1024)
    size: int = Field(ge=0)
    checksum: str | None = Field(default=None, max_length=128, description="e.g. `xxh64:9f…`")
    verified_at: AwareDatetime | None = None


class AssetIn(AssetDraft):
    id: UUID = Field(description="Made by the tool, so sending twice never makes two.")
    files: list[FileIn] = Field(default=[], max_length=1000)
    metadata: dict[str, Any] = Field(default={})


class FileOut(Strict):
    location: str
    path: str
    absolute_path: str | None  # None when the asking Mac doesn't have this location
    size: int
    checksum: str | None
    verified_at: dt.datetime | None
    status: CatalogFileStatus
    outside_layout: bool


class AssetOut(Strict):
    id: str
    type: str
    name: str
    belongs_to: str | None
    made_from: list[str]
    location: str | None
    folder: str | None
    fields: dict[str, Any]
    metadata: dict[str, Any]
    files: list[FileOut]
    created_at: dt.datetime
