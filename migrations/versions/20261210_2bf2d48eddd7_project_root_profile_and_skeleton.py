"""project root profile and skeleton

Revision ID: 2bf2d48eddd7
Revises: 20adcd019485
Create Date: 2026-12-10 21:12:17.558864

Path profiles may have no asset type (folder-only profiles) and can be flagged
create_on_project_start. Seeds the reserved global profile `project_root`
(`Projects/{project_code}`, scope root, on `primary`), the template that names a new
project's folder. Existing projects keep their stored root_path.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from wah_server.db.base import new_uuid
from wah_server.db.types import UTCDateTime, utcnow


revision: str = "2bf2d48eddd7"
down_revision: str | None = "20adcd019485"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


PROJECT_ROOT = "project_root"


def upgrade() -> None:
    with op.batch_alter_table("path_profiles", schema=None) as batch_op:
        batch_op.add_column(sa.Column("create_on_project_start", sa.Boolean(), nullable=True))
        batch_op.alter_column("asset_type_id", existing_type=sa.INTEGER(), nullable=True)
    op.execute("UPDATE path_profiles SET create_on_project_start = 0")
    with op.batch_alter_table("path_profiles", schema=None) as batch_op:
        batch_op.alter_column("create_on_project_start", existing_type=sa.Boolean(), nullable=False)
    _seed_project_root()


def _seed_project_root() -> None:
    connection = op.get_bind()
    root_id = connection.execute(
        sa.text("SELECT id FROM storage_roots WHERE key = 'primary'")
    ).scalar_one()
    now = utcnow()
    profiles = sa.table(
        "path_profiles",
        *(sa.column(c) for c in ("uuid", "project_id", "key", "label", "asset_type_id")),
        *(sa.column(c) for c in ("folder_template", "version_padding", "app", "version")),
        *(sa.column(c) for c in ("storage_root_id", "scope", "create_on_project_start")),
        sa.column("created_at", UTCDateTime()),
        sa.column("updated_at", UTCDateTime()),
    )
    op.bulk_insert(
        profiles,
        [
            {
                "uuid": new_uuid(),
                "project_id": None,
                "key": PROJECT_ROOT,
                "label": "Project folder",
                "asset_type_id": None,
                "folder_template": "Projects/{project_code}",
                "version_padding": 3,
                "app": "any",
                "version": 1,
                "storage_root_id": root_id,
                "scope": "root",
                "create_on_project_start": False,
                "created_at": now,
                "updated_at": now,
            }
        ],
    )


def downgrade() -> None:
    op.execute(f"DELETE FROM path_profiles WHERE key = '{PROJECT_ROOT}' AND project_id IS NULL")
    # Other folder-only profiles can't exist without a type before this migration.
    op.execute(
        "UPDATE path_profiles SET asset_type_id = (SELECT id FROM asset_types WHERE key = 'ocf')"
        " WHERE asset_type_id IS NULL"
    )
    with op.batch_alter_table("path_profiles", schema=None) as batch_op:
        batch_op.alter_column("asset_type_id", existing_type=sa.INTEGER(), nullable=False)
        batch_op.drop_column("create_on_project_start")
