"""Which folder an asset goes to, and how much of its source path it keeps (dev-docs/03)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import Camera, KeepFolders, PathTemplate, Project, ProjectDay
from wah_server.models.config_bodies.workflows import CopyRow
from wah_server.services.path_templates import effective_path_template
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.plan_folders import FolderResolver, ShotWith
from wah_server.services.plan_model import Place, PlanInputs, Take
from wah_server.services.plan_rows import kept_from
from wah_server.services.plan_tags import Covering
from wah_server.services.plan_takers import Taker
from wah_server.services.roll_names import sanitize


@dataclass(frozen=True)
class OnSource:
    """Where an asset is on the source."""

    cover: Covering
    box: str  # the folder that holds all of it
    path: str  # its first file


class Places:
    """Fills the folder of each picked path."""

    def __init__(self, db: Session, project: Project, inputs: PlanInputs) -> None:
        self.db = db
        self.project = project
        self.drive_paths = inputs.drive_paths
        self.folders = FolderResolver(db, project, inputs.user)
        self.path_templates: dict[str, PathTemplate] = {}

    def take(self, taker: Taker, shot: ShotWith, asset: OnSource) -> Take:
        """What the taker's job does with a tagged asset: it goes to the paths the user picked,
        else to its copy row's."""
        row = taker.copy_row
        keys = asset.cover.many("path_templates") or (row.path_templates if row else [])
        take = Take(taker.workflow, row)
        if not keys or taker.asset_type is None:
            return take
        shot = replace(shot, asset_type=taker.asset_type)
        places = [self._place(key, row, shot, asset) for key in keys]
        _refuse_same_location(places)
        drives = self.drive_paths.get(taker.workflow, ())
        on_drives = [self._place(key, row, shot, asset) for key in drives]
        return replace(
            take,
            places=tuple(places),
            drive_places=tuple(replace(place, on_drive=True) for place in on_drives),
        )

    def _place(self, key: str, row: CopyRow | None, shot: ShotWith, asset: OnSource) -> Place:
        path_template = self._path_template(key)
        where = asset.cover.entry or asset.box or None
        folder = self.folders.resolve(path_template, shot, where)
        return Place(path_template, folder, _dropped(asset.cover, row, asset.box, asset.path))

    def _path_template(self, key: str) -> PathTemplate:
        if key not in self.path_templates:
            self.path_templates[key] = effective_path_template(self.db, self.project, key)
        return self.path_templates[key]


def _refuse_same_location(places: Sequence[Place]) -> None:
    """A job writes a file to a location once; wah-copyd can't do it twice."""
    roots = [place.path_template.storage_root_key for place in places]
    if len(set(roots)) < len(roots):
        keys = [place.path_template.key for place in places]
        raise AppError(
            422,
            "same_location_twice",
            f"The paths {', '.join(keys)} are on the same location. One copy job writes a file to "
            "a location once: use another workflow for the second path.",
            {"path_templates": keys},
        )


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
    if cover.many("path_templates") or row is None:
        return KeepFolders.ALL
    return row.keep


def _dropped(cover: Covering, row: CopyRow | None, box: str, path: str) -> str:
    """The source folder left out of the target: everything above what is kept."""
    if kept_folders(cover, row) is KeepFolders.TOGETHER:
        return box
    if cover.keep_from is not None:
        return _outer(cover.keep_from, box)
    return _outer(kept_from(row.match, path.rpartition("/")[0]), box) if row else ""


def _outer(folder: str, box: str) -> str:
    """The folder if the asset's container is in it, else the container."""
    return folder if len(folder) <= len(box) else box


def _roll_from_folder(cover: Covering, box: str, default: str | None) -> str | None:
    """The tagged folder's name, else the name of the folder the asset is in."""
    folder = _outer(cover.entry, box) if cover.entry else box
    return sanitize(folder.rsplit("/", 1)[-1]) if folder else default
