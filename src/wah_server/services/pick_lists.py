"""A project's lists of days and cameras, kept in JSON columns on the project (dev-docs/02).

Saving an entry leaves the project's own `version` alone: adding a day must not make someone
who is editing the project start over.
"""

from dataclasses import dataclass

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import Camera, Project, ProjectDay
from wah_server.models.shoot import PickListEntry
from wah_server.services.common import PageRequest


@dataclass(frozen=True)
class PickList[E: PickListEntry]:
    column: str  # on projects
    entry: type[E]
    what: str

    def entries(self, project: Project) -> list[E]:
        """Every entry, newest first."""
        rows = [self.entry.model_validate(row) for row in getattr(project, self.column)]
        return sorted(rows, key=lambda e: e.uuid, reverse=True)

    def page(self, project: Project, page: PageRequest) -> tuple[list[E], str | None]:
        """One page of entries, newest first, and the next cursor."""
        rows = [e for e in self.entries(project) if page.cursor is None or e.uuid < page.cursor]
        more = len(rows) > page.limit
        return rows[: page.limit], rows[page.limit - 1].uuid if more else None

    def find(self, db: Session, uuid: str) -> tuple[Project, E]:
        """The entry with this uuid and its project, or 404."""
        column = getattr(Project, self.column)
        for project in db.scalars(select(Project).where(func.instr(column, uuid) > 0)):
            for entry in self.entries(project):
                if entry.uuid == uuid:
                    return project, entry
        raise AppError(404, "not_found", f"No {self.what} with that id.")

    def in_project(self, db: Session, project: Project, uuid: str | None) -> E | None:
        """The entry (None for None); 422 `wrong_project` if it's another project's."""
        if uuid is None:
            return None
        owner, entry = self.find(db, uuid)
        if owner.id != project.id:
            raise AppError(422, "wrong_project", f"That {self.what} belongs to another project.")
        return entry

    def save(self, db: Session, project: Project, entry: E) -> None:
        """Add the entry, or replace the one with its uuid."""
        entry.updated_at = utcnow()
        others = [row for row in getattr(project, self.column) if row["uuid"] != entry.uuid]
        rows = [*others, entry.model_dump(mode="json")]
        db.flush()
        db.execute(
            update(Project)
            .where(Project.id == project.id)
            .values({self.column: rows})
            .execution_options(synchronize_session=False)
        )
        db.expire(project, [self.column])


DAYS = PickList("project_days", ProjectDay, "shoot day")
CAMERAS = PickList("cameras", Camera, "camera")
