"""The user's tags on an offload's files and folders (dev-docs/03 Asset tags).

A tag covers a file, or everything in a folder. Each detail comes from the longest path that
sets it, so a camera set on `Footage/CamB` doesn't undo the asset type set on `Footage`.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import OffloadLayout, Project
from wah_server.schemas.tags import FileTag
from wah_server.services.asset_types import get_active_type
from wah_server.services.path_templates import offload_path_templates
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.plan_exclusions import unknown_entries, with_folders


@dataclass(frozen=True)
class Covering:
    """The tags covering one asset, merged."""

    details: Mapping[str, object]
    entry: str | None = None  # the longest path covering it
    keep_from: str | None = None  # the tagged folder whose subfolders are kept

    def text(self, name: str) -> str | None:
        value = self.details.get(name)
        return value if isinstance(value, str) else None


UNTAGGED = Covering({})


class TagLookup:
    def __init__(self, tags: Mapping[str, FileTag]) -> None:
        self.tags = stored(tags)

    def covering(self, paths: Iterable[str]) -> Covering:
        """Every tag on any of these files or a folder they're in, the longest path winning."""
        if not self.tags:
            return UNTAGGED
        found = {p for path in paths for p in with_folders(path) if p in self.tags}
        if not found:
            return UNTAGGED
        details: dict[str, object] = {}
        keep_from = None
        ordered = sorted(found, key=lambda p: (len(p), p))
        for path in ordered:
            details |= self.tags[path]
            if "keep_subfolders" in self.tags[path]:
                keep_from = path if self.tags[path]["keep_subfolders"] else None
        return Covering(details, ordered[-1], keep_from)


def stored(tags: Mapping[str, FileTag]) -> dict[str, dict[str, object]]:
    """The tags as the offload's JSON column keeps them."""
    return {path: tag.model_dump(exclude_none=True) for path, tag in tags.items()}


def ensure_known_paths(tags: Iterable[str], paths: Iterable[str]) -> None:
    """Every tag must name a file or folder of the manifest (422 otherwise)."""
    unknown = unknown_entries(tags, paths)
    if unknown:
        raise AppError(
            422,
            "unknown_tag_path",
            "Some tags name paths that aren't on the source.",
            {"paths": unknown[:50]},
        )


def ensure_usable(
    db: Session, project: Project, layout: OffloadLayout, tags: Mapping[str, FileTag]
) -> None:
    """Every tag's asset type, folder, day and camera must exist, and suit the layout."""
    for key in sorted({t.asset_type for t in tags.values() if t.asset_type}):
        get_active_type(db, key)
    for uuid in {t.shoot_day_uuid for t in tags.values()}:
        DAYS.in_project(db, project, uuid)
    for uuid in {t.camera_uuid for t in tags.values()}:
        CAMERAS.in_project(db, project, uuid)
    path_templates = offload_path_templates(db, project)
    for path, tag in tags.items():
        problem = _problem(tag, layout, tag.folder is None or tag.folder in path_templates)
        if problem:
            raise AppError(422, "invalid_tag", f"{path}: {problem}", {"path": path})


def _problem(tag: FileTag, layout: OffloadLayout, folder_exists: bool) -> str | None:
    if tag.keep_subfolders is not None and layout is not OffloadLayout.SORT:
        return "keep_subfolders needs layout sort; the others always keep them."
    if tag.folder is not None and layout is OffloadLayout.AS_IS:
        return "layout as_is keeps the source's folders, so a tag can't choose one."
    if not folder_exists:
        return f"'{tag.folder}' isn't a folder of this project that files can be copied into."
    return None
