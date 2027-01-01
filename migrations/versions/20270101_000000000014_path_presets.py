"""paths people make in a program or project, and the one an asset uses

Revision ID: 000000000014
Revises: 000000000013
Create Date: 2027-01-01 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000000000014"
down_revision: str | None = "000000000013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("catalog_assets", sa.Column("paths", sa.JSON()))
    op.add_column("catalog_assets", sa.Column("path_name", sa.String(64)))


def downgrade() -> None:
    op.drop_column("catalog_assets", "path_name")
    op.drop_column("catalog_assets", "paths")
