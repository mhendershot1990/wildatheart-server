"""Request/response models for studio-wide settings (dev-docs/04 Settings)."""

from pydantic import BaseModel, Field

from wah_server.models.config_bodies.base import PATH_TEMPLATE_KEY
from wah_server.models.config_bodies.workflows import AutomaticTags
from wah_server.schemas.users import Strict


class CodeTemplateIn(Strict):
    template: str | None = Field(
        max_length=200,
        description="e.g. `{program}-{year}-{seq:03}`; null or blank: codes are typed freely.",
    )


class CodeTemplateOut(BaseModel):
    template: str | None
    sample: str | None = Field(description="The template with sample values; null if unset.")
    version: int = Field(description="0 until it is first saved; send it as If-Match.")


class ProjectFolderIn(Strict):
    path_template: str = Field(
        pattern=PATH_TEMPLATE_KEY, description="Key of a studio path template of type `folder`."
    )


class ProjectFolderOut(BaseModel):
    path_template: str | None = Field(description="Null until one is chosen.")
    version: int = Field(description="0 until it is first saved; send it as If-Match.")


class AutomaticTagsIn(Strict):
    rows: AutomaticTags


class AutomaticTagsOut(BaseModel):
    rows: AutomaticTags
    version: int = Field(description="0 until it is first saved; send it as If-Match.")
