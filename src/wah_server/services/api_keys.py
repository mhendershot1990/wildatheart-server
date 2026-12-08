"""Creating and revoking API keys (dev-docs/05 Tools)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.permissions import KNOWN_SCOPES
from wah_server.auth.principal import Actor
from wah_server.auth.tokens import new_api_key
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import ApiKey, Workstation
from wah_server.schemas.admin import ApiKeyCreate
from wah_server.services import audit
from wah_server.services.common import get_by_uuid


def list_api_keys(db: Session) -> list[ApiKey]:
    return list(db.scalars(select(ApiKey).order_by(ApiKey.created_at.desc())))


def create_api_key(db: Session, actor: Actor, data: ApiKeyCreate) -> tuple[ApiKey, str]:
    """Create a key; returns it with the full secret, which is never stored or shown again."""
    unknown = set(data.scopes) - KNOWN_SCOPES
    if unknown:
        raise AppError(422, "unknown_scope", "Unknown scopes.", {"scopes": sorted(unknown)})
    workstation = (
        get_by_uuid(db, Workstation, data.workstation_uuid) if data.workstation_uuid else None
    )
    if actor.user_id is None:
        raise AppError(403, "forbidden", "API keys can only be created by a person.")
    secret = new_api_key()
    key = ApiKey(
        name=data.name,
        kind=data.kind,
        scopes=sorted(set(data.scopes)),
        key_prefix=secret.prefix,
        key_hash=secret.key_hash,
        workstation=workstation,
        created_by=actor.user_id,
        expires_at=data.expires_at,
    )
    db.add(key)
    db.flush()
    after = audit.snapshot(key, ["name", "kind", "key_prefix", "scopes", "workstation_uuid"])
    audit.record(db, actor, "api_key.create", key, audit.Change(after=after))
    return key, secret.full_key


def revoke_api_key(db: Session, actor: Actor, uuid: str) -> ApiKey:
    key = get_by_uuid(db, ApiKey, uuid)
    if key.revoked_at is None:
        key.revoked_at = utcnow()
        audit.record(db, actor, "api_key.revoke", key)
    return key
