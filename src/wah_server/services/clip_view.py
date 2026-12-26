"""A clip with its files and proxies, paths resolved for the calling workstation (dev-docs/04
Clips): what the Resolve plugin imports and links."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import (
    Asset,
    AssetFile,
    AssetStatus,
    RenderPreset,
    StorageRoot,
)
from wah_server.schemas.clips import ClipDetail, ClipFileOut, ClipOut, ClipProxyOut
from wah_server.services.output_files import output_file
from wah_server.services.resolve_job_view import project_folder
from wah_server.services.verified_copies import copy_counts
from wah_server.services.workstation_mounts import mount_path


def clip_detail(db: Session, clip: Asset, workstation_id: int | None) -> ClipDetail:
    """The clip, its card files and its proxies; absolute paths on `workstation_id`."""
    return ClipDetail(
        **ClipOut.model_validate(clip).model_dump(),
        metadata_json=clip.metadata_json,
        files=_files(db, clip, workstation_id),
        proxies=_proxies(db, clip, workstation_id),
    )


def _files(db: Session, clip: Asset, workstation_id: int | None) -> list[ClipFileOut]:
    on_card = (AssetFile.asset_id == clip.id) & AssetFile.source_file_id.is_(None)
    rows = list(db.scalars(select(AssetFile).where(on_card).order_by(AssetFile.id)))
    folder = project_folder(db, clip.project, workstation_id)
    copies = copy_counts(db, [f.id for f in rows])
    return [
        ClipFileOut.model_validate(file).model_copy(
            update={
                "absolute_path": _under(folder, file.relative_path),
                "verified_copies": copies.get(file.id, 0),
            }
        )
        for file in rows
    ]


def _proxies(db: Session, clip: Asset, workstation_id: int | None) -> list[ClipProxyOut]:
    """The newest written render of each preset that makes proxies."""
    renders = db.scalars(
        select(Asset)
        .where(Asset.source_asset_id == clip.id, Asset.status == AssetStatus.WRITTEN)
        .where(Asset.render_preset.has(RenderPreset.body["link_as_proxy"].as_boolean()))
        .order_by(Asset.id)
    )
    newest = {render.render_preset_id: render for render in renders}
    return [
        _proxy(db, r, r.render_preset, workstation_id) for r in newest.values() if r.render_preset
    ]


def _proxy(
    db: Session, asset: Asset, preset: RenderPreset, workstation_id: int | None
) -> ClipProxyOut:
    file = output_file(asset)
    root, on_root = file.storage_root, file.path or ""
    return ClipProxyOut(
        render_preset=preset.uuid,
        render_preset_key=preset.key,
        render_preset_label=preset.label,
        asset_uuid=asset.uuid,
        status=asset.status,
        storage_root=file.storage_root_key or "",
        relative_path=file.relative_path or "",
        root_relative_path=on_root,
        absolute_path=_on_root(db, root, on_root, workstation_id) if root else None,
        size_bytes=file.size_bytes,
        linked_in_resolve_at=asset.linked_in_resolve_at,
    )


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
