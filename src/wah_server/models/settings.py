"""Studio-wide settings (dev-docs/02 settings)."""

from typing import Any

from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin


class Setting(IdMixin, PublicIdMixin, TimestampMixin, Base):
    """One setting; the keys are fixed in services/app_settings.py."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), unique=True)
    # Always replaced, never changed in place (SQLAlchemy wouldn't notice).
    value: Mapped[Any] = mapped_column(JSON)
