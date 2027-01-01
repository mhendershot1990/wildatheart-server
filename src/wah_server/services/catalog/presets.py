"""Path presets: paths people make for a type of thing, in one list for the studio (dev-docs/17).

A preset only says which folders, and maybe the file name. It belongs to no project: what it is
used for fills it in, and the storage comes from the copy or the schema.
"""

from collections.abc import Iterator
from dataclasses import asdict, dataclass

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.schemas.catalog import PathBody, PresetIn
from wah_server.services.app_settings import CATALOG_PATHS, get_setting, set_setting
from wah_server.services.catalog.drafts import refused
from wah_server.services.catalog.patterns import compare_key
from wah_server.services.catalog.roles import is_admin
from wah_server.services.catalog.schema_checks import path_problems
from wah_server.services.catalog.schema_file import PathRule, Schema
from wah_server.services.catalog.schema_store import current_schema

STANDARD = "standard"  # what people call the schema's own path


@dataclass(frozen=True)
class Preset:
    folder: str
    file: str | None = None

    def applied_to(self, standard: PathRule) -> PathRule:
        """The type's own path, with these folders instead."""
        return standard.model_copy(update=asdict(self))


def all_presets(db: Session) -> dict[str, dict[str, Preset]]:
    """Every preset by type and name."""
    saved = get_setting(db, CATALOG_PATHS) or {}
    return {
        type_key: {name: Preset(**body) for name, body in named.items()}
        for type_key, named in saved.items()
    }


def presets_for(db: Session, type_key: str) -> dict[str, Preset]:
    """The presets of one type by name, oldest first."""
    return all_presets(db).get(type_key, {})


def find_preset(db: Session, type_key: str, name: str) -> Preset:
    """The preset with this name, or 422."""
    for known, preset in presets_for(db, type_key).items():
        if compare_key(known) == compare_key(name):
            return preset
    raise refused(f"There is no path called '{name}'. Choose another one.")


def can_have_presets(schema: Schema, type_key: str) -> bool:
    """Not when its files go beside what they were made from, or have no folder."""
    rules = schema.paths.get(type_key, [])
    return bool(rules) and all(rule.folder and rule.location != "source" for rule in rules)


def checked_preset(schema: Schema, ask: PathBody) -> Preset:
    """What someone typed as a preset, or 422 with everything that is wrong with it."""
    try:
        folder = normalize_relative_path(ask.folder.strip())
    except UnsafePathError as error:
        raise refused(f"That isn't a usable folder: {error}.") from error
    preset = Preset(folder, ask.file or None)
    found = list(preset_problems(schema, ask.type, preset))
    if found:
        raise refused("; ".join(found) + ".")
    return preset


def preset_problems(schema: Schema, type_key: str, preset: Preset) -> Iterator[str]:
    """Why a preset can't be used for this type."""
    if type_key not in schema.types:
        yield f"there is no type '{type_key}'"
        return
    if not can_have_presets(schema, type_key):
        yield f"{schema.types[type_key].label} can only use the standard path"
        return
    yield from path_problems(schema, type_key, preset.applied_to(schema.paths[type_key][-1]))
    if "/" in (preset.file or ""):
        yield "a file name can't have a / in it"


def save_preset(db: Session, actor: Actor, ask: PresetIn) -> None:
    """Add a preset, or change the one it `replaces`. Files already written don't move."""
    _require_admin(db, actor)
    preset = checked_preset(current_schema(db), ask)
    key = compare_key(ask.name)
    if key == STANDARD:
        raise refused("'Standard' is the name of the schema's own path. Choose another name.")
    saved = presets_for(db, ask.type)
    if ask.replaces is not None and saved.pop(ask.replaces, None) is None:
        raise _gone(ask.replaces)
    if key in map(compare_key, saved):
        raise AppError(409, "path_exists", f"There already is a path called '{ask.name}'.")
    _store(db, actor, ask.type, {**saved, ask.name: preset})


def remove_preset(db: Session, actor: Actor, type_key: str, name: str) -> None:
    """Take a preset away. Files already written don't move."""
    _require_admin(db, actor)
    saved = presets_for(db, type_key)
    if saved.pop(name, None) is None:
        raise _gone(name)
    _store(db, actor, type_key, saved)


def _require_admin(db: Session, actor: Actor) -> None:
    if not is_admin(db, actor):
        raise AppError(403, "forbidden", "Only an admin can change the paths.")


def _store(db: Session, actor: Actor, type_key: str, saved: dict[str, Preset]) -> None:
    everything = {**all_presets(db), type_key: saved}
    body = {
        key: {name: asdict(preset) for name, preset in named.items()}
        for key, named in everything.items()
        if named
    }
    set_setting(db, actor, CATALOG_PATHS, body, None)


def _gone(name: str) -> AppError:
    return AppError(404, "not_found", f"There is no path called '{name}' any more.")
