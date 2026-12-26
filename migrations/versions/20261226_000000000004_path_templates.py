"""path templates

Revision ID: 000000000004
Revises: 000000000003
Create Date: 2026-12-26 18:00:00
"""

import json
import re
from collections.abc import Callable, Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

from wah_server.db.base import new_uuid
from wah_server.db.types import utcnow

revision: str = "000000000004"
down_revision: str | None = "000000000003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OTHER_KINDS = (
    "offload_template",
    "project_field",
    "render_preset",
    "job_recipe",
    "resolve_project",
    "app_setting",
    "file_types",
)
IN_PROJECT = "{project_path}/"
# Tokens only a tool sends: a template using one is for renders.
TOOL_TOKEN = re.compile(r"\{(clip|timeline|preset|ext)\b")
OLD_DESTINATION = "Footage/D{day:02}/{camera}/{roll}"

type Body = dict[str, Any]


def upgrade() -> None:
    _set_kinds("path_profile", "path_template")
    renders = _render_keys()
    _rewrite("path_profile", lambda key, body: _to_template(key, body, renders))
    op.execute("UPDATE config SET kind = 'path_template' WHERE kind = 'path_profile'")
    _set_kinds("path_template")
    _rename_references("path_profile", "path_template")
    _rewrite("job_recipe", lambda _, body: _timeline_dates(body, "{date", "{day_date"))
    _rename_columns("path_profile", "path_template")
    _rename_index("ix_assets_profile_folder", "ix_assets_template_folder", "path_template_id")
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("destination_template")
    _refile_outputs(lambda file: file.root_id == file.project_root_id)
    _choose_project_folder()


def downgrade() -> None:
    op.execute("DELETE FROM config WHERE kind = 'app_setting' AND key = 'project_folder'")
    inside = {i for i, _, body in _bodies("path_template") if body["folder"].startswith(IN_PROJECT)}
    _refile_outputs(lambda file: file.template_id in inside or file.template_id is None, whole=True)
    with op.batch_alter_table("projects") as batch:
        batch.add_column(
            sa.Column(
                "destination_template",
                sa.String(length=500),
                nullable=False,
                server_default=OLD_DESTINATION,
            )
        )
    with op.batch_alter_table("projects") as batch:
        batch.alter_column("destination_template", server_default=None)
    _rename_columns("path_template", "path_profile")
    _rename_index("ix_assets_template_folder", "ix_assets_profile_folder", "path_profile_id")
    _rewrite("job_recipe", lambda _, body: _timeline_dates(body, "{day_date", "{date"))
    _rename_references("path_template", "path_profile")
    _set_kinds("path_profile", "path_template")
    _rewrite("path_template", lambda _, body: _to_profile(body))
    op.execute("UPDATE config SET kind = 'path_profile' WHERE kind = 'path_template'")
    _set_kinds("path_profile")


def _set_kinds(*kinds: str) -> None:
    allowed = ", ".join(f"'{kind}'" for kind in (*OTHER_KINDS, *kinds))
    with op.batch_alter_table("config") as batch:
        batch.drop_constraint("configkind", type_="check")
        batch.create_check_constraint("configkind", f"kind IN ({allowed})")


def _bodies(kind: str) -> list[tuple[int, str, Body]]:
    rows = op.get_bind().execute(
        sa.text("SELECT id, key, body FROM config WHERE kind = :kind").bindparams(kind=kind)
    )
    return [(row_id, key, json.loads(body)) for row_id, key, body in rows]


def _rewrite(kind: str, change: Callable[[str, Body], Body]) -> None:
    for row_id, key, body in _bodies(kind):
        op.execute(
            sa.text("UPDATE config SET body = :body WHERE id = :id").bindparams(
                body=json.dumps(change(key, body)), id=row_id
            )
        )


def _render_keys() -> set[str]:
    """The path templates files are rendered to. A project's own has the studio one's type."""
    keys = {body["path_profile"] for _, _, body in _bodies("render_preset")}
    for _, key, body in _bodies("path_profile"):
        name = body["filename_template"]
        if name or body["app"] == "resolve" or TOOL_TOKEN.search(body["folder_template"]):
            keys.add(key)
    return keys


def _to_template(key: str, old: Body, renders: set[str]) -> Body:
    """The folder now starts at the top of the root, and {version} says its own digits."""
    if key == "project_root" or old["asset_type"] is None:
        kind = "folder"
    else:
        kind = "render" if key in renders else "copy"
    name = old["filename_template"]
    if name is not None:
        name = name.replace("{version}", f"{{version:0{old['version_padding']}}}")
    return {
        "label": old["label"],
        "type": kind,
        "asset_type": None if kind == "folder" else old["asset_type"],
        "storage_root": old["storage_root"],
        "folder": (IN_PROJECT if old["scope"] == "project" else "") + old["folder_template"],
        "file_name": name if kind == "render" else None,
        "create_on_project_start": old["create_on_project_start"] and key != "project_root",
    }


def _to_profile(new: Body) -> Body:
    name = new["file_name"]
    digits = re.search(r"\{version:0([1-6])\}", name or "")
    inside = new["folder"].startswith(IN_PROJECT)
    return {
        "label": new["label"],
        "asset_type": new["asset_type"],
        "folder_template": new["folder"].removeprefix(IN_PROJECT),
        "filename_template": name.replace(digits[0], "{version}") if digits else name,
        "version_padding": int(digits[1]) if digits else 1 if "{version}" in (name or "") else 3,
        "app": "resolve" if new["type"] == "render" else "any",
        "storage_root": new["storage_root"],
        "scope": "project" if inside else "root",
        "create_on_project_start": new["create_on_project_start"],
    }


def _rename_references(old: str, new: str) -> None:
    """Where other setup, and jobs already sent, name a path template."""
    _rewrite("render_preset", lambda _, body: _renamed(body, old, new))
    media = (f"cloud_media_{old.removeprefix('path_')}", f"cloud_media_{new.removeprefix('path_')}")
    _rewrite("resolve_project", lambda _, body: _renamed(body, *media))
    jobs = op.get_bind().execute(sa.text("SELECT id, steps FROM resolve_jobs"))
    for job_id, steps in jobs.fetchall():
        changed = [
            {**step, "options": _renamed(step["options"], old, new)} for step in json.loads(steps)
        ]
        op.execute(
            sa.text("UPDATE resolve_jobs SET steps = :steps WHERE id = :id").bindparams(
                steps=json.dumps(changed), id=job_id
            )
        )


def _renamed(body: Body, old: str, new: str) -> Body:
    return {new if name == old else name: value for name, value in body.items()}


def _timeline_dates(body: Body, old: str, new: str) -> Body:
    """{date} meant the shoot day's date in timeline names only; now that is {day_date}."""
    for step in body["steps"]:
        if step["type"] == "build_timeline":
            for name in ("name", "bin"):
                step[name] = re.sub(rf"{re.escape(old)}(?=[:}}])", new, step[name])
    return body


def _rename_columns(old: str, new: str) -> None:
    for table in ("assets", "asset_files"):
        op.execute(f"ALTER TABLE {table} RENAME COLUMN {old}_id TO {new}_id")
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(f"fk_{table}_{old}_id_config", type_="foreignkey")
            batch.create_foreign_key(
                f"fk_{table}_{new}_id_config", "config", [f"{new}_id"], ["id"], ondelete="RESTRICT"
            )


def _rename_index(old: str, new: str, column: str) -> None:
    op.drop_index(old, table_name="assets")
    op.create_index(new, "assets", ["project_id", column, "folder"])


def _refile_outputs(in_project: Callable[[Any], bool], *, whole: bool = False) -> None:
    """Tools' files again relative to the project folder, so their versions keep counting.

    One somewhere else has no such path; before, it had its whole path there (`whole`)."""
    files = op.get_bind().execute(
        sa.text(
            "SELECT f.id, f.asset_id, f.path, f.storage_root_id AS root_id, p.root_path,"
            " p.storage_root_id AS project_root_id, a.path_template_id AS template_id"
            " FROM asset_files f JOIN assets a ON a.id = f.asset_id"
            " JOIN projects p ON p.id = f.project_id"
            " WHERE f.offload_id IS NULL AND f.path IS NOT NULL"
        )
    )
    for file in files.fetchall():
        inside = in_project(file) and file.path.startswith(f"{file.root_path}/")
        relative = file.path.removeprefix(f"{file.root_path}/") if inside else file.path
        op.execute(
            sa.text("UPDATE asset_files SET relative_path = :path WHERE id = :id").bindparams(
                path=relative if inside or whole else None, id=file.id
            )
        )
        op.execute(
            sa.text("UPDATE assets SET folder = :folder WHERE id = :id").bindparams(
                folder=relative.rpartition("/")[0], id=file.asset_id
            )
        )


def _choose_project_folder() -> None:
    """New project folders keep being named by the same path template, now a setting."""
    now = utcnow().isoformat(timespec="milliseconds").replace("+00:00", "Z")
    op.execute(
        sa.text(
            "INSERT INTO config (kind, key, body, uuid, created_at, updated_at, version)"
            " VALUES ('app_setting', 'project_folder', :body, :uuid, :now, :now, 1)"
        ).bindparams(body=json.dumps({"value": "project_root"}), uuid=new_uuid(), now=now)
    )
