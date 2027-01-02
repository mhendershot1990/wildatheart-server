"""baseline

Revision ID: 000000000015
Revises:
Create Date: 2027-01-01 17:54:04.566060
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import wah_server.db.types


revision: str = "000000000015"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# By hand: autogenerate can't see triggers.
AUDIT_APPEND_ONLY = """
CREATE TRIGGER audit_log_no_{op} BEFORE {OP} ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END
"""


def upgrade() -> None:
    op.create_table(
        "schemas",
        sa.Column("body", sa.JSON(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_schemas")),
    )
    op.create_table(
        "settings",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_settings")),
        sa.UniqueConstraint("key", name=op.f("uq_settings_key")),
        sa.UniqueConstraint("uuid", name=op.f("uq_settings_uuid")),
    )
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
        "users",
        sa.Column("username", sa.String(length=32), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=64), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("must_change_password", sa.Boolean(), nullable=False),
        sa.Column("failed_logins", sa.Integer(), nullable=False),
        sa.Column("locked_until", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("last_login_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("username", name=op.f("uq_users_username")),
        sa.UniqueConstraint("uuid", name=op.f("uq_users_uuid")),
    )
    op.create_table(
        "workstations",
        sa.Column("hostname", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column(
            "os",
            sa.Enum(
                "macos",
                "windows",
                "linux",
                name="workstationos",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("mounts", sa.JSON(), nullable=False),
        sa.Column("uses_launcher", sa.Boolean(), nullable=False),
        sa.Column("last_seen_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workstations")),
        sa.UniqueConstraint("hostname", name=op.f("uq_workstations_hostname")),
        sa.UniqueConstraint("uuid", name=op.f("uq_workstations_uuid")),
    )
    op.create_table(
        "access_tokens",
        sa.Column(
            "kind",
            sa.Enum(
                "session",
                "menubar",
                "script",
                name="tokenkind",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("workstation_id", sa.Integer(), nullable=True),
        sa.Column("expires_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("revoked_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=True),
        sa.Column("key_prefix", sa.String(length=8), nullable=True),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("last_used_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("ip", sa.String(length=45), nullable=True),
        sa.Column("user_agent", sa.String(length=300), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.CheckConstraint(
            "(kind = 'session') = (key_prefix IS NULL) AND (kind = 'session') = (name IS NULL)",
            name=op.f("ck_access_tokens_only_keys_are_named"),
        ),
        sa.CheckConstraint(
            "kind != 'session' OR expires_at IS NOT NULL",
            name=op.f("ck_access_tokens_sessions_expire"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_access_tokens_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workstation_id"],
            ["workstations.id"],
            name=op.f("fk_access_tokens_workstation_id_workstations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_tokens")),
        sa.UniqueConstraint("key_prefix", name=op.f("uq_access_tokens_key_prefix")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_access_tokens_token_hash")),
        sa.UniqueConstraint("uuid", name=op.f("uq_access_tokens_uuid")),
    )
    with op.batch_alter_table("access_tokens", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_access_tokens_user_id"), ["user_id"], unique=False)

    op.create_table(
        "assets",
        sa.Column("type", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "reserved",
                "active",
                "deleted",
                name="assetstatus",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("home_id", sa.Integer(), nullable=True),
        sa.Column("schema_id", sa.Integer(), nullable=False),
        sa.Column("location", sa.String(length=32), nullable=True),
        sa.Column("folder", sa.String(length=1024), nullable=True),
        sa.Column("unique_key", sa.String(length=1024), nullable=True),
        sa.Column("count_key", sa.String(length=1024), nullable=True),
        sa.Column("number", sa.Integer(), nullable=True),
        sa.Column("path_name", sa.String(length=64), nullable=True),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["home_id"], ["assets.id"], name=op.f("fk_assets_home_id_assets"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["schema_id"],
            ["schemas.id"],
            name=op.f("fk_assets_schema_id_schemas"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assets")),
        sa.UniqueConstraint("count_key", "number", name=op.f("uq_assets_count_key")),
        sa.UniqueConstraint("type", "unique_key", name=op.f("uq_assets_type")),
        sa.UniqueConstraint("uuid", name=op.f("uq_assets_uuid")),
    )
    with op.batch_alter_table("assets", schema=None) as batch_op:
        batch_op.create_index("ix_assets_home_id_type", ["home_id", "type"], unique=False)

    op.create_table(
        "software_releases",
        sa.Column(
            "package",
            sa.Enum(
                "launcher",
                "resolve_plugin",
                name="softwarepackage",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("artifact_name", sa.String(length=255), nullable=False),
        sa.Column("nas_relative_path", sa.String(length=500), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("min_server_api", sa.String(length=16), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "available",
                "promoted",
                "retired",
                name="softwarestatus",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("promoted_by", sa.Integer(), nullable=True),
        sa.Column("promoted_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("synced_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["promoted_by"],
            ["users.id"],
            name=op.f("fk_software_releases_promoted_by_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_software_releases")),
        sa.UniqueConstraint("package", "version", name="uq_software_releases_package_version"),
        sa.UniqueConstraint("uuid", name=op.f("uq_software_releases_uuid")),
    )
    with op.batch_alter_table("software_releases", schema=None) as batch_op:
        batch_op.create_index(
            "uq_software_releases_promoted",
            ["package"],
            unique=True,
            sqlite_where=sa.text("status = 'promoted'"),
        )

    op.create_table(
        "asset_files",
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("location", sa.String(length=32), nullable=False),
        sa.Column("path", sa.String(length=1024), nullable=False),
        sa.Column("path_key", sa.String(length=1024), nullable=False),
        sa.Column("frames", sa.Text(), nullable=True),
        sa.Column("size", sa.BigInteger(), nullable=True),
        sa.Column("checksum", sa.String(length=128), nullable=True),
        sa.Column("verified_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "reserved",
                "present",
                "disputed",
                "deleted",
                name="filestatus",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("outside_layout", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["assets.id"],
            name=op.f("fk_asset_files_asset_id_assets"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_files")),
    )
    with op.batch_alter_table("asset_files", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_asset_files_asset_id"), ["asset_id"], unique=False)
        batch_op.create_index(
            "uq_asset_files_live_path",
            ["location", "path_key"],
            unique=True,
            sqlite_where=sa.text("status IN ('present', 'reserved')"),
        )

    op.create_table(
        "asset_links",
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "made_from",
                "used_in",
                name="linkkind",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("other_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["assets.id"],
            name=op.f("fk_asset_links_asset_id_assets"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["other_id"],
            ["assets.id"],
            name=op.f("fk_asset_links_other_id_assets"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("asset_id", "kind", "other_id", name=op.f("pk_asset_links")),
    )
    with op.batch_alter_table("asset_links", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_asset_links_other_id"), ["other_id"], unique=False)

    op.create_table(
        "audit_log",
        sa.Column("occurred_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("actor_api_key_id", sa.Integer(), nullable=True),
        sa.Column("actor_label", sa.String(length=100), nullable=False),
        sa.Column("workstation_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_uuid", sa.String(length=36), nullable=True),
        sa.Column("before_json", sa.JSON(), nullable=True),
        sa.Column("after_json", sa.JSON(), nullable=True),
        sa.Column("request_id", sa.String(length=36), nullable=True),
        sa.Column("ip", sa.String(length=45), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["actor_api_key_id"],
            ["access_tokens.id"],
            name=op.f("fk_audit_log_actor_api_key_id_access_tokens"),
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"], ["users.id"], name=op.f("fk_audit_log_actor_user_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["workstation_id"],
            ["workstations.id"],
            name=op.f("fk_audit_log_workstation_id_workstations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_log")),
    )
    with op.batch_alter_table("audit_log", schema=None) as batch_op:
        batch_op.create_index("ix_audit_log_actor", ["actor_user_id", "occurred_at"], unique=False)
        batch_op.create_index("ix_audit_log_entity", ["entity_type", "entity_uuid"], unique=False)
        batch_op.create_index(batch_op.f("ix_audit_log_occurred_at"), ["occurred_at"], unique=False)
    for op_name in ("UPDATE", "DELETE"):
        op.execute(AUDIT_APPEND_ONLY.format(op=op_name.lower(), OP=op_name))


def downgrade() -> None:
    with op.batch_alter_table("audit_log", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_audit_log_occurred_at"))
        batch_op.drop_index("ix_audit_log_entity")
        batch_op.drop_index("ix_audit_log_actor")

    op.drop_table("audit_log")
    with op.batch_alter_table("asset_links", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_asset_links_other_id"))

    op.drop_table("asset_links")
    with op.batch_alter_table("asset_files", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_asset_files_live_path", sqlite_where=sa.text("status IN ('present', 'reserved')")
        )
        batch_op.drop_index(batch_op.f("ix_asset_files_asset_id"))

    op.drop_table("asset_files")
    with op.batch_alter_table("software_releases", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_software_releases_promoted", sqlite_where=sa.text("status = 'promoted'")
        )

    op.drop_table("software_releases")
    with op.batch_alter_table("assets", schema=None) as batch_op:
        batch_op.drop_index("ix_assets_home_id_type")

    op.drop_table("assets")
    with op.batch_alter_table("access_tokens", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_access_tokens_user_id"))

    op.drop_table("access_tokens")
    op.drop_table("workstations")
    op.drop_table("users")
    op.drop_table("storage_roots")
    op.drop_table("settings")
    op.drop_table("schemas")
