"""Filing the sidecars a tool sends with a clip as an asset of their own (dev-docs/17)."""

from uuid import uuid5

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import CatalogAsset
from wah_server.schemas.catalog import AssetIn
from wah_server.services.catalog.assets import place_for, save_asset
from wah_server.services.catalog.drafts import check_draft
from wah_server.services.catalog.schema_file import Schema
from wah_server.services.catalog.schema_store import current_schema


def save_with_sidecars(db: Session, actor: Actor, message: AssetIn) -> tuple[CatalogAsset, bool]:
    """Record an asset, and its sidecars beside it. With only sidecars, they belong to its home."""
    schema = current_schema(db)
    kind = _sidecar_type(schema, message.type)
    sidecars = [file for file in message.files if file.sidecar]
    if kind is None or not sidecars:
        return save_asset(db, actor, message)
    clip_files = [file for file in message.files if not file.sidecar]
    saved = None
    if clip_files:
        saved = save_asset(db, actor, message.model_copy(update={"files": clip_files}))
    allowed = schema.types[kind].fields
    beside = AssetIn(
        id=uuid5(message.id, "sidecars"),
        type=kind,
        belongs_to=message.belongs_to,
        name=message.name,
        made_from=[message.id] if saved else [],
        fields={key: value for key, value in message.fields.items() if key in allowed},
        files=sidecars,
    )
    place = place_for(db, message, check_draft(db, schema, message))
    filed = save_asset(db, actor, beside, place)
    return saved or filed


def _sidecar_type(schema: Schema, type_key: str) -> str | None:
    """The type that follows this one around, if the studio has it."""
    for key, rule in schema.types.items():
        if rule.follows and type_key in rule.made_from:
            return key
    return None
