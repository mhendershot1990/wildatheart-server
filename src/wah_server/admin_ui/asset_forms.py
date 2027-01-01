"""Form inputs for the fields schema.yml gives a type."""

from dataclasses import dataclass
from typing import Any

from starlette.datastructures import FormData

from wah_server.admin_ui.rendering import checked, text
from wah_server.models import CatalogAsset
from wah_server.services.catalog.drafts import refused
from wah_server.services.catalog.patterns import tokens
from wah_server.services.catalog.presets import Preset, can_have_presets, presets_on
from wah_server.services.catalog.schema_file import Schema
from wah_server.services.catalog.schema_store import types_inside

TODAY = "{today}"


@dataclass(frozen=True)
class FormField:
    key: str
    label: str
    kind: str  # text, choice, date or yes_no
    choices: list[str]
    default: str  # the pattern used when it is left blank
    required: bool
    is_main: bool  # required or used in its folder, so asked for first
    value: Any = None


def form_fields(schema: Schema, type_key: str, values: dict[str, Any]) -> list[FormField]:
    """An input for each field of a type."""
    rule = schema.types[type_key]
    in_path = _path_fields(schema, type_key)
    return [
        FormField(
            key=key,
            label=key.replace("_", " ").capitalize(),
            kind=schema.fields[key].kind,
            choices=schema.fields[key].choices,
            default=rule.defaults.get(key, ""),
            required=key in rule.required and key not in rule.defaults,
            is_main=key in {*rule.required, *in_path} and rule.defaults.get(key) in {None, TODAY},
            value=values.get(key),
        )
        for key in rule.fields
    ]


def _path_fields(schema: Schema, type_key: str) -> set[str]:
    """The fields its folder is made from or picked by."""
    rules = schema.paths.get(type_key, [])
    used = {token.partition(".")[0] for rule in rules for token in tokens(rule.folder or "")}
    return used.union(*(rule.when for rule in rules))


def path_types(schema: Schema, asset: CatalogAsset) -> dict[str, str]:
    """The types in this asset that can have paths of their own, with their labels."""
    inside = types_inside(schema, asset.type)
    return {
        key: rule.label
        for key, rule in schema.types.items()
        if key in inside and can_have_presets(schema, key)
    }


def saved_paths(schema: Schema, asset: CatalogAsset) -> list[tuple[str, str, Preset]]:
    """Every path saved on this asset: its type, that type's label, and the path."""
    return [
        (key, schema.types[key].label, preset)
        for key in asset.paths or {}
        for preset in presets_on(asset, key)
    ]


def read_fields(schema: Schema, type_key: str, form: FormData) -> dict[str, Any]:
    """What was typed; a blank input clears the field."""
    if type_key not in schema.types:
        raise refused(f"There is no type '{type_key}'.")
    return {
        key: checked(form, f"field-{key}") or None
        if schema.fields[key].kind == "yes_no"
        else text(form, f"field-{key}") or None
        for key in schema.types[type_key].fields
    }
