"""The automatic tags: a studio-wide list that runs on every offload (dev-docs/03 Asset tags)."""

from dataclasses import dataclass

from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import FileRole, MatchRole
from wah_server.models.config_bodies.workflows import AutomaticTag
from wah_server.services.app_settings import AUTOMATIC_TAGS, get_row, get_setting, set_setting
from wah_server.services.asset_types import get_active_type
from wah_server.services.clip_grouping import ClipGroup
from wah_server.services.plan_rows import Subject, clip_subject, first_row

ROWS = TypeAdapter(list[AutomaticTag])


@dataclass(frozen=True)
class AutomaticTagsSetting:
    rows: list[AutomaticTag]
    version: int  # 0 until first saved


class AutomaticTags:
    """Looks up the tag the list gives a file; None if no row matches."""

    def __init__(self, rows: list[AutomaticTag]) -> None:
        self.rows = rows

    def for_clip(self, clip: ClipGroup) -> str | None:
        return self._tag(clip_subject(clip))

    def for_sidecars(self, clip: ClipGroup, tag: str | None) -> str | None:
        """What a sidecar row gives them, else their clip's tag."""
        paths = tuple(path for path, role in clip.members if role is FileRole.SIDECAR)
        if not paths:
            return tag
        card_format = clip_subject(clip).card_format
        rows = [row for row in self.rows if row.match.role is MatchRole.SIDECAR]
        row = first_row(rows, Subject(paths, MatchRole.SIDECAR, card_format, tag))
        return row.asset_type if row else tag

    def for_index_file(self, path: str) -> str | None:
        return self._tag(Subject((path,), MatchRole.CARD_INDEX))

    def _tag(self, subject: Subject) -> str | None:
        row = first_row(self.rows, subject)
        return row.asset_type if row else None


def load_automatic_tags(db: Session) -> AutomaticTags:
    """The studio's list."""
    return AutomaticTags(ROWS.validate_python(get_setting(db, AUTOMATIC_TAGS) or []))


def describe_automatic_tags(db: Session) -> AutomaticTagsSetting:
    """The rows, and the setting's version for If-Match."""
    row = get_row(db, AUTOMATIC_TAGS)
    return AutomaticTagsSetting(load_automatic_tags(db).rows, row.version if row else 0)


def set_automatic_tags(
    db: Session, actor: Actor, rows: list[AutomaticTag], expected_version: int | None
) -> AutomaticTagsSetting:
    """Replace the list. Offloads already committed keep their tags."""
    for key in sorted({r.asset_type for r in rows} | {r.match.asset_type or "" for r in rows}):
        if key:
            get_active_type(db, key)
    value = ROWS.dump_python(rows, mode="json", exclude_none=True)
    set_setting(db, actor, AUTOMATIC_TAGS, value, expected_version)
    return describe_automatic_tags(db)
