"""Trying a workflow on a list of files, for its admin page (dev-docs/03)."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import AssetFile, Offload, PlanAction, Project, Workflow
from wah_server.models.config_bodies import WorkflowBody
from wah_server.models.config_bodies.workflows import CopyRow, TagRow
from wah_server.services.clip_grouping import group_files
from wah_server.services.copy_plan import build_plan
from wah_server.services.file_types import load_file_types
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.plan_conflicts import targets_of
from wah_server.services.plan_model import Plan, PlanInputs, PlannedFile
from wah_server.services.plan_requirements import describe_unplaced
from wah_server.services.plan_summary import ACTIONS

SAMPLE_ROLL = "A001"
SAMPLE_USER = "editor"


@dataclass(frozen=True)
class CheckedFile:
    path: str
    action: PlanAction
    asset_type: str | None
    tag_row: int | None  # its number in the workflow's tag step, from 1
    copy_row: int | None  # the same in its copy step
    targets: list[str]  # `<location>/<path>`


@dataclass(frozen=True)
class WorkflowCheck:
    files: list[CheckedFile]
    missing: list[str]  # folder values the files need, e.g. `session`
    unplaced: list[str]  # tags no copy row gives a path


def check_pasted(
    db: Session, workflow: Workflow, project: Project, paths: Iterable[str]
) -> WorkflowCheck:
    """What the workflow does with these paths, on the project's first camera and day."""
    camera = next(iter(CAMERAS.entries(project)), None)
    day = next(iter(DAYS.entries(project)), None)
    return _check(db, workflow, project, PlanInputs(SAMPLE_ROLL, camera, day, SAMPLE_USER), paths)


def check_offload(db: Session, workflow: Workflow, offload: Offload) -> WorkflowCheck:
    """What the workflow would do with a registered offload's files. Its tags are ignored."""
    paths = db.scalars(
        select(AssetFile.card_relative_path).where(
            AssetFile.offload_id == offload.id,
            AssetFile.attempt == offload.attempt,
            AssetFile.card_relative_path.is_not(None),
        )
    )
    inputs = PlanInputs(offload.name, offload.camera, offload.day, SAMPLE_USER)
    return _check(db, workflow, offload.project, inputs, [str(p) for p in paths])


def recent_offloads(db: Session) -> list[Offload]:
    """Registered offloads to try a workflow on, newest first."""
    registered = select(Offload).where(Offload.committed_at.is_not(None))
    return list(db.scalars(registered.order_by(Offload.id.desc()).limit(50)))


def _check(
    db: Session,
    workflow: Workflow,
    project: Project,
    card: PlanInputs,
    paths: Iterable[str],
) -> WorkflowCheck:
    body = cast(WorkflowBody, workflow.data)
    grouping = group_files(paths, load_file_types(db))
    plan = build_plan(db, project, replace(card, workflows={workflow.uuid: body}), grouping)
    return WorkflowCheck(
        _files(plan, body), sorted(plan.missing), [u.asset_type for u in describe_unplaced(plan)]
    )


def _files(plan: Plan, workflow: WorkflowBody) -> list[CheckedFile]:
    checked = [
        CheckedFile(
            path=file.path,
            action=ACTIONS[file.decision.state],
            asset_type=file.asset_type.key if file.asset_type else None,
            tag_row=_number(workflow.tag_rows, file.decision.tag_row),
            copy_row=_number(workflow.copy_rows, _copy_row(file)),
            targets=[shown for _, shown in targets_of(file)],
        )
        for file in plan.files()
    ]
    return sorted(checked, key=lambda file: file.path)


def _copy_row(file: PlannedFile) -> CopyRow | None:
    return next((take.copy_row for take in file.decision.takes), None)


def _number(rows: Sequence[TagRow | CopyRow], row: TagRow | CopyRow | None) -> int | None:
    return next((n for n, r in enumerate(rows, start=1) if r is row), None)
