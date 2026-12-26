"""asset tags

Revision ID: 000000000002
Revises: 000000000001
Create Date: 2026-12-26 04:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from wah_server.db.base import new_uuid
from wah_server.db.types import utcnow


revision: str = "000000000002"
down_revision: str | None = "000000000001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TYPE_ID = "(SELECT id FROM asset_types WHERE key = '{key}')"
SIDECAR, OCF = TYPE_ID.format(key="ocf_sidecar"), TYPE_ID.format(key="ocf")


def upgrade() -> None:
    _add_sidecar_type()
    _set_layouts("rules", "sort", "as_is")
    _swap_json_column("profile_overrides", "tags")
    with op.batch_alter_table("assets") as batch:
        batch.add_column(sa.Column("roll", sa.String(length=64), nullable=True))
        batch.alter_column("asset_type_id", existing_type=sa.Integer(), nullable=True)
    with op.batch_alter_table("asset_files") as batch:
        batch.alter_column("asset_type_id", existing_type=sa.Integer(), nullable=True)
    op.execute("UPDATE assets SET roll = (SELECT name FROM offloads WHERE id = assets.offload_id)")
    op.execute(
        f"UPDATE asset_files SET asset_type_id = {SIDECAR}"
        f" WHERE role = 'sidecar' AND asset_type_id = {OCF}"
    )


def downgrade() -> None:
    op.execute(f"UPDATE asset_files SET asset_type_id = {OCF} WHERE asset_type_id = {SIDECAR}")
    for table in ("asset_files", "assets"):
        op.execute(f"UPDATE {table} SET asset_type_id = {OCF} WHERE asset_type_id IS NULL")
    op.execute(f"UPDATE assets SET asset_type_id = {OCF} WHERE asset_type_id = {SIDECAR}")
    op.execute("DELETE FROM asset_types WHERE key = 'ocf_sidecar'")
    with op.batch_alter_table("asset_files") as batch:
        batch.alter_column("asset_type_id", existing_type=sa.Integer(), nullable=False)
    with op.batch_alter_table("assets") as batch:
        batch.alter_column("asset_type_id", existing_type=sa.Integer(), nullable=False)
        batch.drop_column("roll")
    _swap_json_column("tags", "profile_overrides")
    op.execute("UPDATE offloads SET layout = 'as_is' WHERE layout = 'sort'")
    _set_layouts("rules", "as_is")


def _add_sidecar_type() -> None:
    now = utcnow().isoformat(timespec="milliseconds").replace("+00:00", "Z")
    op.execute(
        sa.text(
            "INSERT INTO asset_types (key, label, is_system, uuid, created_at, updated_at, version)"
            " VALUES ('ocf_sidecar', 'OCF sidecar', 1, :uuid, :now, :now, 1)"
        ).bindparams(uuid=new_uuid(), now=now)
    )


def _set_layouts(*layouts: str) -> None:
    allowed = ", ".join(f"'{layout}'" for layout in layouts)
    with op.batch_alter_table("offloads") as batch:
        batch.drop_constraint("offloadlayout", type_="check")
        batch.create_check_constraint("offloadlayout", f"layout IN ({allowed})")


def _swap_json_column(old: str, new: str) -> None:
    """Replace the column, and its key in the details kept of an earlier attempt."""
    with op.batch_alter_table("offloads") as batch:
        batch.add_column(sa.Column(new, sa.JSON(), nullable=False, server_default="{}"))
        batch.drop_column(old)
    with op.batch_alter_table("offloads") as batch:
        batch.alter_column(new, existing_type=sa.JSON(), server_default=None)
    op.execute(
        f"UPDATE offloads SET previous_attempt = json_set("
        f"json_remove(previous_attempt, '$.{old}'), '$.{new}', json('{{}}'))"
        " WHERE json_type(previous_attempt) = 'object'"
    )
