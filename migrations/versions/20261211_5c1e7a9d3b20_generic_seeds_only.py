"""generic seeds only

Revision ID: 5c1e7a9d3b20
Revises: 2bf2d48eddd7
Create Date: 2026-12-11 09:00:00.000000

The server seeds only generic data: asset types `ocf`/`proxy`, storage root `primary`,
the `project_root`, `ocf` and `proxy` profiles. A studio's own types, fields, profiles and
rules come from a pipeline config file (`wah-server pipeline import`).

The starter asset types `edit`, `final` and `podcast_audio` from 73b78d2ac4fa are removed
where nothing uses them and nobody edited them. Used or edited ones stay: they are the
studio's data now. Existing projects, profiles and assets are untouched.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from wah_server.db.base import new_uuid
from wah_server.db.types import UTCDateTime, utcnow

revision: str = "5c1e7a9d3b20"
down_revision: str | None = "2bf2d48eddd7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STARTERS = {"edit": "Edits", "final": "Finals", "podcast_audio": "Podcast audio"}
USED_BY = ("path_profiles", "copy_rules", "project_assets", "media_files")


def upgrade() -> None:
    unused = " AND ".join(
        f"NOT EXISTS (SELECT 1 FROM {table} t WHERE t.asset_type_id = asset_types.id)"
        for table in USED_BY
    )
    keys = ", ".join(f"'{key}'" for key in STARTERS)
    op.execute(
        f"DELETE FROM asset_types WHERE key IN ({keys}) AND version = 1"
        f" AND archived_at IS NULL AND {unused}"
    )


def downgrade() -> None:
    connection = op.get_bind()
    present = set(connection.execute(sa.text("SELECT key FROM asset_types")).scalars())
    now = utcnow()
    table = sa.table(
        "asset_types",
        *(sa.column(c) for c in ("uuid", "key", "label", "is_system", "version")),
        sa.column("created_at", UTCDateTime()),
        sa.column("updated_at", UTCDateTime()),
    )
    rows = [
        {
            "uuid": new_uuid(),
            "key": key,
            "label": label,
            "is_system": False,
            "version": 1,
            "created_at": now,
            "updated_at": now,
        }
        for key, label in STARTERS.items()
        if key not in present
    ]
    if rows:
        op.bulk_insert(table, rows)
