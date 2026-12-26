"""Importing a pipeline config file: idempotent by key, never deletes (dev-docs/03 Import).

Everything runs in one write transaction; each change writes its own audit row and the
import adds a summary row. A dry run makes the same changes and rolls them back, so its
report is exactly what a real import would do.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.engine import transaction
from wah_server.models import FieldType
from wah_server.schemas.pipeline import PipelineConfig, ProjectFieldConfig
from wah_server.services import audit, automatic_tags, project_code, project_root
from wah_server.services.pipeline_config import catalog, paths, resolve
from wah_server.services.pipeline_config.keyed import Section, archive_missing, sync


class _DryRunError(Exception):
    """Raised inside the transaction to roll a dry run back."""

    def __init__(self, changes: list[str]) -> None:
        super().__init__("dry run")
        self.changes = changes


@dataclass(frozen=True)
class _Run:
    db: Session
    actor: Actor
    archive: bool  # archive what the file leaves out

    def apply(self, section: Section, pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        synced = sync(self.db, self.actor, section, pairs)
        if self.archive:
            archive_missing(section, {key for key, _ in pairs})
        return synced


def run_import(actor: Actor, config: PipelineConfig, *, dry_run: bool, archive: bool) -> list[str]:
    """Apply the file in one transaction (rolled back for a dry run); the change report."""
    try:
        with transaction(write=True) as db:
            changes = apply_config(db, actor, config, archive=archive)
            if dry_run:
                raise _DryRunError(changes)
    except _DryRunError as rolled_back:
        return rolled_back.changes
    return changes


def apply_config(db: Session, actor: Actor, config: PipelineConfig, *, archive: bool) -> list[str]:
    """Sync every section in dependency order; returns one line per change."""
    run = _Run(db, actor, archive)
    changes = _keyed(run, catalog.asset_type_section(db, actor), config.asset_types)
    changes += _keyed(run, catalog.storage_root_section(db, actor), config.storage_roots)
    changes += _fields(run, config.project_fields)
    changes += _path_templates(run, config)
    changes += _keyed(run, paths.workflow_section(db, actor), config.workflows)
    changes += _keyed(run, resolve.preset_section(db, actor), config.render_presets)
    changes += _keyed(run, resolve.recipe_section(db, actor), config.job_recipes)
    changes += _code_template(run, config) + _automatic_tags(run, config)
    summary = {"changes": len(changes), "archive_missing": archive}
    ref = audit.EntityRef("pipeline_config")
    audit.record(db, actor, "pipeline.import", ref, audit.Change(after=summary))
    return changes


def _keyed(run: _Run, section: Section, items: list[Any]) -> list[str]:
    run.apply(section, [(item.key, item) for item in items])
    return section.changes


def _fields(run: _Run, items: list[ProjectFieldConfig]) -> list[str]:
    section = catalog.field_section(run.db, run.actor)
    catalog.check_field_types(section, items)
    synced = run.apply(section, [(item.key, item) for item in items])
    changes = section.changes
    for item in items:
        field = synced[item.key]
        if field.field_type is not FieldType.CHOICE:
            continue
        groups = catalog.group_section(run.db, run.actor, field)
        run.apply(groups, [(g.code, g) for g in item.groups])
        changes += groups.changes
        options = catalog.option_section(run.db, run.actor, field)
        run.apply(options, [(o.value, o) for o in item.options])
        changes += options.changes
    return changes


def _path_templates(run: _Run, config: PipelineConfig) -> list[str]:
    section = paths.path_template_section(run.db, run.actor)
    paths.check_path_template_types(section, config.path_templates)
    sync(run.db, run.actor, section, [(p.key, p) for p in config.path_templates])
    changes = _project_folder(run, config)
    # Archive last: the one that named project folders may now be free to go.
    if run.archive:
        archive_missing(section, {p.key for p in config.path_templates})
    return section.changes + changes


def _project_folder(run: _Run, config: PipelineConfig) -> list[str]:
    wanted = config.settings.project_folder if config.settings else None
    current = project_root.describe_project_folder(run.db).path_template
    if wanted is None or wanted == current:
        return []
    project_root.set_project_folder(run.db, run.actor, wanted, None)
    return [f"update app_setting project_folder: {current!r} → {wanted!r}"]


def _code_template(run: _Run, config: PipelineConfig) -> list[str]:
    wanted = config.settings.project_code_template if config.settings else None
    current = project_code.code_template(run.db)
    if wanted is None or wanted == current:
        return []
    project_code.set_code_template(run.db, run.actor, wanted, None)
    return [f"update app_setting project_code_template: {current!r} → {wanted!r}"]


def _automatic_tags(run: _Run, config: PipelineConfig) -> list[str]:
    wanted = config.settings.automatic_tags if config.settings else None
    if wanted is None or wanted == automatic_tags.describe_automatic_tags(run.db).rows:
        return []
    automatic_tags.set_automatic_tags(run.db, run.actor, wanted, None)
    return [f"update app_setting automatic_tags: {len(wanted)} rows"]
