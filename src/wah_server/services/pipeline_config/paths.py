"""Import sections for studio-wide path profiles and offload templates."""

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import PathProfile
from wah_server.models.assets import PROJECT_ROOT, SYSTEM_ASSET_TYPES
from wah_server.schemas.assets import PathProfileCreate, PathProfileUpdate
from wah_server.schemas.offload_templates import TemplateUpdate
from wah_server.services import config_store, offload_templates, path_profiles
from wah_server.services.pipeline_config.keyed import Section

REQUIRED_PROFILES = {*SYSTEM_ASSET_TYPES, PROJECT_ROOT}
PROFILE_FIELDS = [
    "label",
    "folder_template",
    "filename_template",
    "version_padding",
    "app",
    "storage_root",
    "scope",
    "create_on_project_start",
]


def profile_section(db: Session, actor: Actor) -> Section:
    """Global path profiles by key, archived ones included."""
    rows = {p.key: p for p in config_store.rows(db, PathProfile, archived=True)}
    return Section(
        entity="path_profile",
        rows=rows,
        editable=PROFILE_FIELDS,
        create=lambda item: path_profiles.create_profile(db, actor, item),
        update=lambda row, diff: path_profiles.update_profile(
            db, actor, row.uuid, PathProfileUpdate(**diff), None
        ),
        archive=lambda row: path_profiles.archive_profile(db, actor, row.uuid, None),
        archivable=lambda row: row.key not in REQUIRED_PROFILES,
    )


def check_profile_types(section: Section, items: list[PathProfileCreate]) -> None:
    """422 if the file changes an existing profile's asset type (it is permanent)."""
    for item in items:
        row = section.rows.get(item.key)
        if row is not None and row.asset_type_key != item.asset_type:
            raise AppError(
                422,
                "immutable_in_import",
                f"path_profile {item.key}: asset type can't change from "
                f"{row.asset_type_key} to {item.asset_type}; use a new key.",
            )


def template_section(db: Session, actor: Actor) -> Section:
    """Studio-wide offload templates by key; the rules are compared as a whole."""
    rows = {t.key: t for t in offload_templates.list_templates(db, include_archived=True)}
    return Section(
        entity="offload_template",
        rows=rows,
        editable=["label", "layout", "rules", "destinations", "verify_mode", "extra_checksums"],
        create=lambda item: offload_templates.create_template(db, actor, item),
        update=lambda row, diff: offload_templates.update_template(
            db, actor, row.uuid, TemplateUpdate(**diff), None
        ),
        archive=lambda row: offload_templates.archive_template(db, actor, row.uuid, None),
    )
