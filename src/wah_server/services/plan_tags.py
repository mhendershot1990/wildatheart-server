"""The user's tags on an offload's files and folders (dev-docs/03 Asset tags).

A tag covers a file, or everything in a folder. Each detail comes from the longest path that
sets it, so a camera set on `Footage/CamB` doesn't undo the asset type set on `Footage`.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import chain
from typing import cast

from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import Project
from wah_server.models.config_bodies.workflows import CopyRow
from wah_server.schemas.tags import FileTag
from wah_server.services.asset_types import get_active_type
from wah_server.services.path_templates import effective_path_template, ensure_offloadable
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.plan_exclusions import unknown_entries, with_folders


@dataclass(frozen=True)
class Covering:
    """The tags covering one asset, merged."""

    details: Mapping[str, object]
    entry: str | None = None  # the longest path covering it
    # The folder a path or `keep` was picked for: what is below it is kept.
    keep_from: str | None = None

    def text(self, name: str) -> str | None:
        value = self.details.get(name)
        return value if isinstance(value, str) else None

    def many(self, name: str) -> list[str]:
        value = self.details.get(name)
        return cast(list[str], value) if isinstance(value, list) else []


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
            if {"path_templates", "keep"} & self.tags[path].keys():
                keep_from = path
        return Covering(details, ordered[-1], keep_from)


def stored(tags: Mapping[str, FileTag]) -> dict[str, dict[str, object]]:
    """The tags as the offload's JSON column keeps them."""
    return {path: tag.model_dump(mode="json", exclude_none=True) for path, tag in tags.items()}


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
    db: Session, project: Project, tags: Mapping[str, FileTag], copy_rows: Sequence[CopyRow]
) -> None:
    """Every asset type, path, day and camera the user picked must exist."""
    types = {t.asset_type for t in tags.values()} | {r.match.asset_type for r in copy_rows}
    for key in sorted(filter(None, types)):
        get_active_type(db, key)
    for uuid in {t.shoot_day_uuid for t in tags.values()}:
        DAYS.in_project(db, project, uuid)
    for uuid in {t.camera_uuid for t in tags.values()}:
        CAMERAS.in_project(db, project, uuid)
    picked = [
        *(t.path_templates or [] for t in tags.values()),
        *(r.path_templates for r in copy_rows),
    ]
    for key in sorted(set(chain.from_iterable(picked))):
        ensure_offloadable(effective_path_template(db, project, key))
