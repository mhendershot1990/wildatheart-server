"""Users, access tokens and workstations (dev-docs/02 Identity and access)."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import TokenKind, WorkstationOS


class Workstation(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "workstations"

    hostname: Mapped[str] = mapped_column(String(255), unique=True)
    display_name: Mapped[str] = mapped_column(String(100))
    os: Mapped[WorkstationOS] = mapped_column(str_enum(WorkstationOS))
    # Storage root key → where this machine sees it, e.g. `/Volumes/WAH-MEDIA` or `Z:\\`.
    # Always replaced, never changed in place (SQLAlchemy wouldn't notice).
    mounts: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    # Resolve project uuid → {media_path, job}: its first load here (services/cloud_loads.py).
    cloud_loads: Mapped[dict[str, dict[str, Any]]] = mapped_column(JSON, default=dict)
    # Runs a headless Resolve worker: may claim jobs targeted at it or at any render node.
    is_render_node: Mapped[bool] = mapped_column(default=False)
    # Set up from its own launcher, so the admin pages only show its paths.
    uses_launcher: Mapped[bool] = mapped_column(default=False, server_default=false())
    last_seen_at: Mapped[datetime | None]


class User(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(32), unique=True)
    display_name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str | None] = mapped_column(String(254))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(64))  # `admin`, or a role from schema.yml
    is_active: Mapped[bool] = mapped_column(default=True)
    must_change_password: Mapped[bool] = mapped_column(default=False)
    failed_logins: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[datetime | None]
    last_login_at: Mapped[datetime | None]


class AccessToken(IdMixin, PublicIdMixin, TimestampMixin, Base):
    """A login session or a tool's API key `wah_<prefix>_<secret>`. Only the sha256 is stored.

    Every query must say which kind it wants: a session is never an API key, or the reverse.
    """

    __tablename__ = "access_tokens"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'session') = (key_prefix IS NULL) AND (kind = 'session') = (name IS NULL)",
            name="only_keys_are_named",
        ),
        CheckConstraint("kind != 'session' OR expires_at IS NOT NULL", name="sessions_expire"),
    )

    kind: Mapped[TokenKind] = mapped_column(str_enum(TokenKind))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(  # who is logged in, or who created the key
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    workstation_id: Mapped[int | None] = mapped_column(  # logged in from, or the key is bound to
        ForeignKey("workstations.id", ondelete="RESTRICT")
    )
    expires_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    # API keys only.
    name: Mapped[str | None] = mapped_column(String(100))
    key_prefix: Mapped[str | None] = mapped_column(String(8), unique=True)
    scopes: Mapped[list[str]] = mapped_column(JSON, default=list)
    last_used_at: Mapped[datetime | None]
    # Sessions only.
    ip: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(String(300))

    workstation: Mapped[Workstation | None] = relationship(lazy="joined")

    @property
    def workstation_uuid(self) -> str | None:
        return self.workstation.uuid if self.workstation else None
