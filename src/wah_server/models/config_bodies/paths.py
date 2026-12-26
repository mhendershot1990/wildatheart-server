"""Bodies of path profiles and copy rules."""

from typing import Annotated

from pydantic import AfterValidator, Field, model_validator

from wah_server.models.config_bodies.base import KEY, PROFILE_KEY, Body, Label
from wah_server.models.enums import CardFormat, FileRole, PlanAction, ProfileApp, ProfileScope
from wah_server.models.storage import PRIMARY_ROOT
from wah_server.templates import validate_filename_template, validate_folder_template

FolderTemplate = Annotated[
    str, Field(min_length=1, max_length=500), AfterValidator(validate_folder_template)
]
FilenameTemplate = Annotated[
    str, Field(min_length=1, max_length=200), AfterValidator(validate_filename_template)
]
Glob = Annotated[str, Field(min_length=1, max_length=300)]


class PathProfileBody(Body):
    label: Label
    asset_type: str | None = Field(
        default=None,
        pattern=KEY,
        description="Asset type key; leave out for a folder-only profile (no file names).",
    )
    folder_template: FolderTemplate
    filename_template: FilenameTemplate | None = None
    version_padding: int = Field(default=3, ge=1, le=6)
    app: ProfileApp = ProfileApp.ANY
    storage_root: str = Field(default=PRIMARY_ROOT, pattern=KEY, description="Root key.")
    scope: ProfileScope = Field(
        default=ProfileScope.PROJECT,
        description="`project`: under the project folder; `root`: directly under the root.",
    )
    create_on_project_start: bool = Field(
        default=False, description="Create the folder's fixed part with every new project."
    )


class CopyRuleBody(Body):
    """A rule's position is its row's key."""

    name: str = Field(min_length=1, max_length=100)
    match_card_format: CardFormat | None = None
    match_glob: Glob | None = None
    match_role: FileRole | None = None
    action: PlanAction
    asset_type: str = Field(pattern=KEY)
    path_profile: str | None = Field(default=None, pattern=PROFILE_KEY)

    @model_validator(mode="after")
    def _copy_needs_a_profile(self) -> CopyRuleBody:
        if self.action is PlanAction.COPY and self.path_profile is None:
            raise ValueError("a copy rule needs a path_profile")
        return self
