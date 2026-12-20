"""Renaming a project before it has files (dev-docs/03 Project folder).

Until anything is offloaded or written into a project, its code can change and its folder
follows the project_root template as the code, name or fields change, so a typo made in New
project can still be fixed. If the server mounts the root and already made the folder, the
folder is renamed on disk. Once the project has files, its code and folder are fixed.
"""

from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.config import get_settings
from wah_server.errors import AppError
from wah_server.models import Project
from wah_server.services.project_root import folder_from_template


def ensure_no_files(project: Project, what: str) -> None:
    """409 once the project has files: they were written under its current folder."""
    if project.has_files:
        raise AppError(
            409,
            "project_has_files",
            f"{project.code} already has files, so its {what} can't change.",
        )


def follows_template(db: Session, project: Project) -> bool:
    """True if the folder is still the one the template gives (not an admin's own path)."""
    try:
        return project.root_path == folder_from_template(db, project)
    except AppError:
        return False


def rename_code(db: Session, project: Project, code: Any) -> None:
    """A new code, if it differs, while the project has no files."""
    if not isinstance(code, str) or code == project.code:
        return
    ensure_no_files(project, "code")
    if db.scalar(select(Project.id).where(Project.code == code)) is not None:
        raise AppError(409, "project_code_taken", f"A project with code {code} exists.")
    project.code = code


def refile(db: Session, project: Project, manual_path: str | None, *, auto: bool) -> None:
    """Move the folder to the admin's path, or (auto) to where the template now puts it."""
    old = project.root_path
    if manual_path is not None:
        ensure_no_files(project, "folder")
        new = manual_path
    elif auto and not project.has_files:
        new = folder_from_template(db, project)
    else:
        return
    if new == old:
        return
    _ensure_path_free(db, project, new)
    _move_on_disk(project.storage_root.key, old, new)
    project.root_path = new


def _ensure_path_free(db: Session, project: Project, path: str) -> None:
    stmt = select(Project.id).where(
        Project.storage_root_id == project.storage_root_id,
        Project.root_path == path,
        Project.id != project.id,
    )
    if db.scalar(stmt) is not None:
        raise AppError(
            409, "root_path_taken", f"Another project already uses {path}.", {"root_path": path}
        )


def _move_on_disk(root_key: str, old: str, new: str) -> None:
    # Only on roots this server mounts; a folder made by hand elsewhere stays where it is.
    base = get_settings().server_mounts.get(root_key)
    if base is None or not (base / old).is_dir():
        return
    target = Path(base / new)
    if target.exists():
        raise AppError(
            409, "folder_exists", f"{new} already exists on the share.", {"root_path": new}
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    (base / old).rename(target)
