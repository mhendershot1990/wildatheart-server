"""Render outputs: server-resolved paths, registered as assets (dev-docs/10).

The worker asks where to write each render; the path comes from the render step's path
template, resolved like any tool's (`path_resolve`: versions, storage roots, the worker's
own mounts). The asset is reserved then, with its source clip, and marked written when
the worker reports it. A written render of a
step with `link_as_proxy` is its clip's proxy.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    Asset,
    AssetStatus,
    JobItemRole,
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
from wah_server.services.output_files import NewOutput, output_at, output_file, reserve_output
from wah_server.services.path_resolve import Resolved, resolve_path
from wah_server.services.path_templates import effective_path_template
from wah_server.services.project_variables import day_values
from wah_server.services.shoot_columns import day_columns, shoot_columns


@dataclass(frozen=True)
class _Render:
    job: ResolveJob
    options: dict[str, Any]
    item: ResolveJobItem | None


def reserve_render(
    db: Session, principal: Principal, job: ResolveJob, request: OutputRequest
) -> OutputOut:
    """Allocate where one render goes and reserve it as an asset."""
    render = _render(db, job, request)
    wanted = ResolveRequest(
        path_template=render.options["path_template"],
        asset_type=render.options["asset_type"],
        variables=_variables(render, request.ext),
        tool=_tool(job),
    )
    resolved = resolve_path(db, principal, job.project.uuid, wanted)
    asset, absolute = _asset(db, principal, render, resolved, request.ext)
    _describe(db, asset, render)
    file = output_file(asset)
    file.asset_type = asset.asset_type
    db.flush()
    return OutputOut(
        asset_uuid=asset.uuid,
        storage_root=file.storage_root_key or "",
        relative_path=file.relative_path or file.path or "",
        root_relative_path=file.path or "",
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
    """Mark reported outputs written (or failed); note which proxies Resolve linked."""
    for done in outputs:
        options = _step_options(job, done.step)
        asset = get_by_uuid(db, Asset, done.asset)
        _ensure_from_job(job, asset)
        _mark(db, principal, asset, done)
        if not done.failed and item is not None and options.get("link_as_proxy"):
            asset.linked_in_resolve_at = utcnow() if done.linked_in_resolve else None


def _ensure_from_job(job: ResolveJob, asset: Asset) -> None:
    """Only outputs reserved for this job or its clips (POST …/outputs) can be reported."""
    clip_ids = {item.asset_id for item in job.items}
    if asset.resolve_job_id != job.id and asset.source_asset_id not in clip_ids:
        raise AppError(422, "not_a_job_output", "That asset wasn't reserved for this job.")


def _describe(db: Session, asset: Asset, render: _Render) -> None:
    """What it was made from, and by what. A render of several clips only names its job."""
    job, item = render.job, render.item
    asset.asset_type = get_active_type(db, render.options["asset_type"])
    asset.resolve_job_id = job.id
    asset.render_preset_id = get_by_uuid(db, RenderPreset, render.options["preset_uuid"]).id
    asset.source_asset_id = item.asset_id if item else None
    asset.is_proxy = bool(render.options["link_as_proxy"])
    columns = shoot_columns(item.asset) if item else day_columns(job.day)
    for name, value in columns.items():
        setattr(asset, name, value)


def _mark(db: Session, principal: Principal, asset: Asset, done: OutputDone) -> None:
    """reserved → written | failed; a re-rendered (already written) file stays written."""
    file = output_file(asset)
    before = {"status": asset.status.value, "size_bytes": file.size_bytes}
    if done.failed:
        if asset.status is AssetStatus.RESERVED:
            asset.status = AssetStatus.FAILED
    elif asset.status in {AssetStatus.RESERVED, AssetStatus.WRITTEN}:
        asset.status = AssetStatus.WRITTEN
        file.size_bytes = done.size_bytes
        file.checksum_algo, file.checksum = done.checksum_algo, done.checksum
        asset.written_at = utcnow()
    else:
        raise AppError(409, "illegal_transition", f"The asset is {asset.status.value}.")
    db.flush()
    after = {"status": asset.status.value, "size_bytes": file.size_bytes}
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
    values: dict[str, str | int] = {**day_values(render.job.day), "ext": ext}
    values["preset"] = render.options["preset"]
    timeline = _timeline_name(render.job)
    if timeline is not None:
        values["timeline"] = timeline
    if render.item is not None:
        clip = render.item.asset
        values |= {"clip": clip.name, "roll": clip.roll_name}
        if clip.camera_label is not None:
            values["camera"] = clip.camera_label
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
) -> tuple[Asset, str]:
    """path_resolve's reservation (versioned path templates), else an asset at the resolved path.
    Re-rendering to the same unversioned path reuses its asset."""
    if resolved.asset_uuid is not None:
        return get_by_uuid(db, Asset, resolved.asset_uuid), resolved.absolute_path or ""
    where = _unversioned(render, resolved, ext)
    path_template = effective_path_template(db, render.job.project, resolved.path_template)
    root = path_template.storage_root
    asset = output_at(db, render.job.project, root, where.root_relative)
    if asset is None:
        new = NewOutput(
            project=render.job.project,
            asset_type=get_active_type(db, render.options["asset_type"]),
            storage_root=root,
            relative_path=where.relative,
            root_relative_path=where.root_relative,
            folder=resolved.folder,
            path_template=path_template,
            tool=_tool(render.job),
        )
        asset = reserve_output(db, principal.actor, new)
    return asset, where.absolute


def _unversioned(render: _Render, resolved: Resolved, ext: str) -> _Where:
    """A path template without a file name gives a folder: name the file after the clip
    (per-clip renders) or the day's timeline."""
    absolute = resolved.absolute_path or ""
    if resolved.relative_path != resolved.folder:
        return _Where(resolved.relative_path, resolved.root_relative_path, absolute)
    if render.item is not None:
        stem = render.item.asset.name
    else:
        stem = _timeline_name(render.job) or f"day{render.job.project_day:02}"
    name = f"{stem}.{ext}"
    on_root = f"{resolved.root_relative_path}/{name}"
    return _Where(
        render.job.project.relative(resolved.storage_root, on_root),
        on_root,
        f"{absolute}/{name}",
    )


def _tool(job: ResolveJob) -> str:
    return f"resolve {job.resolve_version or ''}".strip()[:100]
