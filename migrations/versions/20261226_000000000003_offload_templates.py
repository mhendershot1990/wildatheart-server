"""offload templates

Revision ID: 000000000003
Revises: 000000000002
Create Date: 2026-12-26 05:00:00
"""

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

from wah_server.db.base import new_uuid
from wah_server.db.types import utcnow


revision: str = "000000000003"
down_revision: str | None = "000000000002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OTHER_KINDS = (
    "path_profile",
    "project_field",
    "render_preset",
    "job_recipe",
    "resolve_project",
    "app_setting",
    "file_types",
)


def upgrade() -> None:
    with op.batch_alter_table("asset_files") as batch:
        batch.drop_constraint("fk_asset_files_copy_rule_id_config", type_="foreignkey")
        batch.drop_column("copy_rule_id")
    _set_kinds("copy_rule", "offload_template")
    _rules_to_templates()
    op.execute("DELETE FROM config WHERE kind = 'copy_rule'")
    _set_kinds("offload_template")
    with op.batch_alter_table("offloads") as batch:
        batch.add_column(sa.Column("template_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_offloads_template_id_config", "config", ["template_id"], ["id"], ondelete="RESTRICT"
        )


def downgrade() -> None:
    """Templates have no older form: they are lost."""
    with op.batch_alter_table("offloads") as batch:
        batch.drop_constraint("fk_offloads_template_id_config", type_="foreignkey")
        batch.drop_column("template_id")
    op.execute("DELETE FROM config WHERE kind = 'offload_template'")
    _set_kinds("copy_rule")
    with op.batch_alter_table("asset_files") as batch:
        batch.add_column(sa.Column("copy_rule_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_asset_files_copy_rule_id_config",
            "config",
            ["copy_rule_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def _set_kinds(*kinds: str) -> None:
    allowed = ", ".join(f"'{kind}'" for kind in (*OTHER_KINDS, *kinds))
    with op.batch_alter_table("config") as batch:
        batch.drop_constraint("configkind", type_="check")
        batch.create_check_constraint("configkind", f"kind IN ({allowed})")


def _rules_to_templates() -> None:
    """The studio's rules become a "Camera card" template; a project's own rules one of its
    own, followed by the studio's, as they were applied."""
    rows = op.get_bind().execute(
        sa.text(
            "SELECT project_id, body FROM config WHERE kind = 'copy_rule' AND archived_at IS NULL"
            " ORDER BY CAST(key AS INTEGER)"
        )
    )
    rules: dict[int | None, list[dict[str, Any]]] = {}
    for project_id, body in rows:
        rules.setdefault(project_id, []).append(_rule(json.loads(body)))
    studio = rules.get(None, [])
    for project_id, own in rules.items():
        _add_template(project_id, own if project_id is None else own + studio)


def _rule(old: dict[str, Any]) -> dict[str, Any]:
    matches = {name: old.get(name) for name in ("match_card_format", "match_glob", "match_role")}
    if not any(matches.values()):
        matches["match_glob"] = "**"
    action = old["action"]
    return {
        **matches,
        "action": action,
        "asset_type": None if action == "skip" else old["asset_type"],
        "folder": old.get("path_profile") if action == "copy" else None,
        "keep_subfolders": False,
    }


def _add_template(project_id: int | None, rules: list[dict[str, Any]]) -> None:
    now = utcnow().isoformat(timespec="milliseconds").replace("+00:00", "Z")
    body = {
        "label": "Camera card",
        "layout": "rules",
        "rules": rules,
        "destinations": [],
        "verify_mode": "standard",
        "extra_checksums": [],
    }
    op.execute(
        sa.text(
            "INSERT INTO config (kind, project_id, key, body, uuid, created_at, updated_at, version)"
            " VALUES ('offload_template', :project, 'camera_card', :body, :uuid, :now, :now, 1)"
        ).bindparams(project=project_id, body=json.dumps(body), uuid=new_uuid(), now=now)
    )
