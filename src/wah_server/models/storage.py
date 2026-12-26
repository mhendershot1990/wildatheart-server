"""Storage roots (dev-docs/02 Storage roots)."""

from datetime import datetime

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin

# Code relies on this root: new path templates and projects default to it.
PRIMARY_ROOT = "primary"


class StorageRoot(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    """A share files are written to (production NAS, a cloud filesystem, an archive)."""

    __tablename__ = "storage_roots"

    key: Mapped[str] = mapped_column(String(32), unique=True)
    label: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(1000))
    archived_at: Mapped[datetime | None]
