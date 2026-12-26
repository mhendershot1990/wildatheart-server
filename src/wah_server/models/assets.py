"""Asset types (dev-docs/02 Asset types)."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin

if TYPE_CHECKING:
    pass

# Code relies on these keys, so they can't be renamed or archived.
SYSTEM_ASSET_TYPES = ("ocf", "proxy")
# The type of the asset holding a card's files that belong to no clip.
CARD_EXTRAS = "card_extras"
# The reserved global profile whose folder template names a new project's folder.
PROJECT_ROOT = "project_root"


class AssetType(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "asset_types"

    key: Mapped[str] = mapped_column(String(32), unique=True)
    label: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(1000))
    is_system: Mapped[bool] = mapped_column(default=False)
    archived_at: Mapped[datetime | None]
