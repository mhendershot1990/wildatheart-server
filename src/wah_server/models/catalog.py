"""The generic asset system (dev-docs/17): assets, what they were made from, and their files.

Built beside today's `assets` until the switch-over (dev-docs/18), hence the `catalog_` names.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import CatalogFileStatus


class CatalogSchema(IdMixin, TimestampMixin, Base):
    """An accepted copy of schema.yml. The newest row is the one in use."""

    __tablename__ = "catalog_schemas"

    body: Mapped[dict[str, Any]] = mapped_column(JSON)


class CatalogLink(Base):
    """`asset` was made from `source`."""

    __tablename__ = "catalog_links"

    asset_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_assets.id", ondelete="RESTRICT"), primary_key=True
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_assets.id", ondelete="RESTRICT"), primary_key=True, index=True
    )


class CatalogAsset(IdMixin, PublicIdMixin, TimestampMixin, Base):
    """One thing of a type from schema.yml: a program, a project, a clip."""

    __tablename__ = "catalog_assets"
    __table_args__ = (
        UniqueConstraint("type", "unique_key"),
        Index("ix_catalog_assets_home_id_type", "home_id", "type"),
    )

    type: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    home_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_assets.id", ondelete="RESTRICT")
    )
    # Worked out once, so a later rename or schema change never moves files.
    location: Mapped[str | None] = mapped_column(String(32))
    folder: Mapped[str | None] = mapped_column(String(1024))
    # What the type's `unique` says can't repeat, joined and lowercased.
    unique_key: Mapped[str | None] = mapped_column(String(1024))
    # Always replaced, never changed in place (SQLAlchemy wouldn't notice).
    fields: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    details: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)

    home: Mapped[CatalogAsset | None] = relationship(remote_side="CatalogAsset.id", lazy="joined")
    sources: Mapped[list[CatalogAsset]] = relationship(
        secondary="catalog_links",
        primaryjoin="CatalogAsset.id == CatalogLink.asset_id",
        secondaryjoin="CatalogAsset.id == CatalogLink.source_id",
        lazy="selectin",
        join_depth=1,
    )
    files: Mapped[list[CatalogFile]] = relationship(lazy="selectin", order_by="CatalogFile.id")


class CatalogFile(IdMixin, TimestampMixin, Base):
    """Where one of an asset's files is."""

    __tablename__ = "catalog_files"
    __table_args__ = (
        # One asset per path; a second claim is kept as `disputed`.
        Index(
            "uq_catalog_files_present_path",
            "location",
            "path_key",
            unique=True,
            sqlite_where=text("status = 'present'"),
        ),
    )

    asset_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_assets.id", ondelete="RESTRICT"), index=True
    )
    location: Mapped[str] = mapped_column(String(32))
    path: Mapped[str] = mapped_column(String(1024))
    path_key: Mapped[str] = mapped_column(String(1024))  # how the drives compare paths
    size: Mapped[int] = mapped_column(BigInteger)
    checksum: Mapped[str | None] = mapped_column(String(128))
    verified_at: Mapped[datetime | None]
    status: Mapped[CatalogFileStatus] = mapped_column(str_enum(CatalogFileStatus))
    outside_layout: Mapped[bool] = mapped_column(default=False)
