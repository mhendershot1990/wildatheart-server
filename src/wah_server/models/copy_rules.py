"""Copy rules: what happens to each clip of a registered card (dev-docs/02 copy_rules)."""

from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.assets import AssetType, PathProfile
from wah_server.models.enums import CardFormat, FileRole, PlanAction
from wah_server.models.projects import Project


class CopyRule(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "copy_rules"
    __table_args__ = (
        UniqueConstraint("project_id", "position", name="uq_copy_rules_project_position"),
        Index(
            "uq_copy_rules_global_position",
            "position",
            unique=True,
            sqlite_where=text("project_id IS NULL"),
        ),
    )

    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), index=True
    )
    position: Mapped[int]
    name: Mapped[str] = mapped_column(String(100))
    match_card_format: Mapped[CardFormat | None] = mapped_column(str_enum(CardFormat))
    match_glob: Mapped[str | None] = mapped_column(String(300))
    match_role: Mapped[FileRole | None] = mapped_column(str_enum(FileRole))
    action: Mapped[PlanAction] = mapped_column(str_enum(PlanAction))
    asset_type_id: Mapped[int] = mapped_column(ForeignKey("asset_types.id", ondelete="RESTRICT"))
    path_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("path_profiles.id", ondelete="RESTRICT")
    )
    archived_at: Mapped[datetime | None]

    project: Mapped[Project | None] = relationship(lazy="joined")
    asset_type: Mapped[AssetType] = relationship(lazy="joined")
    path_profile: Mapped[PathProfile | None] = relationship(lazy="joined")

    @property
    def project_uuid(self) -> str | None:
        return self.project.uuid if self.project else None

    @property
    def asset_type_key(self) -> str:
        return self.asset_type.key

    @property
    def path_profile_key(self) -> str | None:
        return self.path_profile.key if self.path_profile else None
