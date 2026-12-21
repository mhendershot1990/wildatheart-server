"""app settings

Revision ID: d6b38bc61366
Revises: 96bd0b1a20f6
Create Date: 2026-12-21 09:00:00.000000

Studio-wide settings that are setup data, not code. The first is the project code
template; no row is seeded, so codes stay free-typed until an admin sets one.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import wah_server.db.types

revision: str = "d6b38bc61366"
down_revision: str | None = "96bd0b1a20f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.JSON(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_settings")),
        sa.UniqueConstraint("key", name=op.f("uq_app_settings_key")),
        sa.UniqueConstraint("uuid", name=op.f("uq_app_settings_uuid")),
    )


def downgrade() -> None:
    op.drop_table("app_settings")
