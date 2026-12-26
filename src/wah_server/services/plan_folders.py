"""Filling path-profile folders for an offload's plan (dev-docs/03 Copy plans).

A profile whose template needs a value nobody gave (no camera on the roll, an unset project
field…) isn't an error here: the name is collected in `missing`, so a preview can list every
missing value at once and the commit can refuse with all of them.
"""

from datetime import UTC
from typing import Any

from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import Camera, PathProfile, ProfileScope, Project, ProjectDay
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.services.project_variables import check_used, day_values, project_values
from wah_server.templates import fill, template_fields


def offload_values(
    db: Session,
    project: Project,
    roll_name: str | None,
    camera: Camera | None,
    day: ProjectDay | None,
) -> dict[str, Any]:
    """What an offload knows: the project's variables, the shoot day, camera and roll."""
    values: dict[str, Any] = {
        **project_values(db, project),
        **day_values(day),
        "date": utcnow().astimezone(UTC).date().isoformat(),
    }
    if roll_name:
        values["roll"] = roll_name
    if camera is not None:
        values["camera"] = camera.label
    return values


class FolderResolver:
    """Fills each profile's folder template once per plan; records what's missing."""

    def __init__(self, project: Project, values: dict[str, Any]) -> None:
        self.values = values
        self.storage_root_key = project.storage_root_key
        self.cache: dict[int, str | None] = {}
        self.missing: dict[str, set[str]] = {}  # variable → keys of the profiles needing it

    def resolve(self, profile: PathProfile) -> str | None:
        """The profile's folder, or None if a value it needs is missing."""
        if profile.id not in self.cache:
            self._ensure_offloadable(profile)
            self.cache[profile.id] = self._fill(profile)
        return self.cache[profile.id]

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

    def _fill(self, profile: PathProfile) -> str | None:
        used = template_fields(profile.folder_template)
        missing = used - {*self.values, "asset_type"}
        for name in missing:
            self.missing.setdefault(name, set()).add(profile.key)
        if missing:
            return None
        values = {**self.values, "asset_type": profile.asset_type_key}
        try:
            check_used(values, used)
            return normalize_relative_path(fill(profile.folder_template, values))
        except UnsafePathError as error:
            raise AppError(422, "invalid_template", str(error)) from error
