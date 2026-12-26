"""Copy rules: list, add, edit, archive (dev-docs/02 config, 03 Copy plans)."""

from typing import Any

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import CopyRule, PathProfile, Project
from wah_server.schemas.copy_rules import CopyRuleCreate, CopyRuleUpdate
from wah_server.services import audit, config_store
from wah_server.services.asset_types import get_active_type
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.project_guard import ensure_active

AUDITED_FIELDS = [
    "project_uuid",
    "position",
    "name",
    "match_card_format",
    "match_glob",
    "match_role",
    "action",
    "asset_type_key",
    "path_profile_key",
    "archived_at",
]


def list_rules(db: Session, project_uuid: str | None) -> list[CopyRule]:
    """A project's own rules, or the global ones, in evaluation order (archived hidden)."""
    project = get_by_uuid(db, Project, project_uuid) if project_uuid else None
    return sorted(config_store.rows(db, CopyRule, project), key=lambda rule: rule.position)


def effective_rules(db: Session, project: Project) -> list[CopyRule]:
    """What a plan evaluates: the project's rules first, then the global ones."""
    return list_rules(db, project.uuid) + list_rules(db, None)


def create_rule(
    db: Session, actor: Actor, data: CopyRuleCreate, project_uuid: str | None = None
) -> CopyRule:
    """Add a rule at `position` (unique within its project, or among global rules)."""
    project = get_by_uuid(db, Project, project_uuid) if project_uuid else None
    if project is not None:
        ensure_active(project)
    _ensure_position_free(db, project, data.position)
    get_active_type(db, data.asset_type)
    _ensure_profile(db, data.path_profile)
    body = data.model_dump(exclude={"position"})
    rule = config_store.add(db, CopyRule, str(data.position), body, project)
    after = audit.snapshot(rule, AUDITED_FIELDS)
    audit.record(db, actor, "copy_rule.create", rule, audit.Change(after=after))
    return rule


def update_rule(
    db: Session, actor: Actor, uuid: str, data: CopyRuleUpdate, expected_version: int | None
) -> CopyRule:
    """Edit a rule's order, name or match criteria."""
    rule = get_by_uuid(db, CopyRule, uuid)
    ensure_version(rule, expected_version)
    changes: dict[str, Any] = data.model_dump(exclude_unset=True)
    before = audit.snapshot(rule, AUDITED_FIELDS)
    position = changes.pop("position", rule.position)
    if position != rule.position:
        _ensure_position_free(db, rule.project, position)
        rule.key = str(position)
    config_store.change(db, rule, changes)
    change = audit.diff(before, audit.snapshot(rule, AUDITED_FIELDS))
    audit.record(db, actor, "copy_rule.update", rule, change)
    return rule


def archive_rule(db: Session, actor: Actor, uuid: str, expected_version: int | None) -> CopyRule:
    """Stop a rule applying to new offloads."""
    rule = get_by_uuid(db, CopyRule, uuid)
    if rule.archived_at is not None:
        return rule
    ensure_version(rule, expected_version)
    before = audit.snapshot(rule, AUDITED_FIELDS)
    rule.archived_at = utcnow()
    rule.key = str(-rule.id)  # frees its slot for a replacement rule
    db.flush()
    change = audit.diff(before, audit.snapshot(rule, AUDITED_FIELDS))
    audit.record(db, actor, "copy_rule.archive", rule, change)
    return rule


def _ensure_profile(db: Session, key: str | None) -> None:
    """Rules refer to a profile by key; plans use the project's effective profile for it."""
    if key is not None and not config_store.key_exists(db, PathProfile, key):
        raise AppError(404, "unknown_profile", f"No path profile '{key}'.", {"profile": key})


def _ensure_position_free(db: Session, project: Project | None, position: int) -> None:
    if config_store.find(db, CopyRule, str(position), project) is not None:
        raise AppError(409, "rule_position_taken", f"Another rule is at position {position}.")
