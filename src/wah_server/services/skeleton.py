"""A new project's empty folders: the project folder plus every path template flagged
`create_on_project_start` (dev-docs/03 Project skeleton).

A path template's folder template may use variables only known later (`{session}`, `{roll}`), so
the skeleton folder is the template's leading segments that need nothing but the project:
`{project_path}/VIDEO/{session}` gives the project's `VIDEO`.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import PathTemplate, Project
from wah_server.paths import UnsafePathError
from wah_server.services import audit
from wah_server.services.common import get_by_uuid
from wah_server.services.path_templates import effective_path_templates
from wah_server.services.project_root import project_folder_template
from wah_server.services.project_variables import check_used, project_values
from wah_server.services.storage_roots import find_root
from wah_server.services.workstation_mounts import mount_path
from wah_server.templates import fill, template_fields


@dataclass(frozen=True)
class SkeletonFolder:
    path_template: str
    storage_root: str
    root_relative_path: str
    absolute_path: str | None  # on the calling workstation, if it mounts the root


@dataclass(frozen=True)
class SkeletonResult:
    created: list[str]  # "<root>:<path>" made just now
    existing: list[str]
    skipped_roots: list[str]  # roots this server doesn't mount


def project_skeleton(
    db: Session, project_uuid: str, workstation_id: int | None
) -> list[SkeletonFolder]:
    """The folders a new project needs, project folder first, without duplicates."""
    project = get_by_uuid(db, Project, project_uuid)
    top = project_folder_template(db).key
    folders = [SkeletonFolder(top, project.storage_root.key, project.root_path, None)]
    values = project_values(db, project)
    for path_template in effective_path_templates(db, project.uuid, None):
        if path_template.create_on_project_start:
            folders.append(_folder(path_template, values))
    unique: dict[tuple[str, str], SkeletonFolder] = {}
    for folder in folders:
        if folder.root_relative_path:
            unique.setdefault((folder.storage_root, folder.root_relative_path), folder)
    return [_with_absolute(db, f, workstation_id) for f in unique.values()]


def create_skeleton(
    db: Session, actor: Actor, project_uuid: str, mounts: dict[str, Path]
) -> SkeletonResult:
    """Make the skeleton on the roots this server mounts (WAH_SERVER_MOUNTS)."""
    if not mounts:
        raise AppError(
            409,
            "no_server_mounts",
            "The server mounts no storage; create the folders listed by GET .../skeleton.",
        )
    created: list[str] = []
    existing: list[str] = []
    skipped: set[str] = set()
    for folder in project_skeleton(db, project_uuid, None):
        base = mounts.get(folder.storage_root)
        if base is None:
            skipped.add(folder.storage_root)
            continue
        target = base / folder.root_relative_path
        label = f"{folder.storage_root}:{folder.root_relative_path}"
        (existing if target.is_dir() else created).append(label)
        target.mkdir(parents=True, exist_ok=True)
    result = SkeletonResult(created, existing, sorted(skipped))
    project = get_by_uuid(db, Project, project_uuid)
    after = {"created": created, "skipped_roots": result.skipped_roots}
    audit.record(db, actor, "project.skeleton.create", project, audit.Change(after=after))
    return result


def fixed_part(template: str, values: dict[str, Any]) -> str:
    """The template's leading segments that only use known `values`, filled in."""
    kept: list[str] = []
    for segment in template.split("/"):
        names = template_fields(segment)
        if not names <= values.keys():
            break
        check_used(values, names)
        kept.append(fill(segment, values))
    return "/".join(kept)


def _folder(path_template: PathTemplate, values: dict[str, Any]) -> SkeletonFolder:
    try:
        path = fixed_part(path_template.folder, values)
    except UnsafePathError as error:
        raise AppError(422, "invalid_variable", f"{path_template.key}: {error}") from error
    return SkeletonFolder(path_template.key, path_template.storage_root_key, path, None)


def _with_absolute(
    db: Session, folder: SkeletonFolder, workstation_id: int | None
) -> SkeletonFolder:
    if workstation_id is None:
        return folder
    mount = mount_path(db, workstation_id, find_root(db, folder.storage_root))
    if mount is None:
        return folder
    absolute = f"{mount.rstrip('/')}/{folder.root_relative_path}"
    return SkeletonFolder(
        folder.path_template, folder.storage_root, folder.root_relative_path, absolute
    )
