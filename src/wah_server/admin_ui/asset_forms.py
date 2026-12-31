"""Form inputs for the fields schema.yml gives a type."""

from dataclasses import dataclass
from typing import Any

from starlette.datastructures import FormData

from wah_server.admin_ui.rendering import checked, text
from wah_server.services.catalog.drafts import refused
from wah_server.services.catalog.schema_file import Schema


@dataclass(frozen=True)
class FormField:
    key: str
    label: str
    kind: str  # text, choice, date or yes_no
    choices: list[str]
    default: str  # the pattern used when it is left blank
    value: Any = None


def form_fields(schema: Schema, type_key: str, values: dict[str, Any]) -> list[FormField]:
    """An input for each field of a type."""
    rule = schema.types[type_key]
    return [
        FormField(
            key=key,
            label=key.replace("_", " ").capitalize(),
            kind=schema.fields[key].kind,
            choices=schema.fields[key].choices,
            default=rule.defaults.get(key, ""),
            value=values.get(key),
        )
        for key in rule.fields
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
