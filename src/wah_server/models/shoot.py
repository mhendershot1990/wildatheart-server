"""Shoot details: the camera and project day of a card and its clips (dev-docs/02).

The facts are plain columns on offloads and assets. A project also keeps two pick-lists in
JSON columns, so a day or camera can be chosen before anything was shot with it.
"""

import datetime as dt
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from wah_server.db.base import new_uuid
from wah_server.db.types import utcnow

if TYPE_CHECKING:
    from wah_server.models.projects import Project

DEFAULT_UNIT = "Main"


class PickListEntry(BaseModel):
    uuid: str = Field(default_factory=new_uuid)
    version: int = 1
    created_at: dt.datetime = Field(default_factory=utcnow)
    updated_at: dt.datetime = Field(default_factory=utcnow)


class ProjectDay(PickListEntry):
    """One entry of projects.project_days; (day_number, unit) is unique in the project."""

    day_number: int
    date: dt.date | None = None
    unit: str = DEFAULT_UNIT
    # Optional name for the day/session in paths ({session}), e.g. `S01` or `Interview-Ana`.
    label: str | None = None
    notes: str | None = None

    @property
    def session(self) -> str:
        """{session} in paths: the label, else the day number."""
        return self.label or f"{self.day_number:02}"


class Camera(PickListEntry):
    """One entry of projects.cameras; its label is unique in the project."""

    label: str
    make: str | None = None
    model: str | None = None
    serial: str | None = None


class ShootMixin:
    """The camera and day something was shot with, on offloads (the card) and assets."""

    if TYPE_CHECKING:
        project: Mapped[Project]

    camera_label: Mapped[str | None] = mapped_column(String(20))
    camera_make: Mapped[str | None] = mapped_column(String(100))
    camera_model: Mapped[str | None] = mapped_column(String(100))
    camera_serial: Mapped[str | None] = mapped_column(String(100))
    project_day: Mapped[int | None]
    project_date: Mapped[dt.date | None]
    unit: Mapped[str | None] = mapped_column(String(50))
    session: Mapped[str | None] = mapped_column(String(64))

    @property
    def camera(self) -> Camera | None:
        """The project's pick-list entry for this camera."""
        return self.project.find_camera(self.camera_label)

    @property
    def day(self) -> ProjectDay | None:
        """The project's pick-list entry for this day."""
        return self.project.find_day(self.project_day, self.unit)

    @property
    def camera_uuid(self) -> str | None:
        return self.camera.uuid if self.camera else None

    @property
    def shoot_day_uuid(self) -> str | None:
        return self.day.uuid if self.day else None
