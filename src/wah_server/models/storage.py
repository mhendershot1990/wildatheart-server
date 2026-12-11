"""Storage roots and where each workstation mounts them (dev-docs/02 Storage roots)."""

from datetime import datetime

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.models.identity import Workstation

# Code relies on this root: new profiles and projects default to it, and a workstation's
# deprecated nas_mount_path is its mount.
PRIMARY_ROOT = "primary"


class StorageRoot(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    """A share files are written to (production NAS, a cloud filesystem, an archive)."""

    __tablename__ = "storage_roots"

    key: Mapped[str] = mapped_column(String(32), unique=True)
    label: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(1000))
    archived_at: Mapped[datetime | None]


class WorkstationMount(IdMixin, TimestampMixin, Base):
    """Where one workstation sees one storage root, e.g. `/Volumes/WAH-MEDIA` or `Z:\\`."""

    __tablename__ = "workstation_mounts"
    __table_args__ = (
        UniqueConstraint(
            "workstation_id", "storage_root_id", name="uq_workstation_mounts_station_root"
        ),
    )

    workstation_id: Mapped[int] = mapped_column(
        ForeignKey("workstations.id", ondelete="CASCADE"), index=True
    )
    storage_root_id: Mapped[int] = mapped_column(
        ForeignKey("storage_roots.id", ondelete="RESTRICT")
    )
    mount_path: Mapped[str] = mapped_column(String(500))

    workstation: Mapped[Workstation] = relationship(back_populates="mounts")
    storage_root: Mapped[StorageRoot] = relationship(lazy="joined")

    @property
    def storage_root_key(self) -> str:
        return self.storage_root.key
