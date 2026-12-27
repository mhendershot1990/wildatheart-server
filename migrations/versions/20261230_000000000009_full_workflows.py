"""a Full workflow's Resolve part, waiting on its copy job

Revision ID: 000000000009
Revises: 000000000008
Create Date: 2026-12-30 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000000000009"
down_revision: str | None = "000000000008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PARTS = ("waiting", "sent", "not_sent")


def upgrade() -> None:
    part = sa.Enum(*PARTS, name="resolvepart", native_enum=False, create_constraint=True, length=32)
    with op.batch_alter_table("copy_jobs") as batch:
        batch.add_column(sa.Column("resolve_options", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("resolve_user_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("resolve_part", part, nullable=True))
        batch.add_column(sa.Column("resolve_error", sa.String(length=1000), nullable=True))
        batch.create_foreign_key(
            "fk_copy_jobs_resolve_user_id_users",
            "users",
            ["resolve_user_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch.create_index("ix_copy_jobs_resolve_part", ["resolve_part"])


def downgrade() -> None:
    with op.batch_alter_table("copy_jobs") as batch:
        batch.drop_index("ix_copy_jobs_resolve_part")
        batch.drop_constraint("fk_copy_jobs_resolve_user_id_users", type_="foreignkey")
        batch.drop_constraint("resolvepart", type_="check")
        for column in ("resolve_error", "resolve_part", "resolve_user_id", "resolve_options"):
            batch.drop_column(column)
