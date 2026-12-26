"""The tags a user gives an offload's files and folders (dev-docs/03 Asset tags)."""

from typing import Annotated

from pydantic import Field, model_validator

from wah_server.models.config_bodies.base import KEY, PATH_TEMPLATE_KEY
from wah_server.schemas.projects import RelativePath
from wah_server.schemas.rolls import ROLL_NAME
from wah_server.schemas.users import Strict

MAX_TAGS = 10_000


class FileTag(Strict):
    """What a file or folder is, and the details its place in the project needs."""

    asset_type: str | None = Field(
        default=None,
        pattern=KEY,
        description="What it is. Leave out to only add details to files that have a type.",
    )
    shoot_day_uuid: str | None = None
    camera_uuid: str | None = None
    folder: str | None = Field(
        default=None,
        pattern=PATH_TEMPLATE_KEY,
        description="Path template to copy into, when the asset type has none or several. "
        "Not with layout as_is.",
    )
    roll: str | None = Field(default=None, pattern=ROLL_NAME)
    lang: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,15}$")
    keep_subfolders: bool | None = Field(
        default=None, description="Keep the subfolders below this folder. layout sort only."
    )

    @model_validator(mode="after")
    def _says_something(self) -> FileTag:
        if not self.model_dump(exclude_none=True):
            raise ValueError("an empty tag does nothing; leave it out")
        return self


Tags = Annotated[
    dict[RelativePath, FileTag],
    Field(
        max_length=MAX_TAGS,
        description="Source-relative file or folder → tag. Each detail comes from the longest "
        "path that sets it. A clip is never split: all its files share one tag.",
    ),
]
