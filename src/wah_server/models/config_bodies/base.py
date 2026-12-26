"""Shared pieces of the config bodies: the strict base model, keys and labels."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from wah_server.paths import UnsafePathError
from wah_server.templates import template_fields

KEY = r"^[a-z0-9_]{2,32}$"
PATH_TEMPLATE_KEY = r"^[a-z0-9_]{2,64}$"
Label = Annotated[str, Field(min_length=1, max_length=100)]


def _template(value: str) -> str:
    try:
        template_fields(value)
    except UnsafePathError as error:
        raise ValueError(str(error)) from error
    return value


Template = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_template)]


class Body(BaseModel):
    """Unknown names are refused, so a typo can't be saved."""

    model_config = ConfigDict(extra="forbid")
