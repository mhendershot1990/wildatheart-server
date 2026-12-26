"""Filling path-template folders for an offload's plan (dev-docs/03 Copy plans).

A path template whose template needs a value nobody gave (no camera on the roll, an unset project
field…) isn't an error here: the name is collected in `missing`, so a preview can list every
missing value at once and the commit can refuse with all of them.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import Camera, PathTemplate, Project, ProjectDay
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.services.path_templates import is_offloadable
from wah_server.services.project_variables import check_used, day_values, project_values, today
from wah_server.templates import fill, template_fields


@dataclass(frozen=True)
class ShotWith:
    """What fills a folder template besides the project: from a tag, else from the card."""

    roll: str | None
    camera: Camera | None
    day: ProjectDay | None
    lang: str | None = None

    @property
    def key(self) -> tuple[str | None, ...]:
        camera = self.camera.uuid if self.camera else None
        return (self.roll, camera, self.day.uuid if self.day else None, self.lang)

    def values(self) -> dict[str, Any]:
        named = {
            "roll": self.roll,
            "camera": self.camera.label if self.camera else None,
            "lang": self.lang,
        }
        return day_values(self.day) | {name: value for name, value in named.items() if value}


@dataclass
class Missing:
    """A value the plan needs: the path templates needing it, and the source folders it's for."""

    path_templates: set[str] = field(default_factory=set)
    paths: set[str] = field(default_factory=set)


class FolderResolver:
    """Fills each path template's folder once per set of values; records what's missing."""

    def __init__(self, db: Session, project: Project, user: str | None) -> None:
        self.values = {**project_values(db, project), "date": today()}
        if user is not None:
            self.values["user"] = user
        self.project = project
        self.cache: dict[tuple[object, ...], str | set[str]] = {}
        self.missing: dict[str, Missing] = {}

    def resolve(self, path_template: PathTemplate, shot: ShotWith, where: str | None) -> str | None:
        """The folder in the project folder, or None if a value is missing (noted for `where`)."""
        key = (path_template.id, *shot.key)
        if key not in self.cache:
            self._ensure_offloadable(path_template)
            self.cache[key] = self._fill(path_template, {**self.values, **shot.values()})
        found = self.cache[key]
        if isinstance(found, str):
            return found
        for name in found:
            missing = self.missing.setdefault(name, Missing())
            missing.path_templates.add(path_template.key)
            if where is not None:
                missing.paths.add(where)
        return None

    def _ensure_offloadable(self, path_template: PathTemplate) -> None:
        if is_offloadable(path_template, self.project):
            return
        raise AppError(
            422,
            "path_not_offloadable",
            f"Files can't be copied through path template '{path_template.key}': it needs type "
            "copy, the project's storage root and a folder starting with {project_path}.",
            {"path_template": path_template.key},
        )

    def _fill(self, path_template: PathTemplate, values: dict[str, Any]) -> str | set[str]:
        """The folder, or the names of the values it still needs."""
        used = template_fields(path_template.folder)
        missing = used - {*values, "asset_type"}
        if missing:
            return missing
        values = {**values, "asset_type": path_template.asset_type_key}
        try:
            check_used(values, used)
            whole = normalize_relative_path(fill(path_template.folder, values))
            return self.project.relative(path_template.storage_root_key, whole)
        except UnsafePathError as error:
            raise AppError(422, "invalid_template", str(error)) from error
