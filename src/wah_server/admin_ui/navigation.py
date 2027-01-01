"""The menu: the first page, named after the studio's main type, and what Settings links to."""

from wah_server.db.engine import transaction
from wah_server.services.catalog.schema_file import Schema
from wah_server.services.catalog.schema_store import find_schema

SETTINGS = {
    "Files": {
        "/admin/files-to-check": "Files to check",
        "/admin/storage-roots": "Locations",
        "/admin/paths": "Paths",
        "/admin/schema": "Schema",
    },
    "People & Macs": {
        "/admin/users": "Users",
        "/admin/workstations": "Macs",
        "/admin/software": "Software",
        "/admin/api-keys": "API keys",
    },
    "Server": {
        "/admin": "Health and backups",
        "/admin/audit": "Audit log",
        "/admin/tables": "Tables",
    },
    # Goes away at the switch-over (dev-docs/18 step 8).
    "Old system": {
        "/admin/project-fields": "Project fields",
        "/admin/project-code": "Project code and folder name",
        "/admin/tokens": "All tokens",
        "/admin/asset-types": "Asset types",
        "/admin/path-templates": "Paths",
        "/admin/file-types": "File types",
        "/admin/workflows": "Workflows",
        "/admin/render-presets": "Resolve render presets",
        "/admin/resolve-projects": "Resolve projects",
        "/admin/folder-check": "Folder check",
    },
}


def main_types(schema: Schema) -> list[str]:
    """The types that keep their layout; without any, the ones that belong to nothing."""
    types = schema.types.items()
    return [key for key, rule in types if rule.keeps_layout] or [
        key for key, rule in types if not rule.belongs_to
    ]


def main_title() -> str:
    """What the menu calls the first page, in the studio's own words."""
    with transaction(write=False) as db:
        schema = find_schema(db)
    if schema is None:
        return "Home"
    return " and ".join(plural(schema, key) for key in main_types(schema))


def plural(schema: Schema, key: str) -> str:
    """Its label as a heading, e.g. Projects."""
    return f"{schema.types[key].label}s"
