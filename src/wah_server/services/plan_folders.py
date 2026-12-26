"""Filling path-profile folders for an offload's plan (dev-docs/03 Copy plans).

A profile whose template needs a value nobody gave (no camera on the roll, an unset project
field…) isn't an error here: the name is collected in `missing`, so a preview can list every
missing value at once and the commit can refuse with all of them.
"""

from dataclasses import dataclass, field
from datetime import UTC
from typing import Any

from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import Camera, PathProfile, ProfileScope, Project, ProjectDay
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.services.project_variables import check_used, day_values, project_values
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
    """A value the plan needs: the profiles needing it, and the source folders it's for."""

    profiles: set[str] = field(default_factory=set)
    paths: set[str] = field(default_factory=set)


class FolderResolver:
    """Fills each profile's folder once per set of values; records what's missing."""

    def __init__(self, db: Session, project: Project) -> None:
        today = utcnow().astimezone(UTC).date().isoformat()
        self.values = {**project_values(db, project), "date": today}
        self.storage_root_key = project.storage_root_key
        self.cache: dict[tuple[object, ...], str | set[str]] = {}
        self.missing: dict[str, Missing] = {}

    def resolve(self, profile: PathProfile, shot: ShotWith, where: str | None) -> str | None:
        """The profile's folder, or None if a value is missing (noted for `where`)."""
        key = (profile.id, *shot.key)
        if key not in self.cache:
            self._ensure_offloadable(profile)
            self.cache[key] = self._fill(profile, {**self.values, **shot.values()})
        found = self.cache[key]
        if isinstance(found, str):
            return found
        for name in found:
            missing = self.missing.setdefault(name, Missing())
            missing.profiles.add(profile.key)
            if where is not None:
                missing.paths.add(where)
        return None

    def _ensure_offloadable(self, profile: PathProfile) -> None:
        # An offload copies into one place: the project folder on the project's root.
        if (
            profile.scope is ProfileScope.PROJECT
            and profile.storage_root_key == self.storage_root_key
        ):
            return
        raise AppError(
            422,
            "profile_not_offloadable",
            f"Profile '{profile.key}' isn't in the project folder on the project's storage "
            "root, so a card can't be copied through it.",
            {"profile": profile.key},
        )

    def _fill(self, profile: PathProfile, values: dict[str, Any]) -> str | set[str]:
        """The folder, or the names of the values it still needs."""
        used = template_fields(profile.folder_template)
        missing = used - {*values, "asset_type"}
        if missing:
            return missing
        values = {**values, "asset_type": profile.asset_type_key}
        try:
            check_used(values, used)
            return normalize_relative_path(fill(profile.folder_template, values))
        except UnsafePathError as error:
            raise AppError(422, "invalid_template", str(error)) from error
