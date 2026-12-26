"""Body of path templates."""

from typing import Annotated

from pydantic import AfterValidator, Field, model_validator

from wah_server.models.config_bodies.base import KEY, Body, Label
from wah_server.models.enums import PathType
from wah_server.models.storage import PRIMARY_ROOT
from wah_server.templates import validate_file_name, validate_folder

FolderTemplate = Annotated[
    str, Field(min_length=1, max_length=500), AfterValidator(validate_folder)
]
FileNameTemplate = Annotated[
    str, Field(min_length=1, max_length=200), AfterValidator(validate_file_name)
]


class PathTemplateBody(Body):
    label: Label
    type: PathType = Field(
        description="`copy`: copied files; `render`: files a tool makes; `folder`: no files."
    )
    asset_type: str | None = Field(
        default=None, pattern=KEY, description="Asset type key; none for type `folder`."
    )
    storage_root: str = Field(default=PRIMARY_ROOT, pattern=KEY, description="Root key.")
    folder: FolderTemplate = Field(
        description="From the top of the root; start with `{project_path}/` for a folder in "
        "the project."
    )
    file_name: FileNameTemplate | None = Field(default=None, description="Type `render` only.")
    create_on_project_start: bool = Field(
        default=False, description="Create the folder's fixed part with every new project."
    )

    @model_validator(mode="after")
    def _fits_its_type(self) -> PathTemplateBody:
        if self.file_name is not None and self.type is not PathType.RENDER:
            raise ValueError("only a render path template has a file name")
        if self.type is PathType.FOLDER and self.asset_type is not None:
            raise ValueError("a folder path template has no asset type")
        if self.type is not PathType.FOLDER and self.asset_type is None:
            raise ValueError(f"a {self.type.value} path template needs an asset type")
        return self
