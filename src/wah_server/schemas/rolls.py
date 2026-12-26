"""Request/response models for rolls (camera cards)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.enums import CardFormat, CardStatus
from wah_server.schemas.users import Strict

ROLL_NAME = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"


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
    status: CardStatus = Field(validation_alias="card_status")
    secured_at: datetime | None
    created_at: datetime
    version: int
