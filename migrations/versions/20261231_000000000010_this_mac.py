"""workstations the launcher sets up for itself

Revision ID: 000000000010
Revises: 000000000009
Create Date: 2026-12-31 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000000000010"
down_revision: str | None = "000000000009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("workstations") as batch:
        batch.add_column(
            sa.Column("uses_launcher", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("workstations") as batch:
        batch.drop_column("uses_launcher")
