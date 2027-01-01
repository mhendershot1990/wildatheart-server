"""Working out where an asset's files go."""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.schemas.catalog import ReserveIn
from wah_server.services.catalog.drafts import refused
from wah_server.services.catalog.patterns import BlankTokenError, Subject, fill, tokens
from wah_server.services.catalog.presets import find_preset
from wah_server.services.catalog.schema_file import PathRule, Schema
from wah_server.services.storage_roots import get_active_root
from wah_server.services.workstation_mounts import require_mount


@dataclass(frozen=True)
class Place:
    location: str | None = None
    folder: str | None = None


def path_rule(db: Session, schema: Schema, type_key: str, subject: Subject) -> PathRule | None:
    """The first path of its type whose `when` fits, with the folders of a preset if it has one."""
    for rule in schema.paths.get(type_key, []):
        if all(subject.known.get(key) == value for key, value in rule.when.items()):
            if subject.path_name is None:
                return rule
            return find_preset(db, type_key, subject.path_name).applied_to(rule)
    return None


def file_rule(db: Session, schema: Schema, message: ReserveIn, subject: Subject) -> PathRule | None:
    """The path for new files, which may keep the names they were given."""
    rule = path_rule(db, schema, message.type, subject)
    return rule.model_copy(update={"file": None}) if rule and message.keep_names else rule


def counter_of(schema: Schema, rule: PathRule | None) -> str | None:
    """The counter a path uses, e.g. `version`."""
    used = tokens(f"{rule.folder or ''}/{rule.file or ''}") if rule else []
    return next((token for token in used if token in schema.counters), None)


def find_place(db: Session, schema: Schema, type_key: str, subject: Subject) -> Place:
    """The asset's folder; blank for a type without a path. 422 if a value is missing."""
    rule = path_rule(db, schema, type_key, subject)
    if rule is None:
        return Place()
    folder = _filled(schema, type_key, rule.folder, subject) if rule.folder else None
    return Place(_location(rule, subject), folder)


def file_paths(
    db: Session, schema: Schema, message: ReserveIn, subject: Subject
) -> tuple[Place, list[str]]:
    """The place, and a path for each file. The path's `file` pattern replaces a given name."""
    type_key, names = message.type, message.file_names
    place = find_place(db, schema, type_key, subject)
    if place.location is None or place.folder is None:
        raise refused(f"{schema.types[type_key].label} has no folder of its own.")
    rule = file_rule(db, schema, message, subject)
    if rule is not None and rule.file:
        stem = _filled(schema, type_key, rule.file, subject)
        names = [f"{stem}{_ending(name)}" for name in names]
    try:
        return place, [normalize_relative_path(f"{place.folder}/{name}") for name in names]
    except UnsafePathError as error:
        raise refused(f"That isn't a usable file name: {error}.") from error


def mounted(db: Session, actor: Actor, location: str) -> str:
    """The folder where the Mac that asks has this location, or 409."""
    if actor.workstation_id is None:
        raise AppError(409, "no_workstation", "The server doesn't know this Mac yet.")
    return require_mount(db, actor.workstation_id, get_active_root(db, location)).rstrip("/")


def _filled(schema: Schema, type_key: str, pattern: str, subject: Subject) -> str:
    label = schema.types[type_key].label
    try:
        return usable_folder(lambda: fill(pattern, subject.value))
    except BlankTokenError as error:
        if error.token in schema.counters:
            raise refused(f"{label} gets its {error.token} when its path is reserved.") from error
        raise refused(f"{label} needs a value for '{error.token}' to know its folder.") from error


def usable_folder(make: Callable[[], str]) -> str:
    """The folder, or 422 if what was filled in can't be used in a path."""
    try:
        return normalize_relative_path(make())
    except BlankTokenError:
        raise
    except ValueError as error:
        raise refused(f"That doesn't make a usable folder: {error}.") from error


def _ending(name: str) -> str:
    _, dot, ending = name.rpartition(".")
    if not dot or not ending or "/" in ending:
        raise refused(f"'{name}' needs an ending, such as .mov.")
    return f".{ending}"


def _location(rule: PathRule, subject: Subject) -> str | None:
    if subject.location is not None:
        return subject.location
    if rule.location == "parent":
        return subject.home.location if subject.home else None
    if rule.location == "source":
        return subject.sources[0].location if len(subject.sources) == 1 else None
    return rule.location
