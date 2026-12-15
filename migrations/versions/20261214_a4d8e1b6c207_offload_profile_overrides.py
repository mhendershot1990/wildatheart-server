"""offload profile overrides

Revision ID: a4d8e1b6c207
Revises: 9f3a1c7e2b54
Create Date: 2026-12-14 12:00:00.000000

`offloads.profile_overrides` maps card files or folders to the path profile the user picked
for them in the launcher; it replaces the copy rules for those clips in that offload only.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a4d8e1b6c207"
down_revision: str | None = "9f3a1c7e2b54"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("offloads", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("profile_overrides", sa.JSON(), server_default="{}", nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("offloads", schema=None) as batch_op:
        batch_op.drop_column("profile_overrides")
