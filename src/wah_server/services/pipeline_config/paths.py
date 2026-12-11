"""Import sections for global path profiles and global copy rules."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import PathProfile
from wah_server.models.assets import PROJECT_ROOT, SYSTEM_ASSET_TYPES
from wah_server.schemas.assets import PathProfileCreate, PathProfileUpdate
from wah_server.schemas.copy_rules import CopyRuleCreate, CopyRuleUpdate
from wah_server.services import copy_rules, path_profiles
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
# A copy rule's action and targets can't be edited, so a change replaces the rule.
RULE_TARGETS = ("action", "asset_type", "path_profile")


def profile_section(db: Session, actor: Actor) -> Section:
    """Global path profiles by key, archived ones included."""
    stmt = select(PathProfile).where(PathProfile.project_id.is_(None))
    rows = {p.key: p for p in db.scalars(stmt)}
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


def rule_section(db: Session, actor: Actor) -> Section:
    """Active global copy rules by position."""
    rows = {str(r.position): r for r in copy_rules.list_rules(db, None)}
    return Section(
        entity="copy_rule",
        rows=rows,
        editable=["name", "match_card_format", "match_glob", "match_role"],
        create=lambda item: copy_rules.create_rule(db, actor, item),
        update=lambda row, diff: copy_rules.update_rule(
            db, actor, row.uuid, CopyRuleUpdate(**diff), None
        ),
        archive=lambda row: copy_rules.archive_rule(db, actor, row.uuid, None),
    )


def replace_retargeted_rules(section: Section, items: list[CopyRuleCreate]) -> None:
    """Archive rules whose action or targets differ, so the file's version is created."""
    for item in items:
        key = str(item.position)
        row = section.rows.get(key)
        if row is None:
            continue
        current = (row.action, row.asset_type_key, row.path_profile_key)
        if current == tuple(getattr(item, name) for name in RULE_TARGETS):
            continue
        section.archive(row)
        section.note("archive", key, " (action or target changed)")
        del section.rows[key]
