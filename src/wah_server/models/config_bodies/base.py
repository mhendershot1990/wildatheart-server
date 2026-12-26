"""Shared pieces of the config bodies: the strict base model, keys and labels."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

KEY = r"^[a-z0-9_]{2,32}$"
PATH_TEMPLATE_KEY = r"^[a-z0-9_]{2,64}$"
Label = Annotated[str, Field(min_length=1, max_length=100)]


class Body(BaseModel):
    """Unknown names are refused, so a typo can't be saved."""

    model_config = ConfigDict(extra="forbid")
