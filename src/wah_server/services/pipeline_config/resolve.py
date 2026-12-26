"""Import sections for render presets (dev-docs/03 Import)."""

from typing import Any

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import RenderPreset
from wah_server.schemas.resolve_config import PresetUpdate
from wah_server.services import render_presets
from wah_server.services.pipeline_config.keyed import Section


def preset_section(db: Session, actor: Actor) -> Section:
    """Render presets by key. A preset file is uploaded separately and isn't in the file."""
    rows = {p.key: p for p in render_presets.list_presets(db, include_archived=True)}
    return Section(
        entity="render_preset",
        rows=rows,
        editable=["label", "resolve_preset_name"],
        create=lambda item: render_presets.create_preset(db, actor, item),
        update=lambda row, diff: render_presets.update_preset(
            db, actor, row.uuid, PresetUpdate(**diff), None
        ),
        archive=lambda row: render_presets.archive_preset(db, actor, row.uuid, None),
    )


def export_preset(row: RenderPreset) -> Any:
    return {
        "key": row.key,
        "label": row.label,
        "resolve_preset_name": row.resolve_preset_name,
    }
