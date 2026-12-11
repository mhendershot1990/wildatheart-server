"""Users, login sessions, API keys and workstations (dev-docs/02 Identity and access)."""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import ApiKeyKind, Role, WorkstationOS

if TYPE_CHECKING:
    from wah_server.models.storage import WorkstationMount


class Workstation(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "workstations"

    hostname: Mapped[str] = mapped_column(String(255), unique=True)
    display_name: Mapped[str] = mapped_column(String(100))
    os: Mapped[WorkstationOS] = mapped_column(str_enum(WorkstationOS))
    # Deprecated: mirrors the workstation's `primary` mount (workstation_mounts).
    nas_mount_path: Mapped[str] = mapped_column(String(500))
    # Runs a headless Resolve worker: may claim jobs targeted at it or at any render node.
    is_render_node: Mapped[bool] = mapped_column(default=False)
    last_seen_at: Mapped[datetime | None]

    mounts: Mapped[list[WorkstationMount]] = relationship(
        back_populates="workstation", lazy="selectin", cascade="all, delete-orphan"
    )


class User(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(32), unique=True)
    display_name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str | None] = mapped_column(String(254))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(str_enum(Role))
    is_active: Mapped[bool] = mapped_column(default=True)
    must_change_password: Mapped[bool] = mapped_column(default=False)
    failed_logins: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[datetime | None]
    last_login_at: Mapped[datetime | None]


class AuthSession(IdMixin, TimestampMixin, Base):
    """A login session. Only the sha256 of the token is stored."""

    __tablename__ = "sessions"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    workstation_id: Mapped[int | None] = mapped_column(ForeignKey("workstations.id"))
    ip: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]


class ApiKey(IdMixin, PublicIdMixin, TimestampMixin, Base):
    """A tool credential `wah_<prefix>_<secret>`. Only the sha256 of the full key is stored."""

    __tablename__ = "api_keys"

    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[ApiKeyKind] = mapped_column(str_enum(ApiKeyKind))
    key_prefix: Mapped[str] = mapped_column(String(8), unique=True)
    key_hash: Mapped[str] = mapped_column(String(64))
    scopes: Mapped[list[str]] = mapped_column(JSON)
    workstation_id: Mapped[int | None] = mapped_column(ForeignKey("workstations.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    last_used_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]

    workstation: Mapped[Workstation | None] = relationship(lazy="joined")

    @property
    def workstation_uuid(self) -> str | None:
        return self.workstation.uuid if self.workstation else None
