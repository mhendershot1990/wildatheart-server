"""Copy rules: list, add, edit, archive (dev-docs/02 copy_rules, 03 Copy plans)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import CopyRule, PathProfile, Project
from wah_server.schemas.copy_rules import CopyRuleCreate, CopyRuleUpdate
from wah_server.services import audit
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
    scope = CopyRule.project_id.is_(None) if project is None else CopyRule.project_id == project.id
    stmt = select(CopyRule).where(scope, CopyRule.archived_at.is_(None))
    return list(db.scalars(stmt.order_by(CopyRule.position)))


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
    rule = CopyRule(
        **data.model_dump(exclude={"asset_type", "path_profile"}),
        project=project,
        asset_type=get_active_type(db, data.asset_type),
        path_profile=_profile(db, data.path_profile),
    )
    db.add(rule)
    db.flush()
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
    if changes.get("position", rule.position) != rule.position:
        _ensure_position_free(db, rule.project, changes["position"])
    before = audit.snapshot(rule, AUDITED_FIELDS)
    for field, value in changes.items():
        setattr(rule, field, value)
    db.flush()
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
    rule.position = -rule.id  # frees its slot for a replacement rule
    db.flush()
    change = audit.diff(before, audit.snapshot(rule, AUDITED_FIELDS))
    audit.record(db, actor, "copy_rule.archive", rule, change)
    return rule


def _profile(db: Session, key: str | None) -> PathProfile | None:
    """Rules refer to a profile by key; plans use the project's effective profile for it."""
    if key is None:
        return None
    profile = db.scalar(select(PathProfile).where(PathProfile.key == key).limit(1))
    if profile is None:
        raise AppError(404, "unknown_profile", f"No path profile '{key}'.", {"profile": key})
    return profile


def _ensure_position_free(db: Session, project: Project | None, position: int) -> None:
    scope = CopyRule.project_id.is_(None) if project is None else CopyRule.project_id == project.id
    if db.scalar(select(CopyRule.id).where(scope, CopyRule.position == position)) is not None:
        raise AppError(409, "rule_position_taken", f"Another rule is at position {position}.")
