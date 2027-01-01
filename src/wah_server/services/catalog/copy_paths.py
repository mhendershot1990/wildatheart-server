"""The paths a copying tool can offer for a type, and what a new one can be made of."""

from uuid import UUID

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import CatalogAsset
from wah_server.schemas.catalog import (
    AssetDraft,
    PathChoice,
    PathPreviewIn,
    PathPreviewOut,
    SaveChoice,
    Variable,
)
from wah_server.services.catalog.drafts import check_draft
from wah_server.services.catalog.patterns import fill, homes_of, needed_tokens, tokens
from wah_server.services.catalog.places import usable_folder
from wah_server.services.catalog.presets import (
    HOME,
    can_have_presets,
    checked_rule,
    presets_for,
)
from wah_server.services.catalog.roles import may_create
from wah_server.services.catalog.schema_file import PathRule, Schema
from wah_server.services.catalog.schema_store import current_schema, layout_for
from wah_server.services.common import get_by_uuid


def is_plain(schema: Schema, rule: PathRule) -> bool:
    """Whether the folder is known before the files are: no new name, number or source."""
    unknown = {"name", "source", *schema.counters}
    used = {token.partition(".")[0] for token in tokens(rule.folder or "")}
    return bool(rule.folder) and not rule.file and rule.location != "source" and not used & unknown


def named_after(schema: Schema, key: str) -> str | None:
    """The field the standard path ends in: what the files' own folder is named after."""
    ends = {(rule.folder or "").rpartition("/")[2] for rule in schema.paths.get(key, [])}
    fields = schema.types[key].fields
    return next((name for name in fields if ends & {f"{{{name}}}", f"{{{name}?}}"}), None)


def path_choices(schema: Schema, key: str, home: CatalogAsset) -> list[PathChoice]:
    """The standard path first, then the closest presets."""
    standard = schema.paths[key][-1]
    found = [_choice(schema, key, standard)]
    for preset in presets_for(home, key):
        if is_plain(schema, preset.rule):
            choice = _choice(schema, key, preset.rule)
            found.append(
                choice.model_copy(update={"name": preset.name, "saved_on": preset.saved_on.uuid})
            )
    return found


def variables(schema: Schema, key: str, home: CatalogAsset) -> list[Variable]:
    """What a new path can be made of; nothing for a type that can only use the standard one."""
    if not can_have_presets(schema, key):
        return []
    own = [Variable(token=name, label=_label(name)) for name in _in_text(schema, key)]
    above = [
        Variable(token=f"{asset.type}.{name}", label=f"{schema.types[asset.type].label} {name}")
        for asset in homes_of(home)
        for name in ("name", *_in_text(schema, asset.type))
    ]
    return own + [v.model_copy(update={"label": v.label.replace("_", " ")}) for v in above]


def save_choices(db: Session, actor: Actor, schema: Schema, home: CatalogAsset) -> list[SaveChoice]:
    """Where this person can save a path: the home, or something above it."""
    return [
        SaveChoice(id=asset.uuid, name=asset.name, label=schema.types[asset.type].label)
        for asset in homes_of(home)
        if may_create(db, actor, schema.types[asset.type])
    ]


def preview_path(db: Session, ask: PathPreviewIn) -> PathPreviewOut:
    """The folder a path that isn't saved yet would give. What is still blank shows as {day}."""
    home = get_by_uuid(db, CatalogAsset, str(ask.belongs_to))
    _, schema = layout_for(db, home)
    rule = checked_rule(schema, home.type, ask)
    draft = AssetDraft(type=ask.type, belongs_to=UUID(home.uuid), fields=ask.fields)
    subject = check_draft(db, current_schema(db), draft)
    pattern = rule.folder or ""
    needed = needed_tokens(pattern)

    def value(token: str) -> object:
        return subject.value(token) or (f"{{{token}}}" if token in needed else None)

    folder = usable_folder(lambda: fill(pattern, value))
    return PathPreviewOut(folder=folder, shared=_is_shared(schema, ask.type, rule))


def _choice(schema: Schema, key: str, rule: PathRule) -> PathChoice:
    return PathChoice(
        name=None,
        saved_on=None,
        folder=(rule.folder or "").removeprefix(HOME),
        required=_required(schema, key, rule),
        shared=_is_shared(schema, key, rule),
    )


def _is_shared(schema: Schema, key: str, rule: PathRule) -> bool:
    """Whether several folders of files end up in one: nothing in the path tells them apart."""
    source = named_after(schema, key)
    return source is None or source not in tokens(rule.folder or "")


def _required(schema: Schema, key: str, rule: PathRule) -> list[str]:
    """The type's required fields, and any other the path can't do without."""
    type_rule = schema.types[key]
    needed = {*type_rule.required}
    if rule not in schema.paths[key]:
        needed |= {token.partition(".")[0] for token in needed_tokens(rule.folder or "")}
    return [name for name in type_rule.fields if name in needed and name not in type_rule.defaults]


def _in_text(schema: Schema, key: str) -> list[str]:
    return [name for name in schema.types[key].fields if schema.fields[name].kind != "yes_no"]


def _label(name: str) -> str:
    return name.replace("_", " ").capitalize()
