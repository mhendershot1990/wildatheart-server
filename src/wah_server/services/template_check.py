"""Trying an offload template on a list of files, for its admin page (dev-docs/03)."""

from collections.abc import Iterable
from dataclasses import dataclass, replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import AssetFile, Offload, OffloadTemplate, PlanAction, Project
from wah_server.services.clip_grouping import group_files
from wah_server.services.copy_plan import Plan, PlanInputs, build_plan
from wah_server.services.file_types import load_file_types
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.plan_summary import ACTIONS

SAMPLE_ROLL = "A001"
SAMPLE_USER = "editor"


@dataclass(frozen=True)
class CheckedFile:
    path: str
    action: PlanAction
    asset_type: str | None
    rule: int | None  # its number in the template, from 1
    target: str | None


@dataclass(frozen=True)
class TemplateCheck:
    files: list[CheckedFile]
    missing: list[str]  # folder values the files need, e.g. `session`
    folder_needed: list[str]  # asset types without one clear folder


def check_pasted(
    db: Session, template: OffloadTemplate, project: Project, paths: Iterable[str]
) -> TemplateCheck:
    """What the template does with these paths, on the project's first camera and day."""
    camera = next(iter(CAMERAS.entries(project)), None)
    day = next(iter(DAYS.entries(project)), None)
    return _check(db, template, project, PlanInputs(SAMPLE_ROLL, camera, day, SAMPLE_USER), paths)


def check_offload(db: Session, template: OffloadTemplate, offload: Offload) -> TemplateCheck:
    """What the template would do with a registered offload's files. Its tags are ignored."""
    paths = db.scalars(
        select(AssetFile.card_relative_path).where(
            AssetFile.offload_id == offload.id,
            AssetFile.attempt == offload.attempt,
            AssetFile.card_relative_path.is_not(None),
        )
    )
    inputs = PlanInputs(offload.name, offload.camera, offload.day, SAMPLE_USER)
    return _check(db, template, offload.project, inputs, [str(p) for p in paths])


def recent_offloads(db: Session) -> list[Offload]:
    """Registered offloads to try a template on, newest first."""
    registered = select(Offload).where(Offload.committed_at.is_not(None))
    return list(db.scalars(registered.order_by(Offload.id.desc()).limit(50)))


def _check(
    db: Session,
    template: OffloadTemplate,
    project: Project,
    card: PlanInputs,
    paths: Iterable[str],
) -> TemplateCheck:
    rules = tuple(template.rules)
    inputs = replace(card, layout=template.layout, rules=rules)
    grouping = group_files(paths, load_file_types(db), mixed=inputs.mixed)
    plan = build_plan(db, project, inputs, grouping)
    return TemplateCheck(_files(plan, inputs), sorted(plan.missing), sorted(plan.folder_choices))


def _files(plan: Plan, inputs: PlanInputs) -> list[CheckedFile]:
    checked = [
        CheckedFile(
            path=file.path,
            action=ACTIONS[file.decision.state],
            asset_type=file.asset_type.key if file.asset_type else None,
            rule=inputs.rules.index(file.decision.rule) + 1 if file.decision.rule else None,
            target=file.target,
        )
        for file in plan.files()
    ]
    return sorted(checked, key=lambda file: file.path)
