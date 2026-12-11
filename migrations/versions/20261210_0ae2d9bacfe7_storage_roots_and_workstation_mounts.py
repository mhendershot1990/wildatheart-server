"""storage roots and workstation mounts

Revision ID: 0ae2d9bacfe7
Revises: 76745e07596b
Create Date: 2026-12-10 20:40:28.039266

Adds `storage_roots` (seeded with the generic `primary` root) and `workstation_mounts`.
Every workstation's `nas_mount_path` becomes its `primary` mount, and every existing project,
path profile and project asset is placed on `primary`, so no path changes.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import wah_server.db.types
from wah_server.db.base import new_uuid
from wah_server.db.types import utcnow

revision: str = "0ae2d9bacfe7"
down_revision: str | None = "76745e07596b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRIMARY = "primary"


def upgrade() -> None:
    op.create_table(
        "storage_roots",
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("archived_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_storage_roots")),
        sa.UniqueConstraint("key", name=op.f("uq_storage_roots_key")),
        sa.UniqueConstraint("uuid", name=op.f("uq_storage_roots_uuid")),
    )
    op.create_table(
        "workstation_mounts",
        sa.Column("workstation_id", sa.Integer(), nullable=False),
        sa.Column("storage_root_id", sa.Integer(), nullable=False),
        sa.Column("mount_path", sa.String(length=500), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["storage_root_id"],
            ["storage_roots.id"],
            name=op.f("fk_workstation_mounts_storage_root_id_storage_roots"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workstation_id"],
            ["workstations.id"],
            name=op.f("fk_workstation_mounts_workstation_id_workstations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workstation_mounts")),
        sa.UniqueConstraint(
            "workstation_id", "storage_root_id", name="uq_workstation_mounts_station_root"
        ),
    )
    with op.batch_alter_table("workstation_mounts", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_workstation_mounts_workstation_id"), ["workstation_id"], unique=False
        )
    root_id = _seed_primary()
    _add_root_columns(root_id)


def _seed_primary() -> int:
    now = utcnow()
    roots = sa.table(
        "storage_roots",
        *(sa.column(c) for c in ("uuid", "key", "label", "description", "version")),
        sa.column("created_at", wah_server.db.types.UTCDateTime()),
        sa.column("updated_at", wah_server.db.types.UTCDateTime()),
    )
    op.bulk_insert(
        roots,
        [
            {
                "uuid": new_uuid(),
                "key": PRIMARY,
                "label": "Primary storage",
                "description": "The main shared storage. Workstations' NAS mount path.",
                "version": 1,
                "created_at": now,
                "updated_at": now,
            }
        ],
    )
    connection = op.get_bind()
    root_id = connection.execute(
        sa.text("SELECT id FROM storage_roots WHERE key = :k"), {"k": PRIMARY}
    ).scalar_one()
    connection.execute(
        sa.text(
            "INSERT INTO workstation_mounts (workstation_id, storage_root_id, mount_path,"
            " created_at, updated_at) SELECT id, :root, nas_mount_path, :now, :now"
            " FROM workstations"
        ),
        {"root": root_id, "now": wah_server.db.types.UTCDateTime().process_bind_param(now, None)},
    )
    return root_id


def _add_root_columns(root_id: int) -> None:
    """Add the columns nullable, fill them in, then make them NOT NULL."""
    with op.batch_alter_table("path_profiles", schema=None) as batch_op:
        batch_op.add_column(sa.Column("storage_root_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("scope", sa.String(length=32), nullable=True))
    with op.batch_alter_table("project_assets", schema=None) as batch_op:
        batch_op.add_column(sa.Column("storage_root_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("root_relative_path", sa.String(length=1500), nullable=True))
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.add_column(sa.Column("storage_root_id", sa.Integer(), nullable=True))

    connection = op.get_bind()
    params = {"root": root_id}
    connection.execute(
        sa.text("UPDATE path_profiles SET storage_root_id = :root, scope = 'project'"), params
    )
    connection.execute(sa.text("UPDATE projects SET storage_root_id = :root"), params)
    connection.execute(
        sa.text(
            "UPDATE project_assets SET storage_root_id = :root, root_relative_path ="
            " (SELECT p.root_path FROM projects p WHERE p.id = project_assets.project_id)"
            " || '/' || relative_path"
        ),
        params,
    )

    with op.batch_alter_table("path_profiles", schema=None) as batch_op:
        batch_op.alter_column("storage_root_id", existing_type=sa.Integer(), nullable=False)
        batch_op.alter_column(
            "scope",
            existing_type=sa.String(length=32),
            type_=sa.Enum(
                "project",
                "root",
                name="profilescope",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        )
        batch_op.create_foreign_key(
            batch_op.f("fk_path_profiles_storage_root_id_storage_roots"),
            "storage_roots",
            ["storage_root_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    with op.batch_alter_table("project_assets", schema=None) as batch_op:
        batch_op.alter_column("storage_root_id", existing_type=sa.Integer(), nullable=False)
        batch_op.alter_column(
            "root_relative_path", existing_type=sa.String(length=1500), nullable=False
        )
        batch_op.create_foreign_key(
            batch_op.f("fk_project_assets_storage_root_id_storage_roots"),
            "storage_roots",
            ["storage_root_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.alter_column("storage_root_id", existing_type=sa.Integer(), nullable=False)
        batch_op.drop_constraint(batch_op.f("uq_projects_root_path"), type_="unique")
        batch_op.create_unique_constraint(
            "uq_projects_storage_root_path", ["storage_root_id", "root_path"]
        )
        batch_op.create_foreign_key(
            batch_op.f("fk_projects_storage_root_id_storage_roots"),
            "storage_roots",
            ["storage_root_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    # Projects on other roots would collide once root_path is globally unique again; the
    # downgrade then fails loudly rather than silently merging them.
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.drop_constraint(
            batch_op.f("fk_projects_storage_root_id_storage_roots"), type_="foreignkey"
        )
        batch_op.drop_constraint("uq_projects_storage_root_path", type_="unique")
        batch_op.create_unique_constraint(batch_op.f("uq_projects_root_path"), ["root_path"])
        batch_op.drop_column("storage_root_id")

    with op.batch_alter_table("project_assets", schema=None) as batch_op:
        batch_op.drop_constraint(
            batch_op.f("fk_project_assets_storage_root_id_storage_roots"), type_="foreignkey"
        )
        batch_op.drop_column("root_relative_path")
        batch_op.drop_column("storage_root_id")

    with op.batch_alter_table("path_profiles", schema=None) as batch_op:
        batch_op.drop_constraint(
            batch_op.f("fk_path_profiles_storage_root_id_storage_roots"), type_="foreignkey"
        )
        batch_op.drop_constraint(batch_op.f("ck_path_profiles_profilescope"), type_="check")
        batch_op.drop_column("scope")
        batch_op.drop_column("storage_root_id")

    with op.batch_alter_table("workstation_mounts", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_workstation_mounts_workstation_id"))

    op.drop_table("workstation_mounts")
    op.drop_table("storage_roots")
