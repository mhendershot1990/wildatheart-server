"""The editable file-type lists clip grouping uses (dev-docs/02 file_type_lists)."""

from typing import Any

from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin


class FileTypeList(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    """One list, e.g. `video` → mov, mp4 …; kinds are fixed in code (FileTypes)."""

    __tablename__ = "file_type_lists"

    kind: Mapped[str] = mapped_column(String(32), unique=True)
    entries: Mapped[list[Any]] = mapped_column(JSON, default=list)  # lowercase, sorted
