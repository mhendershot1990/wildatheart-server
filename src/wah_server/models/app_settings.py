"""Studio-wide settings that are setup data, not code (dev-docs/02 app_settings)."""

from typing import Any

from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin


class AppSetting(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    """One setting, e.g. `project_code_template`; the keys are fixed in code (app_settings)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), unique=True)
    value: Mapped[Any] = mapped_column(JSON, nullable=True)  # null: not set
