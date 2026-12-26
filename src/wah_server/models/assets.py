"""Asset types (dev-docs/02 Asset types)."""

from datetime import datetime

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin

# Code relies on these keys, so they can't be renamed or archived.
OCF = "ocf"
SYSTEM_ASSET_TYPES = (OCF, "proxy")
# Files that belong to a camera clip but aren't its picture or sound.
OCF_SIDECAR = "ocf_sidecar"
# The type of the asset holding a card's index files.
CARD_EXTRAS = "card_extras"


class AssetType(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "asset_types"

    key: Mapped[str] = mapped_column(String(32), unique=True)
    label: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(1000))
    is_system: Mapped[bool] = mapped_column(default=False)
    archived_at: Mapped[datetime | None]
