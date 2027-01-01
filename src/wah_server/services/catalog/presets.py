"""Path presets: folders people make for what is in a program or project (dev-docs/17).

One is saved on an asset, for a type of thing somewhere under it. Its folder starts inside the
home of the asset that uses it.
"""

from collections.abc import Iterator
from dataclasses import dataclass

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import CatalogAsset, CatalogAssetStatus
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.schemas.catalog import PathBody, PresetIn
from wah_server.services import audit
from wah_server.services.catalog.drafts import refused
from wah_server.services.catalog.patterns import compare_key, homes_of, tokens
from wah_server.services.catalog.roles import require_create
from wah_server.services.catalog.schema_checks import path_problems
from wah_server.services.catalog.schema_file import PathRule, Schema
from wah_server.services.catalog.schema_store import layout_for, types_inside
from wah_server.services.common import get_by_uuid

HOME = "{parent.folder}/"
STANDARD = "standard"  # what people call the schema's own path


@dataclass(frozen=True)
class Preset:
    name: str
    rule: PathRule
    saved_on: CatalogAsset

    @property
    def folder(self) -> str:
        """As it was typed: inside the home."""
        return (self.rule.folder or "").removeprefix(HOME)


def presets_for(home: CatalogAsset | None, type_key: str) -> list[Preset]:
    """Every preset something in `home` can use. Of two with one name, the closest counts."""
    found: dict[str, Preset] = {}
    for holder in homes_of(home):
        for preset in presets_on(holder, type_key):
            found.setdefault(compare_key(preset.name), preset)
    return list(found.values())


def presets_on(holder: CatalogAsset, type_key: str) -> list[Preset]:
    """The ones saved on this asset itself."""
    saved = (holder.paths or {}).get(type_key, {})
    return [Preset(name, _rule(**body), holder) for name, body in saved.items()]


def preset_rule(home: CatalogAsset | None, type_key: str, name: str) -> PathRule:
    """The path with this name, or 422."""
    for preset in presets_for(home, type_key):
        if compare_key(preset.name) == compare_key(name):
            return preset.rule
    raise refused(f"There is no path called '{name}' here. Choose another one.")


def can_have_presets(schema: Schema, type_key: str) -> bool:
    """Only when its files stay on the drive of what it belongs to, in a folder there."""
    rules = schema.paths.get(type_key, [])
    return bool(rules) and all(rule.location == "parent" and rule.folder for rule in rules)


def checked_rule(schema: Schema, holder_type: str, ask: PathBody) -> PathRule:
    """The preset as a path, or 422 with everything that is wrong with it."""
    try:
        folder = normalize_relative_path(ask.folder.strip())
    except UnsafePathError as error:
        raise refused(f"That isn't a usable folder: {error}.") from error
    rule = _rule(folder, ask.file)
    found = list(preset_problems(schema, holder_type, ask.type, rule))
    if found:
        raise refused("; ".join(found) + ".")
    return rule


def preset_problems(
    schema: Schema, holder_type: str, type_key: str, rule: PathRule
) -> Iterator[str]:
    """Why a path can't be used for this type, or saved on an asset of `holder_type`."""
    if type_key not in types_inside(schema, holder_type):
        yield f"There is no '{type_key}' in a {schema.types[holder_type].label}"
        return
    if not can_have_presets(schema, type_key):
        label = schema.types[type_key].label
        yield f"{label} can only use the standard path: it isn't in a folder of its home"
        return
    yield from path_problems(schema, type_key, rule)
    own = (rule.folder or "").removeprefix(HOME)
    if any(token.endswith(".folder") for token in tokens(f"{own}/{rule.file or ''}")):
        yield "The folder already starts inside its home, so leave out {….folder}"
    if "/" in (rule.file or ""):
        yield "A file name can't have a / in it"


def save_preset(db: Session, actor: Actor, holder_id: str, ask: PresetIn) -> CatalogAsset:
    """Add a preset, or change the one it `replaces`. Files already written don't move."""
    holder, schema = _open(db, actor, holder_id)
    rule = checked_rule(schema, holder.type, ask)
    key = compare_key(ask.name)
    if key == STANDARD:
        raise refused("'Standard' is the name of the schema's own path. Choose another name.")
    saved = dict((holder.paths or {}).get(ask.type, {}))
    if ask.replaces is not None and saved.pop(ask.replaces, None) is None:
        raise _gone(ask.replaces)
    if key in map(compare_key, saved):
        raise AppError(409, "path_exists", f"'{holder.name}' already has a path '{ask.name}'.")
    body = {"folder": (rule.folder or "").removeprefix(HOME), "file": rule.file}
    _store(holder, ask.type, {**saved, ask.name: body})
    after = {"type": ask.type, "name": ask.name, "replaces": ask.replaces, **body}
    audit.record(db, actor, "catalog.path.save", holder, audit.Change(after=after))
    return holder


def remove_preset(db: Session, actor: Actor, holder_id: str, type_key: str, name: str) -> None:
    """Take a preset away. Files already written don't move."""
    holder, _ = _open(db, actor, holder_id)
    saved = dict((holder.paths or {}).get(type_key, {}))
    body = saved.pop(name, None)
    if body is None:
        raise _gone(name)
    _store(holder, type_key, saved)
    before = {"type": type_key, "name": name, **body}
    audit.record(db, actor, "catalog.path.remove", holder, audit.Change(before=before))


def _rule(folder: str, file: str | None = None) -> PathRule:
    return PathRule(location="parent", folder=f"{HOME}{folder}", file=file or None)


def _open(db: Session, actor: Actor, holder_id: str) -> tuple[CatalogAsset, Schema]:
    holder = get_by_uuid(db, CatalogAsset, holder_id)
    if holder.status is CatalogAssetStatus.DELETED:
        raise AppError(409, "removed", f"'{holder.name}' was removed.")
    _, schema = layout_for(db, holder)
    require_create(db, actor, schema.types[holder.type], "change the paths of")
    return holder, schema


def _store(holder: CatalogAsset, type_key: str, saved: dict[str, dict[str, str | None]]) -> None:
    others = {key: value for key, value in (holder.paths or {}).items() if key != type_key}
    holder.paths = ({**others, type_key: saved} if saved else others) or None


def _gone(name: str) -> AppError:
    return AppError(404, "not_found", f"There is no path called '{name}' any more.")
