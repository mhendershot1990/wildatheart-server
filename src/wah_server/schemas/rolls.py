"""Request/response models for rolls (camera cards)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.enums import CardFormat, RollStatus
from wah_server.schemas.users import Strict

ROLL_NAME = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"


class RollCreate(Strict):
    """Used by the offload registration flow (phase 3); there is no public POST /rolls."""

    name: str = Field(pattern=ROLL_NAME)
    card_format: CardFormat
    camera_uuid: str | None = None
    shoot_day_uuid: str | None = None
    volume_name: str | None = Field(default=None, max_length=255)
    volume_uuid: str | None = Field(default=None, max_length=64)
    media_serial: str | None = Field(default=None, max_length=100)
    capacity_bytes: int | None = Field(default=None, ge=0)


class RollUpdate(Strict):
    """Camera / shoot-day assignment. null unassigns."""

    camera_uuid: str | None = None
    shoot_day_uuid: str | None = None


class RollOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str
    camera_uuid: str | None
    shoot_day_uuid: str | None
    name: str
    volume_name: str | None
    volume_uuid: str | None
    media_serial: str | None
    capacity_bytes: int | None
    card_format: CardFormat
    status: RollStatus
    secured_at: datetime | None
    created_at: datetime
    version: int
