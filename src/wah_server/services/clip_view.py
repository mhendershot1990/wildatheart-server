"""A clip with its files and proxies, paths resolved for the calling workstation (dev-docs/04
Clips): what the Resolve plugin imports and links."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.models import (
    Clip,
    FileCopy,
    MediaFile,
    OffloadDestination,
    Project,
    Proxy,
    StorageRoot,
)
from wah_server.schemas.clips import ClipDetail, ClipFileOut, ClipOut, ClipProxyOut
from wah_server.services.resolve_job_view import project_folder
from wah_server.services.workstation_mounts import mount_path


def clip_detail(db: Session, clip: Clip, workstation_id: int | None) -> ClipDetail:
    """The clip, its card files and its proxies; absolute paths on `workstation_id`."""
    return ClipDetail(
        **ClipOut.model_validate(clip).model_dump(),
        metadata_json=clip.metadata_json,
        files=_files(db, clip, workstation_id),
        proxies=_proxies(db, clip, workstation_id),
    )


def _files(db: Session, clip: Clip, workstation_id: int | None) -> list[ClipFileOut]:
    rows = list(
        db.scalars(select(MediaFile).where(MediaFile.clip_id == clip.id).order_by(MediaFile.id))
    )
    folder = project_folder(db, db.get_one(Project, clip.project_id), workstation_id)
    copies = _verified_copies(db, rows)
    return [
        ClipFileOut.model_validate(media).model_copy(
            update={
                "absolute_path": _under(folder, media.relative_path),
                "verified_copies": copies.get(media.id, 0),
            }
        )
        for media in rows
    ]


def _proxies(db: Session, clip: Clip, workstation_id: int | None) -> list[ClipProxyOut]:
    stmt = select(Proxy).where(Proxy.clip_id == clip.id).order_by(Proxy.id)
    return [_proxy(db, proxy, workstation_id) for proxy in db.scalars(stmt)]


def _proxy(db: Session, proxy: Proxy, workstation_id: int | None) -> ClipProxyOut:
    asset, preset = proxy.project_asset, proxy.render_preset
    return ClipProxyOut(
        render_preset=preset.uuid,
        render_preset_key=preset.key,
        render_preset_label=preset.label,
        asset_uuid=asset.uuid,
        status=asset.status,
        storage_root=asset.storage_root.key,
        relative_path=asset.relative_path,
        root_relative_path=asset.root_relative_path,
        absolute_path=_on_root(db, asset.storage_root, asset.root_relative_path, workstation_id),
        size_bytes=asset.size_bytes,
        linked_in_resolve_at=proxy.linked_in_resolve_at,
    )


def _verified_copies(db: Session, files: list[MediaFile]) -> dict[int, int]:
    """Distinct destination labels whose copy matches the source checksum, per file."""
    stmt = (
        select(FileCopy.media_file_id, func.count(func.distinct(OffloadDestination.label)))
        .join(OffloadDestination, FileCopy.offload_destination_id == OffloadDestination.id)
        .join(MediaFile, FileCopy.media_file_id == MediaFile.id)
        .where(FileCopy.media_file_id.in_([f.id for f in files]))
        .where(FileCopy.checksum == MediaFile.checksum)
        .group_by(FileCopy.media_file_id)
    )
    return {file_id: count for file_id, count in db.execute(stmt)}


def _on_root(
    db: Session, root: StorageRoot, on_root: str, workstation_id: int | None
) -> str | None:
    if workstation_id is None:
        return None
    mount = mount_path(db, workstation_id, root)
    return None if mount is None else f"{mount.rstrip('/')}/{on_root}"


def _under(folder: str | None, relative: str | None) -> str | None:
    if folder is None or relative is None:
        return None
    return f"{folder}/{relative}"
