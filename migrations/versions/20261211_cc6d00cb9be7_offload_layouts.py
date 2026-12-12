"""offload layouts

Revision ID: cc6d00cb9be7
Revises: e82e134e7c1f
Create Date: 2026-12-11 15:42:56.900143

An offload copies either by the copy rules (`rules`, what every existing offload did) or in
the source's own structure under the project root (`as_is`, optionally in `as_is_folder`).
`excluded_paths` lists card files or folders the user chose not to copy.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "cc6d00cb9be7"
down_revision: str | None = "e82e134e7c1f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("offloads", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "layout",
                sa.Enum(
                    "rules",
                    "as_is",
                    name="offloadlayout",
                    native_enum=False,
                    create_constraint=True,
                    length=32,
                ),
                server_default="rules",
                nullable=False,
            )
        )
        batch_op.add_column(sa.Column("as_is_folder", sa.String(length=500), nullable=True))
        batch_op.add_column(
            sa.Column("excluded_paths", sa.JSON(), server_default="[]", nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("offloads", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("ck_offloads_offloadlayout"), type_="check")
        batch_op.drop_column("excluded_paths")
        batch_op.drop_column("as_is_folder")
        batch_op.drop_column("layout")
