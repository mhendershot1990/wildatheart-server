"""The generic asset system (dev-docs/17): assets, what they were made from, and their files."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import AssetStatus, FileStatus, LinkKind


class SchemaCopy(IdMixin, TimestampMixin, Base):
    """An accepted copy of schema.yml. The newest row is the one in use."""

    __tablename__ = "schemas"

    body: Mapped[dict[str, Any]] = mapped_column(JSON)


class AssetLink(Base):
    """`asset` was made from `other`, or is used in it."""

    __tablename__ = "asset_links"

    asset_id: Mapped[int] = mapped_column(
        ForeignKey("assets.id", ondelete="RESTRICT"), primary_key=True
    )
    kind: Mapped[LinkKind] = mapped_column(str_enum(LinkKind), primary_key=True)
    other_id: Mapped[int] = mapped_column(
        ForeignKey("assets.id", ondelete="RESTRICT"), primary_key=True, index=True
    )

    other: Mapped[Asset] = relationship(foreign_keys=other_id)


class Asset(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    """One thing of a type from schema.yml: a program, a project, a clip."""

    __tablename__ = "assets"
    __table_args__ = (
        UniqueConstraint("type", "unique_key"),
        UniqueConstraint("count_key", "number"),
        Index("ix_assets_home_id_type", "home_id", "type"),
    )

    type: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    status: Mapped[AssetStatus] = mapped_column(str_enum(AssetStatus), default=AssetStatus.ACTIVE)
    home_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id", ondelete="RESTRICT"))
    # The schema whose paths it uses: a project keeps the layout it started with.
    schema_id: Mapped[int] = mapped_column(ForeignKey("schemas.id", ondelete="RESTRICT"))
    # Worked out once, so a later rename or schema change never moves files.
    location: Mapped[str | None] = mapped_column(String(32))
    folder: Mapped[str | None] = mapped_column(String(1024))
    # What the type's `unique` says can't repeat, joined and lowercased.
    unique_key: Mapped[str | None] = mapped_column(String(1024))
    # Its number from a counter, e.g. its version, and what that was counted within.
    count_key: Mapped[str | None] = mapped_column(String(1024))
    number: Mapped[int | None]
    # The path people made that it uses; blank for the schema's own.
    path_name: Mapped[str | None] = mapped_column(String(64))
    # Always replaced, never changed in place (SQLAlchemy wouldn't notice).
    fields: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    details: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)

    home: Mapped[Asset | None] = relationship(remote_side="Asset.id", lazy="joined")
    links: Mapped[list[AssetLink]] = relationship(
        foreign_keys=AssetLink.asset_id, cascade="all, delete-orphan"
    )
    files: Mapped[list[AssetFile]] = relationship(
        lazy="selectin", order_by="AssetFile.id", back_populates="asset"
    )

    def linked(self, kind: LinkKind) -> list[Asset]:
        return [link.other for link in self.links if link.kind is kind]


class AssetFile(IdMixin, TimestampMixin, Base):
    """Where one of an asset's files is."""

    __tablename__ = "asset_files"
    __table_args__ = (
        # One asset per path; a second claim is kept as `disputed`.
        Index(
            "uq_asset_files_live_path",
            "location",
            "path_key",
            unique=True,
            sqlite_where=text("status IN ('present', 'reserved')"),
        ),
    )

    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id", ondelete="RESTRICT"), index=True)
    location: Mapped[str] = mapped_column(String(32))
    path: Mapped[str] = mapped_column(String(1024))
    path_key: Mapped[str] = mapped_column(String(1024))  # how the drives compare paths
    # An image sequence is one file: # in the path for each digit, and its frames here.
    frames: Mapped[str | None] = mapped_column(Text)
    size: Mapped[int | None] = mapped_column(BigInteger)  # None until it is written
    checksum: Mapped[str | None] = mapped_column(String(128))
    verified_at: Mapped[datetime | None]
    status: Mapped[FileStatus] = mapped_column(str_enum(FileStatus))
    outside_layout: Mapped[bool] = mapped_column(default=False)

    asset: Mapped[Asset] = relationship(back_populates="files")
