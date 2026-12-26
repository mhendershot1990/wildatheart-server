"""Which folder an asset goes to, and how much of its source path it keeps (dev-docs/03)."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, replace

from sqlalchemy.orm import Session

from wah_server.models import Camera, KeepFolders, PathTemplate, Project, ProjectDay
from wah_server.models.config_bodies.workflows import CopyRow
from wah_server.services.path_templates import effective_path_template
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.plan_folders import FolderResolver, ShotWith
from wah_server.services.plan_model import Decision, PlanInputs
from wah_server.services.plan_rows import kept_from
from wah_server.services.plan_tags import Covering
from wah_server.services.roll_names import sanitize


class Places:
    """Fills the folder of each picked path; collects the files that have no path yet."""

    def __init__(self, db: Session, project: Project, user: str | None) -> None:
        self.db = db
        self.project = project
        self.folders = FolderResolver(db, project, user)
        self.path_templates: dict[str, PathTemplate] = {}
        self.unplaced: dict[str, set[str]] = defaultdict(set)  # tag → source folders

    def placed(self, decision: Decision, cover: Covering, box: str) -> Decision:
        """A tagged file's decision with its folder: the user's pick, else its copy row's."""
        row, tag = decision.copy_row, decision.asset_type.key if decision.asset_type else ""
        key = cover.text("path_template") or (row.path_template if row else None)
        where = cover.entry or box
        if key is None:
            self.unplaced[tag].add(where)
            return decision
        path_template = self._path_template(key)
        shot = replace(decision.shot, asset_type=tag)
        return replace(
            decision,
            path_template=path_template,
            folder=self.folders.resolve(path_template, shot, where or None),
            dropped=_dropped(cover, row, box),
        )

    def _path_template(self, key: str) -> PathTemplate:
        if key not in self.path_templates:
            self.path_templates[key] = effective_path_template(self.db, self.project, key)
        return self.path_templates[key]


@dataclass(frozen=True)
class CardDetails:
    """What the offload itself says; a tag's details go first."""

    roll: str | None
    camera: Camera | None
    day: ProjectDay | None
    cameras: Mapping[str, Camera]  # the project's, by uuid
    days: Mapping[str, ProjectDay]

    def shot(self, cover: Covering, keep: KeepFolders, box: str) -> ShotWith:
        """When the source's folders go, the one a file was in still names its roll."""
        roll = self.roll if keep is KeepFolders.ALL else _roll_from_folder(cover, box, self.roll)
        return ShotWith(
            roll=cover.text("roll") or roll,
            camera=self.cameras.get(cover.text("camera_uuid") or "") or self.camera,
            day=self.days.get(cover.text("shoot_day_uuid") or "") or self.day,
            lang=cover.text("lang"),
        )


def card_details(project: Project, inputs: PlanInputs) -> CardDetails:
    """The offload's roll, camera and day, and what a tag can pick instead."""
    return CardDetails(
        inputs.roll_name,
        inputs.camera,
        inputs.day,
        cameras={c.uuid: c for c in CAMERAS.entries(project)},
        days={d.uuid: d for d in DAYS.entries(project)},
    )


def kept_folders(cover: Covering, row: CopyRow | None) -> KeepFolders:
    """The user's pick for the file, else its copy row's setting."""
    picked = cover.text("keep")
    if picked is not None:
        return KeepFolders(picked)
    if cover.text("path_template") or row is None:
        return KeepFolders.ALL
    return row.keep


def _dropped(cover: Covering, row: CopyRow | None, box: str) -> str:
    """The source folder left out of the target: everything above what is kept."""
    if kept_folders(cover, row) is KeepFolders.TOGETHER:
        return box
    if cover.keep_from is not None:
        return _outer(cover.keep_from, box)
    return _outer(kept_from(row.match, box), box) if row else ""


def _outer(folder: str, box: str) -> str:
    """The folder if the asset's container is in it, else the container."""
    return folder if len(folder) <= len(box) else box


def _roll_from_folder(cover: Covering, box: str, default: str | None) -> str | None:
    """The tagged folder's name, else the name of the folder the asset is in."""
    folder = _outer(cover.entry, box) if cover.entry else box
    return sanitize(folder.rsplit("/", 1)[-1]) if folder else default
