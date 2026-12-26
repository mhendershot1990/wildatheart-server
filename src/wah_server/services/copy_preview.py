"""Previewing a copy plan without saving it: what goes where, and what's still missing.

The launcher calls this before creating or committing an offload, shows the missing values,
lets the user fill them in and asks again. A small card's manifest can come inline; a big
one is uploaded once as a registering offload's manifest pages and previewed from there.
"""

from collections import Counter
from dataclasses import replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.errors import AppError
from wah_server.models import Offload, OffloadStatus, Project
from wah_server.schemas.copy_preview import PlanPreview, PlanPreviewRequest
from wah_server.services.clip_grouping import group_files
from wah_server.services.common import get_by_uuid
from wah_server.services.copy_plan import PlanInputs, build_plan
from wah_server.services.file_types import load_file_types
from wah_server.services.offload_commit import offload_inputs
from wah_server.services.offload_templates import usable_template
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.plan_exclusions import ensure_known
from wah_server.services.plan_requirements import describe_choices, describe_missing
from wah_server.services.plan_summary import (
    conflicting_targets,
    folder_summary,
    tag_summary,
    untagged_paths,
)
from wah_server.services.plan_tags import ensure_known_paths, ensure_usable
from wah_server.services.project_variables import username
from wah_server.services.staged_manifest import read_manifest


def preview_plan(
    db: Session, principal: Principal, project_uuid: str, data: PlanPreviewRequest
) -> PlanPreview:
    """The plan a manifest would get with these values, and the values it still needs."""
    project = get_by_uuid(db, Project, project_uuid)
    offload = _registering_offload(db, project, data.offload)
    sizes = _manifest_sizes(db, offload, data)
    user = username(db, principal)
    base = offload_inputs(offload, user) if offload else PlanInputs(None, None, None, user)
    inputs = _inputs(db, project, base, data)
    ensure_known(inputs.excluded, sizes)
    ensure_known_paths(inputs.tags, sizes)
    ensure_usable(db, project, inputs.layout, inputs.tags)
    grouping = group_files(sizes, load_file_types(db), mixed=inputs.mixed)
    plan = build_plan(db, project, inputs, grouping)
    missing = describe_missing(db, project, plan.missing)
    offload_id = _offload_id(db, project, offload, inputs.roll_name)
    conflicts = conflicting_targets(db, project.id, offload_id, plan)
    untagged = untagged_paths(plan)
    folders_needed = describe_choices(plan)
    return PlanPreview(
        layout=inputs.layout,
        roll_name=inputs.roll_name,
        card_format=grouping.card_format,
        clip_count=sum(clip.is_clip for clip in grouping.clips),
        file_count=len(sizes),
        bytes=sum(sizes.values()),
        files_by_plan_state=dict(Counter(f.decision.state for f in plan.files())),
        folders=folder_summary(plan, sizes),
        tags=tag_summary(plan, sizes),
        untagged=untagged,
        folders_needed=folders_needed,
        missing_variables=missing,
        conflicts=conflicts,
        ready=not (missing or conflicts or untagged or folders_needed),
    )


def _registering_offload(db: Session, project: Project, uuid: str | None) -> Offload | None:
    if uuid is None:
        return None
    offload = get_by_uuid(db, Offload, uuid)
    if offload.project_id != project.id:
        raise AppError(422, "wrong_project", "That offload belongs to another project.")
    if offload.status is not OffloadStatus.REGISTERING:
        raise AppError(409, "offload_already_committed", "This offload's manifest is complete.")
    return offload


def _manifest_sizes(
    db: Session, offload: Offload | None, data: PlanPreviewRequest
) -> dict[str, int]:
    if offload is None:
        return {line.path: line.size for line in data.lines or []}
    return {path: line.size_bytes for path, line in read_manifest(db, offload).items()}


def _inputs(
    db: Session, project: Project, base: PlanInputs, data: PlanPreviewRequest
) -> PlanInputs:
    """The offload's own values (if any), with whatever the request proposes instead."""
    sent = data.model_fields_set
    changes = _template_changes(db, project, data)
    if "roll_name" in sent:
        changes["roll_name"] = data.roll_name
    if "camera_uuid" in sent:
        changes["camera"] = CAMERAS.in_project(db, project, data.camera_uuid)
    if "shoot_day_uuid" in sent:
        changes["day"] = DAYS.in_project(db, project, data.shoot_day_uuid)
    if "as_is_folder" in sent:
        changes["as_is_folder"] = data.as_is_folder
    if data.exclude is not None:
        changes["excluded"] = frozenset(data.exclude)
    if data.tags is not None:
        changes["tags"] = data.tags
    return replace(base, **changes)


def _template_changes(db: Session, project: Project, data: PlanPreviewRequest) -> dict[str, object]:
    """The picked template's rules and layout, unless another layout is sent."""
    changes: dict[str, object] = {}
    if "template" in data.model_fields_set:
        template = usable_template(db, project, data.template)
        changes["rules"] = tuple(template.rules) if template else ()
        if template:
            changes["layout"] = template.layout
    if data.layout is not None:
        changes["layout"] = data.layout
    return changes


def _offload_id(
    db: Session, project: Project, offload: Offload | None, roll_name: str | None
) -> int | None:
    """The card whose own files don't count as conflicts (a re-offload replaces them)."""
    if offload is not None:
        return offload.id
    if roll_name is None:
        return None
    known = select(Offload.id).where(Offload.project_id == project.id, Offload.name == roll_name)
    return db.scalar(known)
