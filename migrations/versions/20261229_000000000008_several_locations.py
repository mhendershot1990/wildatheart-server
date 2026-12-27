"""several locations in one offload: a row per planned copy, and several paths per file

Revision ID: 000000000008
Revises: 000000000007
Create Date: 2026-12-29 09:00:00
"""

import json
from collections.abc import Callable, Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "000000000008"
down_revision: str | None = "000000000007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEWEST_TRY = (
    "d.attempt = (SELECT max(n.attempt) FROM offload_destinations n"
    " WHERE n.copy_job_id = d.copy_job_id AND n.label = d.label)"
)
LIKE_SOURCE = (
    "asset_id, project_id, asset_type_id, filename, extension, role, size_bytes, offload_id"
)
IS_COPY = "source_file_id IS NOT NULL"

type Body = dict[str, Any]


def upgrade() -> None:
    with op.batch_alter_table("copy_jobs") as batch:
        batch.add_column(
            sa.Column("to_locations", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    with op.batch_alter_table("copy_jobs") as batch:
        batch.alter_column("to_locations", server_default=None)
    with op.batch_alter_table("offload_destinations") as batch:
        batch.add_column(sa.Column("path_template_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_offload_destinations_path_template_id_config",
            "config",
            ["path_template_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    _project_path_index("relative_path IS NOT NULL AND offload_id IS NULL")
    with op.batch_alter_table("asset_files") as batch:
        batch.create_index("ix_asset_files_place", ["storage_root_id", "path"])
        batch.create_index("ix_asset_files_offload_destination_id", ["offload_destination_id"])
    _plan_copies()
    _wait_for_locations()
    _change_rows(_several_row, _several_tag)


def _plan_copies() -> None:
    """Each copy still to be made gets its row; the card file's own plan columns are freed."""
    op.execute(f"UPDATE asset_files SET copy_status = 'copied' WHERE {IS_COPY}")
    columns = ", ".join(f"f.{name.strip()}" for name in LIKE_SOURCE.split(","))
    op.execute(
        f"INSERT INTO asset_files ({LIKE_SOURCE}, source_file_id, offload_destination_id,"
        " storage_root_id, path, path_template_id, copy_status, created_at, updated_at)"
        f" SELECT {columns}, f.id, d.id, d.storage_root_id,"
        " d.destination_path || '/' || f.relative_path, f.path_template_id, 'expected',"
        " f.updated_at, f.updated_at FROM asset_files f"
        " JOIN offload_destinations d ON d.copy_job_id = f.copy_job_id"
        f" WHERE f.plan_state = 'planned' AND f.relative_path IS NOT NULL AND {NEWEST_TRY}"
        " AND NOT EXISTS (SELECT 1 FROM asset_files c"
        " WHERE c.source_file_id = f.id AND c.offload_destination_id = d.id)"
    )
    op.execute("UPDATE asset_files SET copy_job_id = NULL WHERE plan_state = 'planned'")
    op.execute(
        "UPDATE asset_files SET before_attempt ="
        " json_remove(before_attempt, '$.relative_path', '$.path_template_id')"
        " WHERE before_attempt IS NOT NULL"
    )
    op.execute(
        "UPDATE asset_files SET before_attempt = json_set(before_attempt, '$.copy_job_id', NULL)"
        " WHERE json_extract(before_attempt, '$.plan_state') = 'planned'"
    )


def _wait_for_locations() -> None:
    """A job that isn't committed yet gets its locations then."""
    op.execute(
        "UPDATE copy_jobs SET to_locations = 1 WHERE id IN"
        " (SELECT copy_job_id FROM offload_destinations WHERE storage_root_id IS NOT NULL)"
    )
    op.execute(
        "DELETE FROM offload_destinations WHERE storage_root_id IS NOT NULL"
        " AND copy_job_id IN (SELECT id FROM copy_jobs WHERE committed_at IS NULL)"
    )


def downgrade() -> None:
    """Only a file's first path is kept, and only the workflow picked first."""
    _change_rows(_one_row, _one_tag)
    op.execute(
        "UPDATE asset_files SET copy_job_id = (SELECT d.copy_job_id FROM asset_files c"
        " JOIN offload_destinations d ON d.id = c.offload_destination_id"
        " WHERE c.source_file_id = asset_files.id ORDER BY c.id DESC LIMIT 1)"
        " WHERE plan_state = 'planned'"
    )
    op.execute(f"DELETE FROM asset_files WHERE {IS_COPY} AND copy_status = 'expected'")
    op.execute(
        f"UPDATE asset_files SET copy_status = NULL, path_template_id = NULL WHERE {IS_COPY}"
    )
    with op.batch_alter_table("asset_files") as batch:
        batch.drop_index("ix_asset_files_place")
        batch.drop_index("ix_asset_files_offload_destination_id")
    _project_path_index("relative_path IS NOT NULL")
    with op.batch_alter_table("offload_destinations") as batch:
        batch.drop_constraint("fk_offload_destinations_path_template_id_config", type_="foreignkey")
        batch.drop_column("path_template_id")
    with op.batch_alter_table("copy_jobs") as batch:
        batch.drop_column("to_locations")


def _project_path_index(where: str) -> None:
    op.drop_index("uq_asset_files_project_path", "asset_files")
    op.create_index(
        "uq_asset_files_project_path",
        "asset_files",
        ["project_id", "relative_path"],
        unique=True,
        sqlite_where=sa.text(where),
    )


def _change_rows(row: Callable[[Body], Body], tag: Callable[[Body], Body]) -> None:
    """Rewrite every copy row and tag: in the workflows, and in what offloads keep."""
    for row_id, body in _json("config", "body", "kind = 'workflow'"):
        for step in body["steps"]:
            if step["type"] == "copy":
                step["rows"] = [row(r) for r in step["rows"]]
        _save("config", "body", row_id, body)
    for row_id, rows in _json("offloads", "copy_rows"):
        _save("offloads", "copy_rows", row_id, [row(r) for r in rows])
    for row_id, tags in _json("offloads", "tags"):
        _save("offloads", "tags", row_id, {path: tag(t) for path, t in tags.items()})
    for row_id, kept in _json("offloads", "previous_attempt"):
        if kept:
            kept["copy_rows"] = [row(r) for r in kept.get("copy_rows", [])]
            kept["tags"] = {path: tag(t) for path, t in kept.get("tags", {}).items()}
            _save("offloads", "previous_attempt", row_id, kept)


def _several_row(row: Body) -> Body:
    key = row.pop("path_template", None)
    return {**row, "path_templates": [key] if key else []}


def _several_tag(tag: Body) -> Body:
    several = {"path_template": "path_templates", "workflow": "workflows"}
    return {several.get(k, k): [v] if k in several else v for k, v in tag.items()}


def _one_row(row: Body) -> Body:
    keys = row.pop("path_templates")
    return {**row, "path_template": keys[0] if keys else None}


def _one_tag(tag: Body) -> Body:
    one = {"path_templates": "path_template", "workflows": "workflow"}
    return {one.get(k, k): v[0] if k in one else v for k, v in tag.items()}


def _json(table: str, column: str, where: str = "1") -> list[tuple[int, Any]]:
    rows = op.get_bind().execute(
        sa.text(f"SELECT id, {column} FROM {table} WHERE {column} IS NOT NULL AND {where}")
    )
    return [(row_id, json.loads(value)) for row_id, value in rows]


def _save(table: str, column: str, row_id: int, value: Any) -> None:
    op.execute(
        sa.text(f"UPDATE {table} SET {column} = :value WHERE id = :id").bindparams(
            value=json.dumps(value), id=row_id
        )
    )
