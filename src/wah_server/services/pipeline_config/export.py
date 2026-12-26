"""Writing the current global pipeline config as a PipelineConfig (dev-docs/03)."""

from typing import Any

from sqlalchemy.orm import Session

from wah_server.models import AssetType, CopyRule, PathProfile, ProjectField, StorageRoot
from wah_server.models.assets import CARD_EXTRAS, OCF_SIDECAR
from wah_server.schemas.pipeline import FORMAT_VERSION, PipelineConfig, PipelineSettings
from wah_server.services import (
    asset_types,
    copy_rules,
    job_recipes,
    path_profiles,
    project_code,
    project_fields,
    render_presets,
    storage_roots,
)
from wah_server.services.pipeline_config.resolve import export_preset, export_recipe


def export_config(db: Session) -> PipelineConfig:
    """Every active type, root, field (with options), profile, rule, preset, recipe; settings."""
    return PipelineConfig(
        version=FORMAT_VERSION,
        asset_types=[
            _asset_type(t)
            for t in asset_types.list_asset_types(db)
            if t.key not in (CARD_EXTRAS, OCF_SIDECAR)
        ],
        storage_roots=[_root(r) for r in storage_roots.list_roots(db)],
        project_fields=[_field(f) for f in project_fields.list_fields(db)],
        path_profiles=[_profile(p) for p in path_profiles.list_global_profiles(db)],
        copy_rules=[_rule(r) for r in copy_rules.list_rules(db, None)],
        render_presets=[export_preset(p) for p in render_presets.list_presets(db)],
        job_recipes=[export_recipe(r) for r in job_recipes.list_recipes(db)],
        settings=_settings(db),
    )


def export_dict(db: Session) -> dict[str, Any]:
    """The export as plain data (enums as strings, unset optionals left out)."""
    return export_config(db).model_dump(mode="json", exclude_none=True)


def _settings(db: Session) -> PipelineSettings | None:
    template = project_code.code_template(db)
    return PipelineSettings(project_code_template=template) if template else None


def _asset_type(row: AssetType) -> Any:
    return {"key": row.key, "label": row.label, "description": row.description}


def _root(row: StorageRoot) -> Any:
    return {"key": row.key, "label": row.label, "description": row.description}


def _field(row: ProjectField) -> Any:
    options = [
        {
            "value": o.value,
            "label": o.label,
            "sort_order": o.sort_order,
            "attributes": dict(o.attributes),
            "group": o.group,
        }
        for o in row.options
        if o.archived_at is None
    ]
    return {
        "key": row.key,
        "label": row.label,
        "field_type": row.field_type,
        "required": row.required,
        "pattern": row.pattern,
        "sort_order": row.sort_order,
        "group_key": row.group_key,
        "group_label": row.group_label,
        "groups": [
            {"code": g.code, "label": g.label, "sort_order": g.sort_order}
            for g in row.groups
            if g.archived_at is None
        ],
        "options": options,
    }


def _profile(row: PathProfile) -> Any:
    return {
        "key": row.key,
        "label": row.label,
        "asset_type": row.asset_type_key,
        "folder_template": row.folder_template,
        "filename_template": row.filename_template,
        "version_padding": row.version_padding,
        "app": row.app,
        "storage_root": row.storage_root_key,
        "scope": row.scope,
        "create_on_project_start": row.create_on_project_start,
    }


def _rule(row: CopyRule) -> Any:
    return {
        "position": row.position,
        "name": row.name,
        "match_card_format": row.match_card_format,
        "match_glob": row.match_glob,
        "match_role": row.match_role,
        "action": row.action,
        "asset_type": row.asset_type_key,
        "path_profile": row.path_profile_key,
    }
