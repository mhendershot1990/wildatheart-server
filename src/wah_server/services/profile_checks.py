"""Which variables and scopes a path profile may use (dev-docs/02 Template variables)."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import ProfileScope
from wah_server.models.assets import PROJECT_ROOT
from wah_server.paths import UnsafePathError
from wah_server.services.project_variables import allowed_names, field_names
from wah_server.templates import OFFLOAD_FIELDS, check_known

OCF = "ocf"
# What is known when a new project's folder is named: the project and today's date.
ROOT_FIELDS = frozenset({"project_code", "title", "name", "year", "date"})


@dataclass(frozen=True)
class ProfileShape:
    """The parts of a profile (new, or after an edit) that the checks look at."""

    key: str
    folder_template: str
    filename_template: str | None
    scope: ProfileScope
    asset_type: Any  # key, model or None: only whether there is one matters


def check_profile(db: Session, shape: ProfileShape) -> None:
    """422 if a template uses an unknown variable, or the ocf profile breaks offloads."""
    allowed = allowed_names(db)
    if shape.filename_template is not None and shape.asset_type is None:
        raise AppError(422, "asset_type_required", "A profile with file names needs a type.")
    if shape.key == OCF:
        _check_ocf_scope(shape.scope)
        allowed = OFFLOAD_FIELDS | field_names(db)
    if shape.key == PROJECT_ROOT:
        _check_project_root(shape)
        allowed = ROOT_FIELDS | field_names(db)
    _check_names(shape.folder_template, allowed, shape.key)
    if shape.filename_template is not None:
        _check_names(shape.filename_template, allowed, shape.key)


def _check_ocf_scope(scope: ProfileScope) -> None:
    # Offloads copy into the project folder and only know the roll, its day and camera.
    if scope is not ProfileScope.PROJECT:
        raise AppError(422, "invalid_scope", "The ocf profile must be project-scoped.")


def _check_project_root(shape: ProfileShape) -> None:
    if shape.scope is not ProfileScope.ROOT or shape.filename_template is not None:
        raise AppError(
            422,
            "invalid_scope",
            "The project_root profile names a folder directly under its root: scope root, "
            "no file name template.",
        )


def _check_names(template: str, allowed: frozenset[str], key: str) -> None:
    try:
        check_known(template, allowed)
    except UnsafePathError as error:
        raise AppError(422, "invalid_template", f"{key} profile: {error}") from error
