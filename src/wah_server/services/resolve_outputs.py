"""Render outputs: server-resolved paths, registered as project assets (dev-docs/10).

The worker asks where to write each render; the path comes from the render preset's path
profile, resolved like any tool's (`path_resolve`: versions, storage roots, the worker's
own mounts). The asset is reserved then, with its source clips, and marked written when
the worker reports it. A preset with `link_as_proxy` also records the clip's proxy.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    AssetStatus,
    JobItemRole,
    ProjectAsset,
    ProjectAssetSource,
    Proxy,
    RenderPreset,
    ResolveJob,
    ResolveJobItem,
    StepType,
)
from wah_server.schemas.assets import ResolveRequest
from wah_server.schemas.resolve_worker import OutputDone, OutputOut, OutputRequest
from wah_server.services import audit
from wah_server.services.asset_types import get_active_type
from wah_server.services.common import get_by_uuid
from wah_server.services.path_profiles import effective_profile
from wah_server.services.path_resolve import Resolved, resolve_path
from wah_server.services.project_variables import day_values


@dataclass(frozen=True)
class _Render:
    job: ResolveJob
    options: dict[str, Any]
    item: ResolveJobItem | None


def reserve_output(
    db: Session, principal: Principal, job: ResolveJob, request: OutputRequest
) -> OutputOut:
    """Allocate where one render goes and reserve it as a project asset with its sources."""
    render = _render(db, job, request)
    wanted = ResolveRequest(
        profile=render.options["path_profile"],
        variables=_variables(render, request.ext),
        tool=_tool(job),
    )
    resolved = resolve_path(db, principal, job.project.uuid, wanted)
    asset, absolute = _asset(db, principal, render, resolved, request.ext)
    asset.asset_type = get_active_type(db, render.options["asset_type"])
    for clip_id in _source_clip_ids(render):
        _link_source(db, asset, clip_id)
    db.flush()
    return OutputOut(
        asset_uuid=asset.uuid,
        storage_root=asset.storage_root.key,
        relative_path=asset.relative_path,
        root_relative_path=asset.root_relative_path,
        absolute_path=absolute,
        version_number=asset.version_number,
    )


def finish_outputs(
    db: Session,
    principal: Principal,
    job: ResolveJob,
    outputs: list[OutputDone],
    item: ResolveJobItem | None,
) -> None:
    """Mark reported outputs written (or failed); record proxies for link_as_proxy presets."""
    for done in outputs:
        options = _step_options(job, done.step)
        asset = get_by_uuid(db, ProjectAsset, done.asset)
        _ensure_from_job(db, job, asset)
        _mark(db, principal, asset, done)
        if not done.failed and item is not None and options.get("link_as_proxy"):
            _upsert_proxy(db, item, asset, options, linked=done.linked_in_resolve)


def _ensure_from_job(db: Session, job: ResolveJob, asset: ProjectAsset) -> None:
    """Only outputs reserved for this job's clips (POST …/outputs) can be reported."""
    clip_ids = [item.clip_id for item in job.items]
    source = select(ProjectAssetSource.id).where(
        ProjectAssetSource.project_asset_id == asset.id, ProjectAssetSource.clip_id.in_(clip_ids)
    )
    if asset.project_id != job.project_id or db.scalar(source.limit(1)) is None:
        raise AppError(422, "not_a_job_output", "That asset wasn't reserved for this job.")


def _mark(db: Session, principal: Principal, asset: ProjectAsset, done: OutputDone) -> None:
    """reserved → written | failed; a re-rendered (already written) file stays written."""
    before = {"status": asset.status.value, "size_bytes": asset.size_bytes}
    if done.failed:
        if asset.status is AssetStatus.RESERVED:
            asset.status = AssetStatus.FAILED
    elif asset.status in {AssetStatus.RESERVED, AssetStatus.WRITTEN}:
        asset.status = AssetStatus.WRITTEN
        asset.size_bytes = done.size_bytes
        asset.checksum_algo, asset.checksum = done.checksum_algo, done.checksum
        asset.written_at = utcnow()
    else:
        raise AppError(409, "illegal_transition", f"The asset is {asset.status.value}.")
    db.flush()
    after = {"status": asset.status.value, "size_bytes": asset.size_bytes}
    audit.record(
        db, principal.actor, f"asset.{asset.status.value}", asset, audit.Change(before, after)
    )


def _render(db: Session, job: ResolveJob, request: OutputRequest) -> _Render:
    options = _step_options(job, request.step)
    per_clip = options.get("per", "clip") == "clip"
    if per_clip != (request.item is not None):
        raise AppError(
            422, "validation_failed", "Per-clip renders name their item; timeline renders don't."
        )
    if request.item is None:
        return _Render(job, options, None)
    item = db.scalar(
        select(ResolveJobItem).where(
            ResolveJobItem.uuid == request.item, ResolveJobItem.job_id == job.id
        )
    )
    if item is None or item.role is not JobItemRole.VIDEO:
        raise AppError(404, "not_found", "No such video item in this job.")
    return _Render(job, options, item)


def _step_options(job: ResolveJob, index: int) -> dict[str, Any]:
    if not 0 <= index < len(job.steps) or job.steps[index]["type"] != StepType.RENDER:
        raise AppError(422, "not_a_render_step", f"Step {index} isn't a render step.")
    return job.steps[index]["options"]


def _variables(render: _Render, ext: str) -> dict[str, str | int]:
    """What a render path may use: the day, the clip's camera/roll/clip, preset, timeline."""
    values: dict[str, str | int] = {**day_values(render.job.shoot_day), "ext": ext}
    values["preset"] = render.options["preset"]
    timeline = _timeline_name(render.job)
    if timeline is not None:
        values["timeline"] = timeline
    if render.item is not None:
        clip = render.item.clip
        values |= {"clip": clip.clip_name, "roll": clip.roll.name}
        if clip.roll.camera is not None:
            values["camera"] = clip.roll.camera.label
    return values


def _timeline_name(job: ResolveJob) -> str | None:
    step = next((s for s in job.steps if s["type"] == StepType.BUILD_TIMELINE), None)
    return None if step is None else step["options"]["name"]


@dataclass(frozen=True)
class _Where:
    relative: str
    root_relative: str
    absolute: str


def _asset(
    db: Session, principal: Principal, render: _Render, resolved: Resolved, ext: str
) -> tuple[ProjectAsset, str]:
    """path_resolve's reservation (versioned profiles), else an asset at the resolved path.
    Re-rendering to the same unversioned path reuses its asset."""
    if resolved.asset_uuid is not None:
        return get_by_uuid(db, ProjectAsset, resolved.asset_uuid), resolved.absolute_path or ""
    where = _unversioned(render, resolved, ext)
    existing = db.scalar(
        select(ProjectAsset).where(
            ProjectAsset.project_id == render.job.project_id,
            ProjectAsset.relative_path == where.relative,
        )
    )
    if existing is not None:
        return existing, where.absolute
    return _new_asset(db, principal, render, resolved, where), where.absolute


def _unversioned(render: _Render, resolved: Resolved, ext: str) -> _Where:
    """A profile without a file name template gives a folder: name the file after the clip
    (per-clip renders) or the day's timeline."""
    absolute = resolved.absolute_path or ""
    if resolved.relative_path != resolved.folder:
        return _Where(resolved.relative_path, resolved.root_relative_path, absolute)
    if render.item is not None:
        stem = render.item.clip.clip_name
    else:
        stem = _timeline_name(render.job) or f"day{render.job.shoot_day.day_number:02}"
    name = f"{stem}.{ext}"
    return _Where(
        f"{resolved.relative_path}/{name}",
        f"{resolved.root_relative_path}/{name}",
        f"{absolute}/{name}",
    )


def _new_asset(
    db: Session, principal: Principal, render: _Render, resolved: Resolved, where: _Where
) -> ProjectAsset:
    profile = effective_profile(db, render.job.project, resolved.profile)
    actor = principal.actor
    asset = ProjectAsset(
        project=render.job.project,
        asset_type=get_active_type(db, render.options["asset_type"]),
        path_profile=profile,
        relative_path=where.relative,
        folder=resolved.folder,
        storage_root=profile.storage_root,
        root_relative_path=where.root_relative,
        status=AssetStatus.RESERVED,
        created_by_user_id=actor.user_id,
        created_by_api_key_id=actor.api_key_id,
        workstation_id=actor.workstation_id,
        tool=_tool(render.job),
        reserved_at=utcnow(),
    )
    db.add(asset)
    db.flush()
    after = {"relative_path": where.relative, "profile": profile.key}
    audit.record(db, actor, "asset.reserve", asset, audit.Change(after=after))
    return asset


def _source_clip_ids(render: _Render) -> list[int]:
    if render.item is not None:
        return [render.item.clip_id]
    return [i.clip_id for i in render.job.items if i.role is JobItemRole.VIDEO]


def _link_source(db: Session, asset: ProjectAsset, clip_id: int) -> None:
    known = select(ProjectAssetSource.id).where(
        ProjectAssetSource.project_asset_id == asset.id, ProjectAssetSource.clip_id == clip_id
    )
    if db.scalar(known) is None:
        db.add(ProjectAssetSource(project_asset_id=asset.id, clip_id=clip_id))


def _upsert_proxy(
    db: Session, item: ResolveJobItem, asset: ProjectAsset, options: dict[str, Any], *, linked: bool
) -> None:
    preset = get_by_uuid(db, RenderPreset, options["preset_uuid"])
    proxy = db.scalar(
        select(Proxy).where(Proxy.clip_id == item.clip_id, Proxy.render_preset_id == preset.id)
    )
    if proxy is None:
        proxy = Proxy(clip_id=item.clip_id, render_preset_id=preset.id, project_asset_id=asset.id)
        db.add(proxy)
    proxy.project_asset_id = asset.id
    proxy.job_item_id = item.id
    proxy.linked_in_resolve_at = utcnow() if linked else None


def _tool(job: ResolveJob) -> str:
    return f"resolve {job.resolve_version or ''}".strip()[:100]
