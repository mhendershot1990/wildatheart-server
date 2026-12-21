"""Request/response models for studio-wide settings (dev-docs/04 Settings)."""

from pydantic import BaseModel, Field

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
