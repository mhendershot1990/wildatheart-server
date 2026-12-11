"""Launcher and Resolve-plugin builds published to the NAS (dev-docs/02 software_releases)."""

from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import SoftwarePackage, SoftwareStatus


class SoftwareRelease(IdMixin, PublicIdMixin, TimestampMixin, Base):
    __tablename__ = "software_releases"
    __table_args__ = (
        UniqueConstraint("package", "version", name="uq_software_releases_package_version"),
        # At most one promoted build per package.
        Index(
            "uq_software_releases_promoted",
            "package",
            unique=True,
            sqlite_where=text("status = 'promoted'"),
        ),
    )

    package: Mapped[SoftwarePackage] = mapped_column(str_enum(SoftwarePackage))
    version: Mapped[str] = mapped_column(String(64))
    artifact_name: Mapped[str] = mapped_column(String(255))
    nas_relative_path: Mapped[str] = mapped_column(String(500))  # under the software folder
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int]
    min_server_api: Mapped[str] = mapped_column(String(16))
    status: Mapped[SoftwareStatus] = mapped_column(
        str_enum(SoftwareStatus), default=SoftwareStatus.AVAILABLE
    )
    promoted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    promoted_at: Mapped[datetime | None]
    synced_at: Mapped[datetime]
