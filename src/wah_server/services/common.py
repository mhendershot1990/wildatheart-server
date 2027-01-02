"""Small helpers every service uses."""

from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.db.base import Base
from wah_server.errors import AppError


def get_by_uuid[T: Base](db: Session, model: type[T], uuid: str) -> T:
    """Load a row by its public uuid, or raise 404."""
    row = db.scalar(select(model).where(model.uuid == uuid))  # type: ignore[attr-defined]
    if row is None:
        raise AppError(404, "not_found", f"No {model.__tablename__} with that id.")
    return row


def ensure_version(entity: Base | BaseModel, expected: int | None) -> None:
    """Optimistic lock check for If-Match: 409 if the client edited an old version."""
    current = getattr(entity, "version")  # noqa: B009 — not every row has it statically
    if expected is not None and expected != current:
        raise AppError(
            409,
            "stale_version",
            "This record was changed by someone else.",
            {"current_version": current},
        )


@dataclass(frozen=True)
class PageRequest:
    """`?limit=&cursor=` from a list endpoint. The cursor is the last uuid of the previous page."""

    limit: int = 100
    cursor: str | None = None
