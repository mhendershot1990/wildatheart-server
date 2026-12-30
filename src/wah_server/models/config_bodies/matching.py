"""Which files a step works on; every step chooses them the same way (dev-docs/03 Workflows)."""

from typing import Annotated

from pydantic import AfterValidator, Field, field_validator, model_validator

from wah_server.models.config_bodies.base import KEY, Body
from wah_server.models.enums import CardFormat, MatchRole


class Match(Body):
    """Which files. Every condition that is set must match."""

    asset_type: str | None = Field(default=None, pattern=KEY, description="The files' tag.")
    path: str | None = Field(
        default=None,
        min_length=1,
        max_length=300,
        description="Path on the source, e.g. `**/Graphics/**`. Upper and lower case are ignored.",
    )
    card_format: CardFormat | None = None
    role: MatchRole | None = None

    @field_validator("path")
    @classmethod
    def _starts_on_the_source(cls, path: str | None) -> str | None:
        if path is not None and path.startswith("/"):
            raise ValueError("start with a folder on the source or **, not with /")
        return path

    @model_validator(mode="after")
    def _says_something(self) -> Match:
        if not self.model_dump(exclude_none=True):
            raise ValueError(
                "say what to match: an asset type, a path (** for everything), a format …"
            )
        return self


def whole_clips(match: Match) -> Match:
    """Refuse to match sidecars or index files on their own."""
    if match.role is MatchRole.SIDECAR or match.role is MatchRole.CARD_INDEX:
        raise ValueError(f"{match.role.value} files go with their clips; match the clips")
    return match


ClipMatch = Annotated[
    Match | None,
    AfterValidator(lambda match: match and whole_clips(match)),
    Field(description="Only these clips. Default: all of them."),
]
