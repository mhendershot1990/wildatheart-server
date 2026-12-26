"""baseline

Revision ID: 000000000001
Revises:
Create Date: 2026-12-25 18:00:42.910388
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import wah_server.db.types
from wah_server.db.base import new_uuid
from wah_server.db.types import utcnow


revision: str = "000000000001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.JSON(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_settings")),
        sa.UniqueConstraint("key", name=op.f("uq_app_settings_key")),
        sa.UniqueConstraint("uuid", name=op.f("uq_app_settings_uuid")),
    )
    op.create_table(
        "asset_types",
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("is_system", sa.Boolean(), nullable=False),
        sa.Column("archived_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset_types")),
        sa.UniqueConstraint("key", name=op.f("uq_asset_types_key")),
        sa.UniqueConstraint("uuid", name=op.f("uq_asset_types_uuid")),
    )
    op.create_table(
        "file_type_lists",
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("entries", sa.JSON(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_file_type_lists")),
        sa.UniqueConstraint("kind", name=op.f("uq_file_type_lists_kind")),
        sa.UniqueConstraint("uuid", name=op.f("uq_file_type_lists_uuid")),
    )
    op.create_table(
        "job_recipes",
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("archived_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_recipes")),
        sa.UniqueConstraint("key", name=op.f("uq_job_recipes_key")),
        sa.UniqueConstraint("uuid", name=op.f("uq_job_recipes_uuid")),
    )
    op.create_table(
        "project_fields",
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column(
            "field_type",
            sa.Enum(
                "text",
                "date",
                "choice",
                "number",
                name="fieldtype",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.Column("pattern", sa.String(length=200), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("group_key", sa.String(length=32), nullable=True),
        sa.Column("group_label", sa.String(length=100), nullable=True),
        sa.Column("archived_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_fields")),
        sa.UniqueConstraint("key", name=op.f("uq_project_fields_key")),
        sa.UniqueConstraint("uuid", name=op.f("uq_project_fields_uuid")),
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
        sa.Column(
            "role",
            sa.Enum(
                "admin",
                "producer",
                "editor",
                "assistant",
                "viewer",
                name="role",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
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
        sa.Column("nas_mount_path", sa.String(length=500), nullable=False),
        sa.Column("is_render_node", sa.Boolean(), nullable=False),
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
        "api_keys",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "copy_agent",
                "resolve_worker",
                "menubar",
                "script",
                name="apikeykind",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("key_prefix", sa.String(length=8), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("workstation_id", sa.Integer(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("last_used_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("expires_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("revoked_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_api_keys_created_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["workstation_id"],
            ["workstations.id"],
            name=op.f("fk_api_keys_workstation_id_workstations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_api_keys")),
        sa.UniqueConstraint("key_prefix", name=op.f("uq_api_keys_key_prefix")),
        sa.UniqueConstraint("uuid", name=op.f("uq_api_keys_uuid")),
    )
    op.create_table(
        "project_field_groups",
        sa.Column("field_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("archived_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["field_id"],
            ["project_fields.id"],
            name=op.f("fk_project_field_groups_field_id_project_fields"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_field_groups")),
        sa.UniqueConstraint("field_id", "code", name="uq_project_field_groups_field_code"),
        sa.UniqueConstraint("uuid", name=op.f("uq_project_field_groups_uuid")),
    )
    op.create_table(
        "projects",
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("client", sa.String(length=200), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "active",
                "archived",
                "deleted",
                name="projectstatus",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("storage_root_id", sa.Integer(), nullable=False),
        sa.Column("root_path", sa.String(length=500), nullable=False),
        sa.Column("default_fps", sa.String(length=20), nullable=True),
        sa.Column("required_copies", sa.Integer(), nullable=False),
        sa.Column("destination_template", sa.String(length=500), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("archived_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("deleted_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("required_copies >= 1", name=op.f("ck_projects_required_copies_min")),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_projects_created_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["storage_root_id"],
            ["storage_roots.id"],
            name=op.f("fk_projects_storage_root_id_storage_roots"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_projects")),
        sa.UniqueConstraint("code", name=op.f("uq_projects_code")),
        sa.UniqueConstraint("storage_root_id", "root_path", name="uq_projects_storage_root_path"),
        sa.UniqueConstraint("uuid", name=op.f("uq_projects_uuid")),
    )
    op.create_table(
        "render_presets",
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("resolve_preset_name", sa.String(length=200), nullable=False),
        sa.Column("asset_type_id", sa.Integer(), nullable=False),
        sa.Column("path_profile", sa.String(length=64), nullable=False),
        sa.Column("link_as_proxy", sa.Boolean(), nullable=False),
        sa.Column("preset_file", sa.LargeBinary(), nullable=True),
        sa.Column("preset_file_name", sa.String(length=200), nullable=True),
        sa.Column("preset_file_sha256", sa.String(length=64), nullable=True),
        sa.Column("archived_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_type_id"],
            ["asset_types.id"],
            name=op.f("fk_render_presets_asset_type_id_asset_types"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_render_presets")),
        sa.UniqueConstraint("key", name=op.f("uq_render_presets_key")),
        sa.UniqueConstraint("uuid", name=op.f("uq_render_presets_uuid")),
    )
    op.create_table(
        "sessions",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("workstation_id", sa.Integer(), nullable=True),
        sa.Column("ip", sa.String(length=45), nullable=True),
        sa.Column("user_agent", sa.String(length=300), nullable=True),
        sa.Column("expires_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("revoked_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_sessions_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["workstation_id"],
            ["workstations.id"],
            name=op.f("fk_sessions_workstation_id_workstations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sessions")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_sessions_token_hash")),
    )
    with op.batch_alter_table("sessions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_sessions_user_id"), ["user_id"], unique=False)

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
            ["api_keys.id"],
            name=op.f("fk_audit_log_actor_api_key_id_api_keys"),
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

    op.create_table(
        "cameras",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=20), nullable=False),
        sa.Column("make", sa.String(length=100), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("serial", sa.String(length=100), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_cameras_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cameras")),
        sa.UniqueConstraint("project_id", "label", name="uq_cameras_project_label"),
        sa.UniqueConstraint("uuid", name=op.f("uq_cameras_uuid")),
    )
    op.create_table(
        "path_profiles",
        sa.Column("project_id", sa.Integer(), nullable=True),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("asset_type_id", sa.Integer(), nullable=True),
        sa.Column("folder_template", sa.String(length=500), nullable=False),
        sa.Column("filename_template", sa.String(length=200), nullable=True),
        sa.Column("version_padding", sa.Integer(), nullable=False),
        sa.Column(
            "app",
            sa.Enum(
                "launcher",
                "resolve",
                "any",
                name="profileapp",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("storage_root_id", sa.Integer(), nullable=False),
        sa.Column(
            "scope",
            sa.Enum(
                "project",
                "root",
                name="profilescope",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("create_on_project_start", sa.Boolean(), nullable=False),
        sa.Column("archived_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_type_id"],
            ["asset_types.id"],
            name=op.f("fk_path_profiles_asset_type_id_asset_types"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_path_profiles_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["storage_root_id"],
            ["storage_roots.id"],
            name=op.f("fk_path_profiles_storage_root_id_storage_roots"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_path_profiles")),
        sa.UniqueConstraint("project_id", "key", name="uq_path_profiles_project_key"),
        sa.UniqueConstraint("uuid", name=op.f("uq_path_profiles_uuid")),
    )
    with op.batch_alter_table("path_profiles", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_path_profiles_project_id"), ["project_id"], unique=False
        )
        batch_op.create_index(
            "uq_path_profiles_global_key",
            ["key"],
            unique=True,
            sqlite_where=sa.text("project_id IS NULL"),
        )

    op.create_table(
        "project_field_options",
        sa.Column("field_id", sa.Integer(), nullable=False),
        sa.Column("value", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("attributes", sa.JSON(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=True),
        sa.Column("archived_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["field_id"],
            ["project_fields.id"],
            name=op.f("fk_project_field_options_field_id_project_fields"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["project_field_groups.id"],
            name=op.f("fk_project_field_options_group_id_project_field_groups"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_field_options")),
        sa.UniqueConstraint("field_id", "value", name="uq_project_field_options_field_value"),
        sa.UniqueConstraint("uuid", name=op.f("uq_project_field_options_uuid")),
    )
    op.create_table(
        "resolve_projects",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "local",
                "cloud",
                name="resolveprojectkind",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("is_main", sa.Boolean(), nullable=False),
        sa.Column("project_name", sa.String(length=200), nullable=False),
        sa.Column("create_if_missing", sa.Boolean(), nullable=False),
        sa.Column(
            "db_type",
            sa.Enum(
                "disk",
                "postgresql",
                name="resolvedbtype",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("db_name", sa.String(length=100), nullable=True),
        sa.Column("db_ip", sa.String(length=100), nullable=True),
        sa.Column("folder_path", sa.String(length=500), nullable=True),
        sa.Column("cloud_media_profile", sa.String(length=64), nullable=True),
        sa.Column(
            "cloud_sync_mode",
            sa.Enum(
                "none",
                "proxy_only",
                "proxy_and_orig",
                name="cloudsyncmode",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("cloud_is_collab", sa.Boolean(), nullable=False),
        sa.Column("archived_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_resolve_projects_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resolve_projects")),
        sa.UniqueConstraint("project_id", "key", name="uq_resolve_projects_project_key"),
        sa.UniqueConstraint("uuid", name=op.f("uq_resolve_projects_uuid")),
    )
    with op.batch_alter_table("resolve_projects", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_resolve_projects_project_id"), ["project_id"], unique=False
        )
        batch_op.create_index(
            "uq_resolve_projects_main",
            ["project_id"],
            unique=True,
            sqlite_where=sa.text("is_main = 1 AND archived_at IS NULL"),
        )

    op.create_table(
        "shoot_days",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("day_number", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=True),
        sa.Column("unit", sa.String(length=50), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=True),
        sa.Column("notes", sa.String(length=2000), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_shoot_days_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shoot_days")),
        sa.UniqueConstraint(
            "project_id", "day_number", "unit", name="uq_shoot_days_project_day_unit"
        ),
        sa.UniqueConstraint("uuid", name=op.f("uq_shoot_days_uuid")),
    )
    op.create_table(
        "copy_rules",
        sa.Column("project_id", sa.Integer(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column(
            "match_card_format",
            sa.Enum(
                "red",
                "sony_xavc",
                "sony_xocn",
                "braw",
                "canon",
                "arri",
                "generic",
                name="cardformat",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("match_glob", sa.String(length=300), nullable=True),
        sa.Column(
            "match_role",
            sa.Enum(
                "essence",
                "sidecar",
                "audio",
                "still",
                "system",
                "other",
                name="filerole",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column(
            "action",
            sa.Enum(
                "copy",
                "skip",
                "in_place",
                name="planaction",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("asset_type_id", sa.Integer(), nullable=False),
        sa.Column("path_profile_id", sa.Integer(), nullable=True),
        sa.Column("archived_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_type_id"],
            ["asset_types.id"],
            name=op.f("fk_copy_rules_asset_type_id_asset_types"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["path_profile_id"],
            ["path_profiles.id"],
            name=op.f("fk_copy_rules_path_profile_id_path_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_copy_rules_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_copy_rules")),
        sa.UniqueConstraint("project_id", "position", name="uq_copy_rules_project_position"),
        sa.UniqueConstraint("uuid", name=op.f("uq_copy_rules_uuid")),
    )
    with op.batch_alter_table("copy_rules", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_copy_rules_project_id"), ["project_id"], unique=False)
        batch_op.create_index(
            "uq_copy_rules_global_position",
            ["position"],
            unique=True,
            sqlite_where=sa.text("project_id IS NULL"),
        )

    op.create_table(
        "project_assets",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("asset_type_id", sa.Integer(), nullable=False),
        sa.Column("path_profile_id", sa.Integer(), nullable=True),
        sa.Column("relative_path", sa.String(length=1000), nullable=False),
        sa.Column("folder", sa.String(length=1000), nullable=False),
        sa.Column("storage_root_id", sa.Integer(), nullable=False),
        sa.Column("root_relative_path", sa.String(length=1500), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "reserved",
                "written",
                "failed",
                "deleted",
                name="assetstatus",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("checksum_algo", sa.String(length=16), nullable=True),
        sa.Column("checksum", sa.String(length=128), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_by_api_key_id", sa.Integer(), nullable=True),
        sa.Column("workstation_id", sa.Integer(), nullable=True),
        sa.Column("tool", sa.String(length=100), nullable=True),
        sa.Column("reserved_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("written_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_type_id"],
            ["asset_types.id"],
            name=op.f("fk_project_assets_asset_type_id_asset_types"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_api_key_id"],
            ["api_keys.id"],
            name=op.f("fk_project_assets_created_by_api_key_id_api_keys"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_project_assets_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["path_profile_id"],
            ["path_profiles.id"],
            name=op.f("fk_project_assets_path_profile_id_path_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_project_assets_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["storage_root_id"],
            ["storage_roots.id"],
            name=op.f("fk_project_assets_storage_root_id_storage_roots"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workstation_id"],
            ["workstations.id"],
            name=op.f("fk_project_assets_workstation_id_workstations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_assets")),
        sa.UniqueConstraint("project_id", "relative_path", name="uq_project_assets_project_path"),
        sa.UniqueConstraint("uuid", name=op.f("uq_project_assets_uuid")),
    )
    with op.batch_alter_table("project_assets", schema=None) as batch_op:
        batch_op.create_index(
            "ix_project_assets_profile_folder",
            ["project_id", "path_profile_id", "folder"],
            unique=False,
        )

    op.create_table(
        "project_field_values",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("field_id", sa.Integer(), nullable=False),
        sa.Column("value", sa.String(length=500), nullable=False),
        sa.Column("option_id", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["field_id"],
            ["project_fields.id"],
            name=op.f("fk_project_field_values_field_id_project_fields"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["option_id"],
            ["project_field_options.id"],
            name=op.f("fk_project_field_values_option_id_project_field_options"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_project_field_values_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_field_values")),
        sa.UniqueConstraint("project_id", "field_id", name="uq_project_field_values_project_field"),
    )
    with op.batch_alter_table("project_field_values", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_project_field_values_project_id"), ["project_id"], unique=False
        )

    op.create_table(
        "resolve_jobs",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("shoot_day_id", sa.Integer(), nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=False),
        sa.Column("resolve_project_id", sa.Integer(), nullable=False),
        sa.Column(
            "target",
            sa.Enum(
                "workstation",
                "session",
                "any_render_node",
                name="jobtarget",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("target_workstation_id", sa.Integer(), nullable=True),
        sa.Column("target_user_id", sa.Integer(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "claimed",
                "running",
                "completed",
                "completed_with_errors",
                "failed",
                "canceled",
                name="resolvejobstatus",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("current_step", sa.Integer(), nullable=True),
        sa.Column(
            "audio_sources",
            sa.Enum(
                "all",
                "primary",
                name="audiosources",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("primary_recorder", sa.String(length=100), nullable=True),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("requested_by_user_id", sa.Integer(), nullable=True),
        sa.Column("requested_by_api_key_id", sa.Integer(), nullable=True),
        sa.Column("request_key", sa.String(length=64), nullable=True),
        sa.Column("request_hash", sa.String(length=64), nullable=True),
        sa.Column("claimed_by_workstation_id", sa.Integer(), nullable=True),
        sa.Column("claimed_by_user_id", sa.Integer(), nullable=True),
        sa.Column(
            "worker_kind",
            sa.Enum(
                "headless",
                "headed",
                name="workerkind",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("resolve_version", sa.String(length=64), nullable=True),
        sa.Column("lease_expires_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("started_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("completed_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("error", sa.String(length=2000), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["claimed_by_user_id"],
            ["users.id"],
            name=op.f("fk_resolve_jobs_claimed_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["claimed_by_workstation_id"],
            ["workstations.id"],
            name=op.f("fk_resolve_jobs_claimed_by_workstation_id_workstations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_resolve_jobs_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recipe_id"],
            ["job_recipes.id"],
            name=op.f("fk_resolve_jobs_recipe_id_job_recipes"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_api_key_id"],
            ["api_keys.id"],
            name=op.f("fk_resolve_jobs_requested_by_api_key_id_api_keys"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"],
            ["users.id"],
            name=op.f("fk_resolve_jobs_requested_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["resolve_project_id"],
            ["resolve_projects.id"],
            name=op.f("fk_resolve_jobs_resolve_project_id_resolve_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["shoot_day_id"],
            ["shoot_days.id"],
            name=op.f("fk_resolve_jobs_shoot_day_id_shoot_days"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["target_user_id"],
            ["users.id"],
            name=op.f("fk_resolve_jobs_target_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["target_workstation_id"],
            ["workstations.id"],
            name=op.f("fk_resolve_jobs_target_workstation_id_workstations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resolve_jobs")),
        sa.UniqueConstraint("uuid", name=op.f("uq_resolve_jobs_uuid")),
    )
    with op.batch_alter_table("resolve_jobs", schema=None) as batch_op:
        batch_op.create_index("ix_resolve_jobs_claim", ["status", "priority", "id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_resolve_jobs_project_id"), ["project_id"], unique=False
        )
        batch_op.create_index("ix_resolve_jobs_request", ["request_key"], unique=False)

    op.create_table(
        "rolls",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=True),
        sa.Column("shoot_day_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("volume_name", sa.String(length=255), nullable=True),
        sa.Column("volume_uuid", sa.String(length=64), nullable=True),
        sa.Column("media_serial", sa.String(length=100), nullable=True),
        sa.Column("capacity_bytes", sa.Integer(), nullable=True),
        sa.Column(
            "card_format",
            sa.Enum(
                "red",
                "sony_xavc",
                "sony_xocn",
                "braw",
                "canon",
                "arri",
                "generic",
                name="cardformat",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "registered",
                "offloading",
                "secured",
                "has_issues",
                name="rollstatus",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("secured_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["camera_id"],
            ["cameras.id"],
            name=op.f("fk_rolls_camera_id_cameras"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_rolls_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["shoot_day_id"],
            ["shoot_days.id"],
            name=op.f("fk_rolls_shoot_day_id_shoot_days"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rolls")),
        sa.UniqueConstraint("project_id", "name", name="uq_rolls_project_name"),
        sa.UniqueConstraint("uuid", name=op.f("uq_rolls_uuid")),
    )
    with op.batch_alter_table("rolls", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_rolls_camera_id"), ["camera_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_rolls_shoot_day_id"), ["shoot_day_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_rolls_volume_uuid"), ["volume_uuid"], unique=False)

    op.create_table(
        "clips",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("roll_id", sa.Integer(), nullable=False),
        sa.Column("clip_name", sa.String(length=300), nullable=False),
        sa.Column("grouping_rule", sa.String(length=32), nullable=False),
        sa.Column("rule_version", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "registered",
                "copying",
                "secured",
                "partial",
                "failed",
                "missing",
                "not_planned",
                "indexed",
                name="clipstatus",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("codec", sa.String(length=64), nullable=True),
        sa.Column("container", sa.String(length=64), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("fps", sa.String(length=20), nullable=True),
        sa.Column("start_tc", sa.String(length=16), nullable=True),
        sa.Column("duration_frames", sa.Integer(), nullable=True),
        sa.Column("audio_channels", sa.Integer(), nullable=True),
        sa.Column("camera_model", sa.String(length=100), nullable=True),
        sa.Column("camera_serial", sa.String(length=100), nullable=True),
        sa.Column("reel_name", sa.String(length=100), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column(
            "metadata_status",
            sa.Enum(
                "pending",
                "extracted",
                "failed",
                "unsupported",
                name="metadatastatus",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "metadata_source",
            sa.Enum(
                "wah_probe",
                "header",
                "manual",
                name="metadatasource",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_clips_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["roll_id"], ["rolls.id"], name=op.f("fk_clips_roll_id_rolls"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clips")),
        sa.UniqueConstraint("roll_id", "clip_name", name="uq_clips_roll_name"),
        sa.UniqueConstraint("uuid", name=op.f("uq_clips_uuid")),
    )
    with op.batch_alter_table("clips", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_clips_project_id"), ["project_id"], unique=False)

    op.create_table(
        "offloads",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("roll_id", sa.Integer(), nullable=False),
        sa.Column("workstation_id", sa.Integer(), nullable=True),
        sa.Column("started_by_user_id", sa.Integer(), nullable=True),
        sa.Column("source_root", sa.String(length=500), nullable=False),
        sa.Column("is_reoffload", sa.Boolean(), nullable=False),
        sa.Column("expected_file_count", sa.Integer(), nullable=False),
        sa.Column("expected_bytes", sa.Integer(), nullable=False),
        sa.Column("planned_file_count", sa.Integer(), nullable=False),
        sa.Column("planned_bytes", sa.Integer(), nullable=False),
        sa.Column("copy_job_id", sa.String(length=64), nullable=True),
        sa.Column("copyd_version", sa.String(length=64), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "registering",
                "pending",
                "queued",
                "not_started",
                "copying",
                "suspended",
                "stalled",
                "reconciling",
                "completed",
                "completed_with_warnings",
                "failed",
                "canceled",
                name="offloadstatus",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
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
        ),
        sa.Column("as_is_folder", sa.String(length=500), nullable=True),
        sa.Column("excluded_paths", sa.JSON(), server_default="[]", nullable=False),
        sa.Column("profile_overrides", sa.JSON(), server_default="{}", nullable=False),
        sa.Column("committed_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("started_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("completed_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("last_event_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_offloads_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["roll_id"], ["rolls.id"], name=op.f("fk_offloads_roll_id_rolls"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["started_by_user_id"],
            ["users.id"],
            name=op.f("fk_offloads_started_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workstation_id"],
            ["workstations.id"],
            name=op.f("fk_offloads_workstation_id_workstations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_offloads")),
        sa.UniqueConstraint("uuid", name=op.f("uq_offloads_uuid")),
    )
    with op.batch_alter_table("offloads", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_offloads_copy_job_id"), ["copy_job_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_offloads_roll_id"), ["roll_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_offloads_status"), ["status"], unique=False)

    op.create_table(
        "worker_cloud_loads",
        sa.Column("workstation_id", sa.Integer(), nullable=False),
        sa.Column("resolve_project_id", sa.Integer(), nullable=False),
        sa.Column("media_path", sa.String(length=1000), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["resolve_jobs.id"],
            name=op.f("fk_worker_cloud_loads_job_id_resolve_jobs"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["resolve_project_id"],
            ["resolve_projects.id"],
            name=op.f("fk_worker_cloud_loads_resolve_project_id_resolve_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workstation_id"],
            ["workstations.id"],
            name=op.f("fk_worker_cloud_loads_workstation_id_workstations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_worker_cloud_loads")),
        sa.UniqueConstraint(
            "workstation_id", "resolve_project_id", name="uq_worker_cloud_loads_station_project"
        ),
    )
    op.create_table(
        "manifest_lines",
        sa.Column("offload_id", sa.Integer(), nullable=False),
        sa.Column("path", sa.String(length=1000), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("mtime", sa.String(length=40), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["offload_id"],
            ["offloads.id"],
            name=op.f("fk_manifest_lines_offload_id_offloads"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_manifest_lines")),
        sa.UniqueConstraint("offload_id", "path", name="uq_manifest_lines_path"),
    )
    op.create_table(
        "media_files",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("roll_id", sa.Integer(), nullable=False),
        sa.Column("offload_id", sa.Integer(), nullable=False),
        sa.Column("clip_id", sa.Integer(), nullable=True),
        sa.Column("card_relative_path", sa.String(length=1000), nullable=False),
        sa.Column("relative_path", sa.String(length=1000), nullable=True),
        sa.Column("filename", sa.String(length=300), nullable=False),
        sa.Column("extension", sa.String(length=32), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "essence",
                "sidecar",
                "audio",
                "still",
                "system",
                "other",
                name="filerole",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("asset_type_id", sa.Integer(), nullable=False),
        sa.Column(
            "plan_state",
            sa.Enum(
                "planned",
                "not_planned",
                "in_place",
                name="planstate",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("copy_rule_id", sa.Integer(), nullable=True),
        sa.Column("path_profile_id", sa.Integer(), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("source_mtime", sa.String(length=40), nullable=True),
        sa.Column("checksum_algo", sa.String(length=16), nullable=True),
        sa.Column("checksum", sa.String(length=128), nullable=True),
        sa.Column("extra_checksums", sa.JSON(), nullable=True),
        sa.Column(
            "copy_status",
            sa.Enum(
                "expected",
                "copied",
                "secured",
                "failed",
                "missing",
                "unexpected",
                "not_planned",
                "pending_index",
                "indexed",
                name="copystatus",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_type_id"],
            ["asset_types.id"],
            name=op.f("fk_media_files_asset_type_id_asset_types"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["clip_id"],
            ["clips.id"],
            name=op.f("fk_media_files_clip_id_clips"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["copy_rule_id"],
            ["copy_rules.id"],
            name=op.f("fk_media_files_copy_rule_id_copy_rules"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["offload_id"],
            ["offloads.id"],
            name=op.f("fk_media_files_offload_id_offloads"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["path_profile_id"],
            ["path_profiles.id"],
            name=op.f("fk_media_files_path_profile_id_path_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_media_files_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["roll_id"],
            ["rolls.id"],
            name=op.f("fk_media_files_roll_id_rolls"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_media_files")),
        sa.UniqueConstraint("roll_id", "card_relative_path", name="uq_media_files_roll_path"),
    )
    with op.batch_alter_table("media_files", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_media_files_asset_type_id"), ["asset_type_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_media_files_checksum"), ["checksum"], unique=False)
        batch_op.create_index(batch_op.f("ix_media_files_clip_id"), ["clip_id"], unique=False)
        batch_op.create_index(
            "ix_media_files_offload_status", ["offload_id", "copy_status"], unique=False
        )
        batch_op.create_index(
            "uq_media_files_project_target",
            ["project_id", "relative_path"],
            unique=True,
            sqlite_where=sa.text("relative_path IS NOT NULL"),
        )

    op.create_table(
        "offload_destinations",
        sa.Column("offload_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("destination_path", sa.String(length=500), nullable=False),
        sa.Column("absolute_destination_path", sa.String(length=1000), nullable=False),
        sa.Column("copy_job_id", sa.String(length=64), nullable=True),
        sa.Column("copy_destination_id", sa.String(length=64), nullable=True),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column(
            "state",
            sa.Enum(
                "completed",
                "failed",
                "canceled",
                name="destinationstate",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("verify_mode", sa.String(length=16), nullable=True),
        sa.Column("hash_algos", sa.JSON(), nullable=True),
        sa.Column("bytes_copied", sa.Integer(), nullable=True),
        sa.Column(
            "transfer_log_received_at", wah_server.db.types.UTCDateTime(length=30), nullable=True
        ),
        sa.Column("completed_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["offload_id"],
            ["offloads.id"],
            name=op.f("fk_offload_destinations_offload_id_offloads"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_offload_destinations")),
    )
    with op.batch_alter_table("offload_destinations", schema=None) as batch_op:
        batch_op.create_index(
            "ix_offload_destinations_copy_ids", ["copy_job_id", "copy_destination_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_offload_destinations_offload_id"), ["offload_id"], unique=False
        )

    op.create_table(
        "project_asset_sources",
        sa.Column("project_asset_id", sa.Integer(), nullable=False),
        sa.Column("clip_id", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["clip_id"],
            ["clips.id"],
            name=op.f("fk_project_asset_sources_clip_id_clips"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_asset_id"],
            ["project_assets.id"],
            name=op.f("fk_project_asset_sources_project_asset_id_project_assets"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_asset_sources")),
        sa.UniqueConstraint(
            "project_asset_id", "clip_id", name="uq_project_asset_sources_asset_clip"
        ),
    )
    with op.batch_alter_table("project_asset_sources", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_project_asset_sources_clip_id"), ["clip_id"], unique=False
        )

    op.create_table(
        "resolve_job_items",
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("clip_id", sa.Integer(), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "video",
                "audio",
                name="jobitemrole",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("recorder", sa.String(length=100), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "running",
                "completed",
                "failed",
                "skipped",
                name="jobitemstatus",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("progress", sa.Double(), nullable=True),
        sa.Column("flags", sa.JSON(), nullable=False),
        sa.Column("error", sa.String(length=2000), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["clip_id"],
            ["clips.id"],
            name=op.f("fk_resolve_job_items_clip_id_clips"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["resolve_jobs.id"],
            name=op.f("fk_resolve_job_items_job_id_resolve_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resolve_job_items")),
        sa.UniqueConstraint("job_id", "clip_id", name="uq_resolve_job_items_job_clip"),
        sa.UniqueConstraint("uuid", name=op.f("uq_resolve_job_items_uuid")),
    )
    with op.batch_alter_table("resolve_job_items", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_resolve_job_items_clip_id"), ["clip_id"], unique=False)

    op.create_table(
        "transfer_events",
        sa.Column("spool_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("occurred_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("received_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("workstation_id", sa.Integer(), nullable=True),
        sa.Column("copyd_version", sa.String(length=64), nullable=True),
        sa.Column("copy_job_id", sa.String(length=64), nullable=True),
        sa.Column("offload_id", sa.Integer(), nullable=True),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("processed_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("process_error", sa.String(length=1000), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["offload_id"],
            ["offloads.id"],
            name=op.f("fk_transfer_events_offload_id_offloads"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workstation_id"],
            ["workstations.id"],
            name=op.f("fk_transfer_events_workstation_id_workstations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transfer_events")),
        sa.UniqueConstraint("spool_id", name=op.f("uq_transfer_events_spool_id")),
    )
    with op.batch_alter_table("transfer_events", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_transfer_events_copy_job_id"), ["copy_job_id"], unique=False
        )
        batch_op.create_index("ix_transfer_events_unprocessed", ["processed_at"], unique=False)

    op.create_table(
        "upload_pages",
        sa.Column("offload_id", sa.Integer(), nullable=False),
        sa.Column("stream", sa.String(length=80), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("line_count", sa.Integer(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["offload_id"],
            ["offloads.id"],
            name=op.f("fk_upload_pages_offload_id_offloads"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_upload_pages")),
        sa.UniqueConstraint("offload_id", "stream", "page", name="uq_upload_pages_stream_page"),
    )
    op.create_table(
        "file_copies",
        sa.Column("media_file_id", sa.Integer(), nullable=False),
        sa.Column("offload_destination_id", sa.Integer(), nullable=False),
        sa.Column("path", sa.String(length=1000), nullable=False),
        sa.Column("checksum", sa.String(length=128), nullable=False),
        sa.Column("verified_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["media_file_id"],
            ["media_files.id"],
            name=op.f("fk_file_copies_media_file_id_media_files"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["offload_destination_id"],
            ["offload_destinations.id"],
            name=op.f("fk_file_copies_offload_destination_id_offload_destinations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_file_copies")),
        sa.UniqueConstraint(
            "media_file_id", "offload_destination_id", name="uq_file_copies_file_destination"
        ),
    )
    op.create_table(
        "offload_issues",
        sa.Column("offload_id", sa.Integer(), nullable=False),
        sa.Column("offload_destination_id", sa.Integer(), nullable=True),
        sa.Column("media_file_id", sa.Integer(), nullable=True),
        sa.Column("clip_id", sa.Integer(), nullable=True),
        sa.Column(
            "kind",
            sa.Enum(
                "transfer_failed",
                "transfer_canceled",
                "verification_issue",
                "missing_file",
                "unexpected_file",
                "size_mismatch",
                "checksum_mismatch",
                "source_changed",
                "source_manifest_mismatch",
                "source_read_error",
                "volume_removed",
                "not_started",
                "stalled",
                "metadata_failed",
                "event_spooled_late",
                name="issuekind",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "severity",
            sa.Enum(
                "error",
                "warning",
                name="severity",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("message", sa.String(length=1000), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=True),
        sa.Column("detected_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("acknowledged_by", sa.Integer(), nullable=True),
        sa.Column("acknowledged_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column("resolved_by", sa.Integer(), nullable=True),
        sa.Column("resolved_at", wah_server.db.types.UTCDateTime(length=30), nullable=True),
        sa.Column(
            "resolution",
            sa.Enum(
                "retried",
                "accepted",
                "ignored",
                "auto_cleared",
                name="resolution",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("resolution_note", sa.String(length=2000), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=36), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["acknowledged_by"],
            ["users.id"],
            name=op.f("fk_offload_issues_acknowledged_by_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["clip_id"],
            ["clips.id"],
            name=op.f("fk_offload_issues_clip_id_clips"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["media_file_id"],
            ["media_files.id"],
            name=op.f("fk_offload_issues_media_file_id_media_files"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["offload_destination_id"],
            ["offload_destinations.id"],
            name=op.f("fk_offload_issues_offload_destination_id_offload_destinations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["offload_id"],
            ["offloads.id"],
            name=op.f("fk_offload_issues_offload_id_offloads"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by"],
            ["users.id"],
            name=op.f("fk_offload_issues_resolved_by_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_offload_issues")),
        sa.UniqueConstraint("uuid", name=op.f("uq_offload_issues_uuid")),
    )
    with op.batch_alter_table("offload_issues", schema=None) as batch_op:
        batch_op.create_index(
            "ix_offload_issues_offload_open", ["offload_id", "resolved_at"], unique=False
        )

    op.create_table(
        "proxies",
        sa.Column("clip_id", sa.Integer(), nullable=False),
        sa.Column("render_preset_id", sa.Integer(), nullable=False),
        sa.Column("project_asset_id", sa.Integer(), nullable=False),
        sa.Column("job_item_id", sa.Integer(), nullable=True),
        sa.Column(
            "linked_in_resolve_at", wah_server.db.types.UTCDateTime(length=30), nullable=True
        ),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.Column("updated_at", wah_server.db.types.UTCDateTime(length=30), nullable=False),
        sa.ForeignKeyConstraint(
            ["clip_id"], ["clips.id"], name=op.f("fk_proxies_clip_id_clips"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["job_item_id"],
            ["resolve_job_items.id"],
            name=op.f("fk_proxies_job_item_id_resolve_job_items"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["project_asset_id"],
            ["project_assets.id"],
            name=op.f("fk_proxies_project_asset_id_project_assets"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["render_preset_id"],
            ["render_presets.id"],
            name=op.f("fk_proxies_render_preset_id_render_presets"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proxies")),
        sa.UniqueConstraint("clip_id", "render_preset_id", name="uq_proxies_clip_preset"),
    )
    _add_by_hand()


def downgrade() -> None:
    op.drop_table("proxies")
    with op.batch_alter_table("offload_issues", schema=None) as batch_op:
        batch_op.drop_index("ix_offload_issues_offload_open")

    op.drop_table("offload_issues")
    op.drop_table("file_copies")
    op.drop_table("upload_pages")
    with op.batch_alter_table("transfer_events", schema=None) as batch_op:
        batch_op.drop_index("ix_transfer_events_unprocessed")
        batch_op.drop_index(batch_op.f("ix_transfer_events_copy_job_id"))

    op.drop_table("transfer_events")
    with op.batch_alter_table("resolve_job_items", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_resolve_job_items_clip_id"))

    op.drop_table("resolve_job_items")
    with op.batch_alter_table("project_asset_sources", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_project_asset_sources_clip_id"))

    op.drop_table("project_asset_sources")
    with op.batch_alter_table("offload_destinations", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_offload_destinations_offload_id"))
        batch_op.drop_index("ix_offload_destinations_copy_ids")

    op.drop_table("offload_destinations")
    with op.batch_alter_table("media_files", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_media_files_project_target", sqlite_where=sa.text("relative_path IS NOT NULL")
        )
        batch_op.drop_index("ix_media_files_offload_status")
        batch_op.drop_index(batch_op.f("ix_media_files_clip_id"))
        batch_op.drop_index(batch_op.f("ix_media_files_checksum"))
        batch_op.drop_index(batch_op.f("ix_media_files_asset_type_id"))

    op.drop_table("media_files")
    op.drop_table("manifest_lines")
    op.drop_table("worker_cloud_loads")
    with op.batch_alter_table("offloads", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_offloads_status"))
        batch_op.drop_index(batch_op.f("ix_offloads_roll_id"))
        batch_op.drop_index(batch_op.f("ix_offloads_copy_job_id"))

    op.drop_table("offloads")
    with op.batch_alter_table("clips", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_clips_project_id"))

    op.drop_table("clips")
    with op.batch_alter_table("rolls", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_rolls_volume_uuid"))
        batch_op.drop_index(batch_op.f("ix_rolls_shoot_day_id"))
        batch_op.drop_index(batch_op.f("ix_rolls_camera_id"))

    op.drop_table("rolls")
    with op.batch_alter_table("resolve_jobs", schema=None) as batch_op:
        batch_op.drop_index("ix_resolve_jobs_request")
        batch_op.drop_index(batch_op.f("ix_resolve_jobs_project_id"))
        batch_op.drop_index("ix_resolve_jobs_claim")

    op.drop_table("resolve_jobs")
    with op.batch_alter_table("project_field_values", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_project_field_values_project_id"))

    op.drop_table("project_field_values")
    with op.batch_alter_table("project_assets", schema=None) as batch_op:
        batch_op.drop_index("ix_project_assets_profile_folder")

    op.drop_table("project_assets")
    with op.batch_alter_table("copy_rules", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_copy_rules_global_position", sqlite_where=sa.text("project_id IS NULL")
        )
        batch_op.drop_index(batch_op.f("ix_copy_rules_project_id"))

    op.drop_table("copy_rules")
    op.drop_table("shoot_days")
    with op.batch_alter_table("resolve_projects", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_resolve_projects_main", sqlite_where=sa.text("is_main = 1 AND archived_at IS NULL")
        )
        batch_op.drop_index(batch_op.f("ix_resolve_projects_project_id"))

    op.drop_table("resolve_projects")
    op.drop_table("project_field_options")
    with op.batch_alter_table("path_profiles", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_path_profiles_global_key", sqlite_where=sa.text("project_id IS NULL")
        )
        batch_op.drop_index(batch_op.f("ix_path_profiles_project_id"))

    op.drop_table("path_profiles")
    op.drop_table("cameras")
    with op.batch_alter_table("audit_log", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_audit_log_occurred_at"))
        batch_op.drop_index("ix_audit_log_entity")
        batch_op.drop_index("ix_audit_log_actor")

    op.drop_table("audit_log")
    with op.batch_alter_table("workstation_mounts", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_workstation_mounts_workstation_id"))

    op.drop_table("workstation_mounts")
    with op.batch_alter_table("software_releases", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_software_releases_promoted", sqlite_where=sa.text("status = 'promoted'")
        )

    op.drop_table("software_releases")
    with op.batch_alter_table("sessions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_sessions_user_id"))

    op.drop_table("sessions")
    op.drop_table("render_presets")
    op.drop_table("projects")
    op.drop_table("project_field_groups")
    op.drop_table("api_keys")
    op.drop_table("workstations")
    op.drop_table("users")
    op.drop_table("storage_roots")
    op.drop_table("project_fields")
    op.drop_table("job_recipes")
    op.drop_table("file_type_lists")
    op.drop_table("asset_types")
    op.drop_table("app_settings")


# --- By hand: what autogenerate can't see, and the rows every installation starts with.
AUDIT_APPEND_ONLY = """
CREATE TRIGGER audit_log_no_{op} BEFORE {OP} ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END
"""
FILE_TYPES = {
    "video": ["avi", "m2ts", "m4v", "mov", "mp4", "mts", "mxf"],
    "audio": ["aif", "aiff", "bwf", "flac", "m4a", "mp3", "wav"],
    "still": "arw cr3 dng dpx exr heic jpeg jpg nef png tif tiff".split(),
    "frame": ["ari", "arx", "cin", "dng", "dpx", "exr", "png", "tga", "tif", "tiff"],
    "ignored_file": [".ds_store", "thumbs.db"],
    "ignored_folder": [".fseventsd", ".spotlight-v100", ".temporaryitems", ".trashes"],
}


def _add_by_hand() -> None:
    for operation in ("update", "delete"):
        op.execute(AUDIT_APPEND_ONLY.format(op=operation, OP=operation.upper()))
    # The same open problem is never raised twice (NULL ids compared as 0).
    op.execute(
        "CREATE UNIQUE INDEX uq_offload_issues_open ON offload_issues (offload_id, kind,"
        " coalesce(offload_destination_id, 0), coalesce(media_file_id, 0))"
        " WHERE resolved_at IS NULL"
    )
    _seed()


def _seed() -> None:
    _insert("asset_types", key="ocf", label="Original camera files", is_system=True)
    _insert("asset_types", key="proxy", label="Proxies", is_system=True)
    _insert(
        "storage_roots",
        key="primary",
        label="Primary storage",
        description="The main shared storage. Workstations' NAS mount path.",
    )
    profile = {"version_padding": 3, "storage_root_id": 1, "create_on_project_start": False}
    _insert(
        "path_profiles",
        key="ocf",
        label="Camera originals",
        asset_type_id=1,
        folder_template="Footage/D{day:02}/{camera}/{roll}",
        app="launcher",
        scope="project",
        **profile,
    )
    _insert(
        "path_profiles",
        key="proxy",
        label="Proxies",
        asset_type_id=2,
        folder_template="Proxies/{preset}/D{day:02}/{roll}",
        app="any",
        scope="project",
        **profile,
    )
    _insert(
        "path_profiles",
        key="project_root",
        label="Project folder",
        folder_template="Projects/{project_code}",
        app="any",
        scope="root",
        **profile,
    )
    for kind, entries in FILE_TYPES.items():
        _insert("file_type_lists", kind=kind, entries=entries)


def _insert(table: str, **values: object) -> None:
    """One row, with the uuid, timestamps and version every table has."""
    now = utcnow()
    row = {**values, "uuid": new_uuid(), "created_at": now, "updated_at": now, "version": 1}
    op.execute(sa.insert(sa.Table(table, sa.MetaData(), autoload_with=op.get_bind())).values(row))
