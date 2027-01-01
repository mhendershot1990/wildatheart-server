"""The paths a tool can offer for a type, and what a new one can be made of."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.orm import Session

from wah_server.models import CatalogAsset
from wah_server.schemas.catalog import (
    AssetDraft,
    PathChoice,
    PathPreviewIn,
    PathPreviewOut,
    Variable,
)
from wah_server.services.catalog.drafts import check_draft
from wah_server.services.catalog.patterns import fill, homes_of, needed_tokens, tokens
from wah_server.services.catalog.places import usable_folder
from wah_server.services.catalog.presets import can_have_presets, checked_preset, presets_for
from wah_server.services.catalog.schema_file import PathRule, Schema
from wah_server.services.catalog.schema_store import current_schema
from wah_server.services.common import get_by_uuid

Usable = Callable[[Schema, PathRule], bool]  # whether a tool can use a path


def is_plain(schema: Schema, rule: PathRule) -> bool:
    """Whether the folder is known before the files are: no new name, number or source."""
    unknown = {"name", "source", *schema.counters}
    used = {token.partition(".")[0] for token in tokens(rule.folder or "")}
    return bool(rule.folder) and not rule.file and rule.location != "source" and not used & unknown


def names_file(_: Schema, rule: PathRule) -> bool:
    """Whether a new file can get this path: a folder, and a name, that need no source."""
    used = {token.partition(".")[0] for token in tokens(f"{rule.folder or ''}/{rule.file or ''}")}
    return bool(rule.folder and rule.file) and rule.location != "source" and "source" not in used


def named_after(schema: Schema, key: str) -> str | None:
    """The field the standard path ends in: what the files' own folder is named after."""
    ends = {(rule.folder or "").rpartition("/")[2] for rule in schema.paths.get(key, [])}
    fields = schema.types[key].fields
    return next((name for name in fields if ends & {f"{{{name}}}", f"{{{name}?}}"}), None)


def path_choices(db: Session, schema: Schema, key: str, usable: Usable) -> list[PathChoice]:
    """The standard path first, then the ones people made."""
    standard = schema.paths[key][-1]
    required = schema.types[key].required
    found = [_choice(schema, key, None, standard, required)]
    for name, preset in presets_for(db, key).items():
        rule = preset.applied_to(standard)
        if usable(schema, rule):
            pattern = f"{preset.folder}/{preset.file or ''}"
            needed = [token.partition(".")[0] for token in needed_tokens(pattern)]
            found.append(_choice(schema, key, name, rule, [*required, *needed]))
    return found


def variables(schema: Schema, key: str, home: CatalogAsset) -> list[Variable]:
    """What a new path can be made of; nothing for a type that can only use the standard one.

    Of what it sits under: its name, and what its own folder is made from.
    """
    if not can_have_presets(schema, key):
        return []
    found = [Variable(token=name, label=_label(name)) for name in _in_text(schema, key)]
    for asset in homes_of(home):
        head = home_token(schema, key) if asset is home else asset.type
        in_path = _in_own_path(schema, asset.type)
        names = [*(["folder"] if asset is home else []), "name", *in_path]
        label = schema.types[asset.type].label
        found += [
            Variable(token=f"{head}.{name}", label=f"{label} {_label(name).lower()}")
            for name in names
        ]
    return found


def home_token(schema: Schema, key: str) -> str:
    """How a pattern names what the type belongs to: `project`, or `parent` if it varies."""
    homes = schema.types[key].belongs_to
    return homes[0] if len(homes) == 1 else "parent"


def readable(schema: Schema, key: str, pattern: str) -> str:
    """The pattern with the studio's own word for what the type belongs to."""
    return pattern.replace("{parent.", f"{{{home_token(schema, key)}.")


def preview_path(db: Session, ask: PathPreviewIn) -> PathPreviewOut:
    """The folder a path that isn't saved yet would give. What is still blank shows as {day}."""
    home = get_by_uuid(db, CatalogAsset, str(ask.belongs_to))
    schema = current_schema(db)
    pattern = checked_preset(schema, ask).folder
    draft = AssetDraft(type=ask.type, belongs_to=UUID(home.uuid), fields=ask.fields)
    subject = check_draft(db, schema, draft)
    needed = needed_tokens(pattern)

    def value(token: str) -> object:
        return subject.value(token) or (f"{{{token}}}" if token in needed else None)

    folder = usable_folder(lambda: fill(pattern, value))
    return PathPreviewOut(folder=folder, shared=_is_shared(schema, ask.type, pattern))


def _choice(
    schema: Schema, key: str, name: str | None, rule: PathRule, needed: list[str]
) -> PathChoice:
    folder = rule.folder or ""
    type_rule = schema.types[key]
    return PathChoice(
        name=name,
        folder=readable(schema, key, folder),
        required=[f for f in type_rule.fields if f in needed and f not in type_rule.defaults],
        shared=_is_shared(schema, key, folder),
    )


def _is_shared(schema: Schema, key: str, folder: str) -> bool:
    """Whether several folders of files end up in one: nothing in the path tells them apart."""
    source = named_after(schema, key)
    return source is None or source not in tokens(folder)


def _in_own_path(schema: Schema, key: str) -> list[str]:
    patterns = [rule.folder or "" for rule in schema.paths.get(key, [])]
    used = {token.partition(".")[0] for pattern in patterns for token in tokens(pattern)}
    return [name for name in _in_text(schema, key) if name in used]


def _in_text(schema: Schema, key: str) -> list[str]:
    return [name for name in schema.types[key].fields if schema.fields[name].kind != "yes_no"]


def _label(name: str) -> str:
    return name.replace("_", " ").capitalize()
