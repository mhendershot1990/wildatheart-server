"""Messages of /api/v2, the generic asset system (dev-docs/17 "What a tool sends")."""

import datetime as dt
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, StringConstraints

from wah_server.models import CatalogAssetStatus, CatalogFileStatus
from wah_server.schemas.users import Strict

FRAMES = r"^\d+(-\d+)?(,\d+(-\d+)?)*$"
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
PathName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class AssetDraft(Strict):
    """What an asset is and where it belongs: enough to work out its folder."""

    type: str
    belongs_to: UUID | None = None
    name: Name | None = None
    made_from: list[UUID] = Field(default=[], max_length=1000)
    used_in: list[UUID] = Field(default=[], max_length=1000)
    fields: dict[str, Any] = Field(default={})
    path_name: PathName | None = Field(default=None, description="Blank: the standard path.")
    location: str | None = Field(default=None, description="Blank: where the schema says.")


class ReserveIn(AssetDraft):
    """Asking for paths before writing. The schema may name the file; its ending is kept."""

    id: UUID = Field(description="Made by the tool; the finished file is sent with the same id.")
    file_names: list[Annotated[str, StringConstraints(min_length=1, max_length=255)]] = Field(
        min_length=1, max_length=1000
    )
    keep_names: bool = Field(
        default=False, description="Use `file_names` as they are, whatever the schema calls them."
    )


class ReservePreview(Strict):
    """What `/reserve` would give right now. Nothing is held."""

    paths: list[str]  # on the Mac that asks


class AssetEdit(Strict):
    """A correction. What is left out stays the same; a field or path set to null is cleared."""

    name: Name | None = None
    fields: dict[str, Any] = Field(default={})
    made_from: list[UUID] | None = Field(default=None, max_length=1000)
    used_in: list[UUID] | None = Field(default=None, max_length=1000)
    path_name: PathName | None = None


class PlaceOut(Strict):
    location: str
    folder: str
    absolute_folder: str


class HomeChoice(Strict):
    id: str
    name: str
    folder: str | None


class FieldChoice(Strict):
    key: str
    label: str
    kind: Literal["text", "choice", "date", "yes_no"]
    choices: list[str]
    names_folder: bool  # the files' own folder is named after it
    known: list[str]  # what is already used in the same home


class PathChoice(Strict):
    """A way to file the type: the standard path, or one people made."""

    name: str | None  # None for the standard path
    folder: str  # its pattern
    required: list[str]  # the fields a person has to fill in
    shared: bool  # more than one folder of files can go here, so each keeps its own inside it
    file: str | None  # the pattern of the file name; None when files keep their own
    needs_source: bool  # only for a file that is made from one other, such as a proxy
    plain: bool  # files keep their names, and the folder is known before there are any


class Variable(Strict):
    token: str
    label: str
    plain: bool  # a path made of only these is plain


class LocationChoice(Strict):
    key: str
    label: str
    on_this_mac: bool  # the Mac that asks has a folder for it


class TypeChoice(Strict):
    key: str
    label: str
    fields: list[FieldChoice]
    made_from: list[str]  # the types it can come from
    location: str | None  # where its files usually go; None when that varies
    paths: list[PathChoice]  # the standard one first; empty when it has no folder of its own
    variables: list[Variable]  # for a new path; empty when it can't have one


class Choices(Strict):
    """What there is inside `home`: what to choose next, and everything its files can be.

    The same for every tool. Each picks what it can use.
    """

    homes_label: str | None  # None when there is nothing further to choose
    homes: list[HomeChoice]
    types: list[TypeChoice]
    locations: list[LocationChoice]
    can_write: bool  # whether this person may add files
    can_edit_paths: bool


class PathBody(Strict):
    """A path someone is making, e.g. `{project.folder}/VIDEO/{day}/{roll}`."""

    type: str
    folder: str = Field(min_length=1, max_length=512)
    file: str | None = Field(default=None, max_length=255)


class PresetIn(PathBody):
    name: PathName
    replaces: str | None = Field(default=None, description="The name of the one it changes.")


class PathPreviewIn(PathBody):
    belongs_to: UUID
    name: Name | None = None
    fields: dict[str, Any] = Field(default={})


class PathPreviewOut(Strict):
    folder: str
    file: str | None  # without its ending
    shared: bool  # as in PathChoice


class FileIn(Strict):
    """A file, or a whole image sequence: `A001.####.dpx` with its `frames`."""

    location: str
    path: str = Field(min_length=1, max_length=1024)
    frames: str | None = Field(
        default=None, pattern=FRAMES, max_length=1_000_000, description="e.g. `1001-1100,1102`"
    )
    size: int = Field(ge=0, description="Of all frames together, for a sequence.")
    checksum: str | None = Field(
        default=None,
        max_length=128,
        description="e.g. `xxh64:9f…`. For a sequence `frames-sha256:…`: the SHA-256 of a line"
        " `<file name> <xxh64>` per frame, in order.",
    )
    verified_at: AwareDatetime | None = None
    sidecar: bool = Field(default=False, description="Describes the clip; filed as its own asset.")


class AssetIn(AssetDraft):
    id: UUID = Field(description="Made by the tool, so sending twice never makes two.")
    files: list[FileIn] = Field(default=[], max_length=1000)
    metadata: dict[str, Any] = Field(default={})


class FileOut(Strict):
    location: str
    path: str
    absolute_path: str | None  # None when the asking Mac doesn't have this location
    frames: str | None  # only for an image sequence
    size: int | None  # None until it is written
    checksum: str | None
    verified_at: dt.datetime | None
    status: CatalogFileStatus
    outside_layout: bool


class AssetOut(Strict):
    id: str
    type: str
    name: str
    status: CatalogAssetStatus
    belongs_to: str | None
    made_from: list[str]
    used_in: list[str]
    location: str | None
    folder: str | None
    path_name: str | None  # the path it uses; None for the standard one
    number: int | None  # from a counter, e.g. its version
    fields: dict[str, Any]
    metadata: dict[str, Any]
    files: list[FileOut]
    created_at: dt.datetime
    version: int  # of this record; send it back as If-Match when correcting it
