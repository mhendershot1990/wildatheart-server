"""Which folder an asset goes to, and how much of its source path it keeps (dev-docs/03)."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from wah_server.models import AssetType, Camera, PathProfile, Project, ProjectDay
from wah_server.models.assets import CARD_EXTRAS
from wah_server.models.config_bodies.offload_templates import OffloadRule
from wah_server.services.path_profiles import OCF, effective_profile, offload_profiles
from wah_server.services.plan_folders import FolderResolver, ShotWith
from wah_server.services.plan_tags import Covering
from wah_server.services.roll_names import sanitize


@dataclass
class FolderChoice:
    """An asset type without one clear folder: the profiles to choose from, and for what."""

    profiles: list[str]
    paths: set[str] = field(default_factory=set)


class Places:
    """Picks profiles and fills their folders; collects what the user still has to choose."""

    def __init__(self, db: Session, project: Project) -> None:
        self.db = db
        self.project = project
        self.profiles = offload_profiles(db, project)
        self.folders = FolderResolver(db, project)
        self.choices: dict[str, FolderChoice] = {}  # by asset type

    def profile(
        self, asset_type: AssetType, rule: OffloadRule | None, cover: Covering, where: str
    ) -> PathProfile | None:
        """The tag's folder, else the rule's, else the asset type's; None if it isn't clear."""
        chosen = cover.text("folder")
        if chosen is not None:
            return self.profiles[chosen]
        if rule is not None and rule.folder:
            return effective_profile(self.db, self.project, rule.folder)
        if asset_type.key in {OCF, CARD_EXTRAS}:  # a card's index files stay with its clips
            return effective_profile(self.db, self.project, OCF)
        fitting = [p for p in self.profiles.values() if p.asset_type_key == asset_type.key]
        if len(fitting) == 1:
            return fitting[0]
        options = [p.key for p in fitting] or list(self.profiles)
        self.choices.setdefault(asset_type.key, FolderChoice(options)).paths.add(where)
        return None


@dataclass(frozen=True)
class CardDetails:
    """What the offload itself says; a tag's details go first."""

    roll: str | None
    camera: Camera | None
    day: ProjectDay | None
    cameras: Mapping[str, Camera]  # the project's, by uuid
    days: Mapping[str, ProjectDay]

    def with_tag(self, cover: Covering, roll: str | None) -> ShotWith:
        return ShotWith(
            roll=cover.text("roll") or roll,
            camera=self.cameras.get(cover.text("camera_uuid") or "") or self.camera,
            day=self.days.get(cover.text("shoot_day_uuid") or "") or self.day,
            lang=cover.text("lang"),
        )


def outer(tagged: str | None, container: str) -> str:
    """The tagged folder if the asset's container is in it, else the container."""
    return tagged if tagged is not None and len(tagged) <= len(container) else container


def roll_from_folder(cover: Covering, container: str, default: str | None) -> str | None:
    """The tagged folder's name, else the name of the folder the asset is in."""
    folder = outer(cover.entry, container)
    return sanitize(folder.rsplit("/", 1)[-1]) if folder else default
