"""Bodies of studio-wide settings and the file-type lists."""

from typing import Annotated

from pydantic import Field, JsonValue

from wah_server.models.config_bodies.base import Body


class AppSettingBody(Body):
    value: JsonValue = None  # null: not set


class FileTypesBody(Body):
    entries: list[Annotated[str, Field(min_length=1, max_length=64)]]  # lowercase, sorted
