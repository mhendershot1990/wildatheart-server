"""The generic asset system (dev-docs/17): assets, what they were made from, and their files.

Built beside today's `assets` until the switch-over (dev-docs/18), hence the `catalog_` names.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import CatalogAssetStatus, CatalogFileStatus, CatalogLinkKind


class CatalogSchema(IdMixin, TimestampMixin, Base):
    """An accepted copy of schema.yml. The newest row is the one in use."""

    __tablename__ = "catalog_schemas"

    body: Mapped[dict[str, Any]] = mapped_column(JSON)


class CatalogLink(Base):
    """`asset` was made from `other`, or is used in it."""

    __tablename__ = "catalog_links"

    asset_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_assets.id", ondelete="RESTRICT"), primary_key=True
    )
    kind: Mapped[CatalogLinkKind] = mapped_column(str_enum(CatalogLinkKind), primary_key=True)
    other_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_assets.id", ondelete="RESTRICT"), primary_key=True, index=True
    )

    other: Mapped[CatalogAsset] = relationship(foreign_keys=other_id)


class CatalogAsset(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    """One thing of a type from schema.yml: a program, a project, a clip."""

    __tablename__ = "catalog_assets"
    __table_args__ = (
        UniqueConstraint("type", "unique_key"),
        UniqueConstraint("count_key", "number"),
        Index("ix_catalog_assets_home_id_type", "home_id", "type"),
    )

    type: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    status: Mapped[CatalogAssetStatus] = mapped_column(
        str_enum(CatalogAssetStatus), default=CatalogAssetStatus.ACTIVE
    )
    home_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_assets.id", ondelete="RESTRICT")
    )
    # The schema whose paths it uses: a project keeps the layout it started with.
    schema_id: Mapped[int] = mapped_column(ForeignKey("catalog_schemas.id", ondelete="RESTRICT"))
    # Worked out once, so a later rename or schema change never moves files.
    location: Mapped[str | None] = mapped_column(String(32))
    folder: Mapped[str | None] = mapped_column(String(1024))
    # What the type's `unique` says can't repeat, joined and lowercased.
    unique_key: Mapped[str | None] = mapped_column(String(1024))
    # Its number from a counter, e.g. its version, and what that was counted within.
    count_key: Mapped[str | None] = mapped_column(String(1024))
    number: Mapped[int | None]
    # Paths people made for what is in it: {type: {name: {folder, file}}}.
    paths: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    path_name: Mapped[str | None] = mapped_column(String(64))  # the one it uses itself
    # Always replaced, never changed in place (SQLAlchemy wouldn't notice).
    fields: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    details: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)

    home: Mapped[CatalogAsset | None] = relationship(remote_side="CatalogAsset.id", lazy="joined")
    links: Mapped[list[CatalogLink]] = relationship(
        foreign_keys=CatalogLink.asset_id, cascade="all, delete-orphan"
    )
    files: Mapped[list[CatalogFile]] = relationship(
        lazy="selectin", order_by="CatalogFile.id", back_populates="asset"
    )

    def linked(self, kind: CatalogLinkKind) -> list[CatalogAsset]:
        return [link.other for link in self.links if link.kind is kind]


class CatalogFile(IdMixin, TimestampMixin, Base):
    """Where one of an asset's files is."""

    __tablename__ = "catalog_files"
    __table_args__ = (
        # One asset per path; a second claim is kept as `disputed`.
        Index(
            "uq_catalog_files_live_path",
            "location",
            "path_key",
            unique=True,
            sqlite_where=text("status IN ('present', 'reserved')"),
        ),
    )

    asset_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_assets.id", ondelete="RESTRICT"), index=True
    )
    location: Mapped[str] = mapped_column(String(32))
    path: Mapped[str] = mapped_column(String(1024))
    path_key: Mapped[str] = mapped_column(String(1024))  # how the drives compare paths
    # An image sequence is one file: # in the path for each digit, and its frames here.
    frames: Mapped[str | None] = mapped_column(Text)
    size: Mapped[int | None] = mapped_column(BigInteger)  # None until it is written
    checksum: Mapped[str | None] = mapped_column(String(128))
    verified_at: Mapped[datetime | None]
    status: Mapped[CatalogFileStatus] = mapped_column(str_enum(CatalogFileStatus))
    outside_layout: Mapped[bool] = mapped_column(default=False)

    asset: Mapped[CatalogAsset] = relationship(back_populates="files")
