"""numbers, statuses and two kinds of links for the generic asset system; free role names

Revision ID: 000000000012
Revises: 000000000011
Create Date: 2026-12-31 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from wah_server.db.types import UTCDateTime

revision: str = "000000000012"
down_revision: str | None = "000000000011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_ROLES = ("admin", "producer", "editor", "assistant", "viewer")
OLD_FILE_COLUMNS = (
    "id, asset_id, location, path, path_key, size, checksum, verified_at, status,"
    " outside_layout, created_at, updated_at"
)


def choice(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=32)


def asset_link(column: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([column], ["catalog_assets.id"], ondelete="RESTRICT")


def replace_files(statuses: tuple[str, ...], live: str, *, size_known: bool) -> None:
    """SQLite can't change a CHECK, so the table is made again."""
    op.rename_table("catalog_files", "old_files")
    op.drop_index("ix_catalog_files_asset_id", "old_files")
    op.create_table(
        "catalog_files",
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("location", sa.String(32), nullable=False),
        sa.Column("path", sa.String(1024), nullable=False),
        sa.Column("path_key", sa.String(1024), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=not size_known),
        sa.Column("checksum", sa.String(128)),
        sa.Column("verified_at", UTCDateTime(30)),
        sa.Column("status", choice("catalogfilestatus", *statuses), nullable=False),
        sa.Column("outside_layout", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", UTCDateTime(30), nullable=False),
        sa.Column("updated_at", UTCDateTime(30), nullable=False),
        asset_link("asset_id"),
    )
    kept = ", ".join(f"'{s}'" for s in statuses)
    op.execute(
        f"INSERT INTO catalog_files ({OLD_FILE_COLUMNS})"
        f" SELECT {OLD_FILE_COLUMNS} FROM old_files WHERE status IN ({kept})"
    )
    op.drop_table("old_files")
    op.create_index("ix_catalog_files_asset_id", "catalog_files", ["asset_id"])
    op.create_index(
        f"uq_catalog_files_{live}_path",
        "catalog_files",
        ["location", "path_key"],
        unique=True,
        sqlite_where=sa.text(
            "status IN ('present', 'reserved')" if live == "live" else "status = 'present'"
        ),
    )


def upgrade() -> None:
    op.rename_table("catalog_links", "old_links")
    op.create_table(
        "catalog_links",
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("kind", choice("cataloglinkkind", "made_from", "used_in"), nullable=False),
        sa.Column("other_id", sa.Integer(), nullable=False),
        asset_link("asset_id"),
        asset_link("other_id"),
        sa.PrimaryKeyConstraint("asset_id", "kind", "other_id"),
    )
    op.execute("INSERT INTO catalog_links SELECT asset_id, 'made_from', source_id FROM old_links")
    op.drop_table("old_links")
    op.create_index("ix_catalog_links_other_id", "catalog_links", ["other_id"])

    op.drop_index("uq_catalog_files_present_path", "catalog_files")
    statuses = ("reserved", "present", "disputed", "deleted")
    replace_files(statuses, "live", size_known=False)

    with op.batch_alter_table("catalog_assets") as batch:
        status = choice("catalogassetstatus", "reserved", "active", "deleted")
        batch.add_column(sa.Column("status", status, nullable=False, server_default="active"))
        batch.add_column(sa.Column("schema_id", sa.Integer()))
        batch.add_column(sa.Column("count_key", sa.String(1024)))
        batch.add_column(sa.Column("number", sa.Integer()))
        batch.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    op.execute("UPDATE catalog_assets SET schema_id = (SELECT max(id) FROM catalog_schemas)")
    with op.batch_alter_table("catalog_assets") as batch:
        batch.alter_column("schema_id", nullable=False)
        batch.create_foreign_key(
            "fk_catalog_assets_schema_id_catalog_schemas",
            "catalog_schemas",
            ["schema_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch.create_unique_constraint("uq_catalog_assets_count_key", ["count_key", "number"])

    with op.batch_alter_table("users") as batch:
        batch.drop_constraint(op.f("ck_users_role"), type_="check")
        batch.alter_column("role", type_=sa.String(64), existing_nullable=False)


def downgrade() -> None:
    known = ", ".join(f"'{r}'" for r in OLD_ROLES)
    op.execute(f"UPDATE users SET role = 'viewer' WHERE role NOT IN ({known})")
    with op.batch_alter_table("users") as batch:
        batch.alter_column("role", type_=sa.String(32), existing_nullable=False)
        batch.create_check_constraint("role", f"role IN ({known})")

    with op.batch_alter_table("catalog_assets") as batch:
        batch.drop_constraint(op.f("ck_catalog_assets_catalogassetstatus"), type_="check")
        batch.drop_constraint("uq_catalog_assets_count_key", type_="unique")
        batch.drop_constraint("fk_catalog_assets_schema_id_catalog_schemas", type_="foreignkey")
        for column in ("version", "number", "count_key", "schema_id", "status"):
            batch.drop_column(column)

    op.drop_index("uq_catalog_files_live_path", "catalog_files")
    replace_files(("present", "disputed"), "present", size_known=True)

    op.rename_table("catalog_links", "old_links")
    op.create_table(
        "catalog_links",
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        asset_link("asset_id"),
        asset_link("source_id"),
        sa.PrimaryKeyConstraint("asset_id", "source_id"),
    )
    op.execute(
        "INSERT INTO catalog_links SELECT asset_id, other_id FROM old_links WHERE kind = 'made_from'"
    )
    op.drop_table("old_links")
    op.create_index("ix_catalog_links_source_id", "catalog_links", ["source_id"])
