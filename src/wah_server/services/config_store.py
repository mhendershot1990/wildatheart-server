"""Finding and saving config rows (dev-docs/02 config).

The row itself checks its body (models/config.py); this turns a refusal into a 422. Loading
is plain `select(PathTemplate)`, `get_by_uuid(db, PathTemplate, uuid)` or the helpers here.
"""

from collections.abc import Callable, Mapping
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import Config, Project


def rows[T: Config](
    db: Session, model: type[T], project: Project | None = None, *, archived: bool = False
) -> list[T]:
    """A project's own rows of one kind, or the global ones, by key."""
    stmt = select(model).where(_scope(model, project)).order_by(model.key)
    if not archived:
        stmt = stmt.where(model.archived_at.is_(None))
    return list(db.scalars(stmt))


def find[T: Config](
    db: Session, model: type[T], key: str, project: Project | None = None
) -> T | None:
    """The row with this key in a project, or among the global ones; archived or not."""
    return db.scalar(select(model).where(model.key == key, _scope(model, project)))


def key_exists(db: Session, model: type[Config], key: str) -> bool:
    """Whether any row has this key, global or in some project."""
    return db.scalar(select(model.id).where(model.key == key).limit(1)) is not None


def build[T: Config](
    model: type[T], key: str, body: Mapping[str, Any], project: Project | None = None
) -> T:
    """A new row, checked but not yet added to the session."""
    return _checked(lambda: model(key=key, project=project, body=dict(body)))


def add[T: Config](
    db: Session, model: type[T], key: str, body: Mapping[str, Any], project: Project | None = None
) -> T:
    """Save a new row; 422 if its body isn't valid."""
    row = build(model, key, body, project)
    db.add(row)
    db.flush()
    return row


def change(db: Session, row: Config, changes: Mapping[str, Any]) -> None:
    """Replace some of a row's values; the whole body is checked again."""

    def merge() -> None:
        row.body = {**row.body, **changes}

    _checked(merge)
    db.flush()


def _scope(model: type[Config], project: Project | None) -> Any:
    return model.project_id.is_(None) if project is None else model.project_id == project.id


def _checked[R](write: Callable[[], R]) -> R:
    try:
        return write()
    except ValidationError as error:
        problems = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()]
        raise AppError(422, "validation_failed", "; ".join(problems)) from error
