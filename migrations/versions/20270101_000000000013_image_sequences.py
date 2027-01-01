"""an image sequence is one file, with the frames it has

Revision ID: 000000000013
Revises: 000000000012
Create Date: 2027-01-01 13:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000000000013"
down_revision: str | None = "000000000012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("catalog_files", sa.Column("frames", sa.Text()))


def downgrade() -> None:
    op.drop_column("catalog_files", "frames")
