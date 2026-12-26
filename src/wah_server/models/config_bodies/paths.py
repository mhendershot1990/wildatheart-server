"""Body of path profiles."""

from typing import Annotated

from pydantic import AfterValidator, Field

from wah_server.models.config_bodies.base import KEY, Body, Label
from wah_server.models.enums import ProfileApp, ProfileScope
from wah_server.models.storage import PRIMARY_ROOT
from wah_server.templates import validate_filename_template, validate_folder_template

FolderTemplate = Annotated[
    str, Field(min_length=1, max_length=500), AfterValidator(validate_folder_template)
]
FilenameTemplate = Annotated[
    str, Field(min_length=1, max_length=200), AfterValidator(validate_filename_template)
]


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
