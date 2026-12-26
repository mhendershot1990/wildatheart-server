"""Recording a file a tool made or will make: its asset, and the one place it is."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    Asset,
    AssetFile,
    AssetStatus,
    AssetType,
    FileRole,
    PathTemplate,
    Project,
    StorageRoot,
)
from wah_server.services import audit


@dataclass(frozen=True)
class NewOutput:
    project: Project
    asset_type: AssetType | None  # null only for a folder-only path template, which is refused
    storage_root: StorageRoot
    relative_path: str
    root_relative_path: str
    folder: str
    path_template: PathTemplate | None = None
    version: int | None = None
    tool: str | None = None

    @property
    def in_project(self) -> bool:
        return self.relative_path != self.root_relative_path


def reserve_output(db: Session, actor: Actor, new: NewOutput) -> Asset:
    """Hold a path for a file about to be written."""
    asset = add_output(db, actor, new, AssetStatus.RESERVED)
    after = {
        "relative_path": new.relative_path,
        "version_number": new.version,
        "path_template": new.path_template.key if new.path_template else None,
    }
    audit.record(db, actor, "asset.reserve", asset, audit.Change(after=after))
    return asset


def add_output(db: Session, actor: Actor, new: NewOutput, status: AssetStatus) -> Asset:
    """A tool's asset with its file, `reserved` or already `written`; 409 if the path is taken."""
    if new.asset_type is None:
        raise AppError(422, "not_for_files", "That path template names folders only, not files.")
    _ensure_path_free(db, new)
    filename = new.relative_path.rpartition("/")[2]
    stem, dot, extension = filename.rpartition(".")
    now = utcnow()
    asset = Asset(
        project=new.project,
        asset_type=new.asset_type,
        name=stem or filename,
        status=status,
        version_number=new.version,
        path_template=new.path_template,
        folder=new.folder,
        tool=new.tool,
        created_by_user_id=actor.user_id,
        created_by_api_key_id=actor.api_key_id,
        workstation_id=actor.workstation_id,
        reserved_at=now if status is AssetStatus.RESERVED else None,
        written_at=now if status is AssetStatus.WRITTEN else None,
    )
    file = AssetFile(
        asset=asset,
        project_id=new.project.id,
        asset_type_id=new.asset_type.id,
        role=FileRole.ESSENCE,
        filename=filename,
        extension=extension.lower() if dot else "",
        relative_path=new.relative_path if new.in_project else None,
        storage_root=new.storage_root,
        path=new.root_relative_path,
    )
    db.add_all([asset, file])
    db.flush()
    db.refresh(asset, ["output"])
    return asset


def output_file(asset: Asset) -> AssetFile:
    """The file of a tool's asset."""
    if asset.output is None:
        raise AppError(422, "not_an_output", "That asset is from a card, not made by a tool.")
    return asset.output


def output_at(db: Session, project: Project, root: StorageRoot, path: str) -> Asset | None:
    """The project's tool asset already at this path on this storage root, if any."""
    return db.scalar(
        select(Asset)
        .join(AssetFile, AssetFile.asset_id == Asset.id)
        .where(
            AssetFile.project_id == project.id,
            AssetFile.storage_root_id == root.id,
            AssetFile.path == path,
            AssetFile.offload_id.is_(None),
        )
    )


def _ensure_path_free(db: Session, new: NewOutput) -> None:
    taken = output_at(db, new.project, new.storage_root, new.root_relative_path) is not None
    if not taken and new.in_project:  # an offload may plan a file there
        planned = select(AssetFile.id).where(
            AssetFile.project_id == new.project.id, AssetFile.relative_path == new.relative_path
        )
        taken = db.scalar(planned) is not None
    if taken:
        raise AppError(
            409, "asset_path_taken", f"{new.relative_path} is already registered in this project."
        )
