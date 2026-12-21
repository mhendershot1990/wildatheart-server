"""The pipeline config file: asset types, storage roots, project fields, global path
profiles, global copy rules, render presets, job recipes and settings (dev-docs/04 Pipeline config
import/export).

Items reuse the API's create models, so a file is validated exactly like API calls.
"""

from pydantic import BaseModel, Field, model_validator

from wah_server.schemas.assets import AssetTypeCreate, PathProfileCreate
from wah_server.schemas.copy_rules import CopyRuleCreate
from wah_server.schemas.project_fields import GroupCreate, OptionCreate, ProjectFieldCreate
from wah_server.schemas.resolve_config import PresetCreate, RecipeCreate
from wah_server.schemas.storage import StorageRootCreate
from wah_server.schemas.users import Strict

FORMAT_VERSION = 1


class ProjectFieldConfig(ProjectFieldCreate):
    groups: list[GroupCreate] = Field(default_factory=list)
    options: list[OptionCreate] = Field(default_factory=list)


class PipelineSettings(Strict):
    """Studio-wide settings; one left out (or null) is left as it is."""

    project_code_template: str | None = Field(default=None, max_length=200)


class PipelineConfig(Strict):
    """Each section is keyed: asset types, roots, fields and profiles by `key`, options by
    `value`, copy rules by `position`, presets and recipes by `key`."""

    version: int = Field(default=FORMAT_VERSION, ge=1, le=FORMAT_VERSION)
    asset_types: list[AssetTypeCreate] = Field(default_factory=list)
    storage_roots: list[StorageRootCreate] = Field(default_factory=list)
    project_fields: list[ProjectFieldConfig] = Field(default_factory=list)
    path_profiles: list[PathProfileCreate] = Field(default_factory=list)
    copy_rules: list[CopyRuleCreate] = Field(default_factory=list)
    render_presets: list[PresetCreate] = Field(default_factory=list)
    job_recipes: list[RecipeCreate] = Field(default_factory=list)
    settings: PipelineSettings | None = None

    @model_validator(mode="after")
    def _keys_are_unique(self) -> PipelineConfig:
        sections = {
            "asset_types": [i.key for i in self.asset_types],
            "storage_roots": [i.key for i in self.storage_roots],
            "project_fields": [i.key for i in self.project_fields],
            "path_profiles": [i.key for i in self.path_profiles],
            "copy_rules": [str(i.position) for i in self.copy_rules],
            "render_presets": [i.key for i in self.render_presets],
            "job_recipes": [i.key for i in self.job_recipes],
        }
        sections.update(
            {f"{f.key}.options": [o.value for o in f.options] for f in self.project_fields}
        )
        sections.update(
            {f"{f.key}.groups": [g.code for g in f.groups] for f in self.project_fields}
        )
        for name, keys in sections.items():
            duplicates = sorted({k for k in keys if keys.count(k) > 1})
            if duplicates:
                raise ValueError(f"{name}: duplicate {', '.join(duplicates)}")
        return self


class ImportReport(BaseModel):
    dry_run: bool
    changes: list[str] = Field(description="One line per create/update/restore/archive.")
