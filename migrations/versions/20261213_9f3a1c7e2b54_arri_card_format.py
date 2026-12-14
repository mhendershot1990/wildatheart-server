"""arri card format

Revision ID: 9f3a1c7e2b54
Revises: cc6d00cb9be7
Create Date: 2026-12-13 20:00:00.000000

ARRIRAW cards (.ari/.arx frame sequences) get their own `card_format`, so rolls and copy
rules can say `arri` (dev-docs/03 Grouping files into clips).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9f3a1c7e2b54"
down_revision: str | None = "cc6d00cb9be7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = ["red", "sony_xavc", "sony_xocn", "braw", "canon", "generic"]
NEW = ["red", "sony_xavc", "sony_xocn", "braw", "canon", "arri", "generic"]
COLUMNS = [("rolls", "card_format", False), ("copy_rules", "match_card_format", True)]


def _enum(values: list[str]) -> sa.Enum:
    return sa.Enum(*values, name="cardformat", native_enum=False, create_constraint=True, length=32)


def _change(old: list[str], new: list[str]) -> None:
    for table, column, nullable in COLUMNS:
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                column, type_=_enum(new), existing_type=_enum(old), existing_nullable=nullable
            )


def upgrade() -> None:
    _change(OLD, NEW)


def downgrade() -> None:
    op.execute("UPDATE rolls SET card_format = 'generic' WHERE card_format = 'arri'")
    op.execute("UPDATE copy_rules SET match_card_format = NULL WHERE match_card_format = 'arri'")
    _change(NEW, OLD)
