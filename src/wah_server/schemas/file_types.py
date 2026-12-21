"""Response model for the file-type lists (dev-docs/04 File types)."""

from pydantic import BaseModel


class FileTypesOut(BaseModel):
    """Every list clip grouping uses, entries sorted; the launcher passes `frame` to wah-copyd."""

    video: list[str]
    audio: list[str]
    still: list[str]
    frame: list[str]
    ignored_file: list[str]
    ignored_folder: list[str]
