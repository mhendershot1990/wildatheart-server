"""workflows, automatic tags, and paths without a tag

Revision ID: 000000000005
Revises: 000000000004
Create Date: 2026-12-27 09:00:00
"""

import json
from collections.abc import Callable, Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

from wah_server.db.base import new_uuid
from wah_server.db.types import utcnow

revision: str = "000000000005"
down_revision: str | None = "000000000004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OTHER_KINDS = (
    "path_template",
    "project_field",
    "render_preset",
    "job_recipe",
    "resolve_project",
    "app_setting",
    "file_types",
)
CAMERA_FORMATS = ("red", "sony_xavc", "sony_xocn", "canon", "braw", "arri")
# What the server did on its own until now.
AUTOMATIC_TAGS = [
    *({"match": {"card_format": f}, "asset_type": "ocf"} for f in CAMERA_FORMATS),
    {"match": {"role": "sidecar", "asset_type": "ocf"}, "asset_type": "ocf_sidecar"},
    {"match": {"role": "card_index"}, "asset_type": "card_extras"},
]
ROLES = {"essence": "video", "system": "other"}

type Body = dict[str, Any]


def upgrade() -> None:
    _set_kinds("offload_template", "workflow")
    paths = _copy_paths()
    _rewrite("offload_template", lambda body: _to_workflow(body, paths))
    op.execute("UPDATE config SET kind = 'workflow' WHERE kind = 'offload_template'")
    _set_kinds("workflow")
    _rewrite("path_template", lambda b: {k: v for k, v in b.items() if k != "asset_type"})
    _add_automatic_tags()
    _change_offloads()


def downgrade() -> None:
    """The setup steps back; workflows don't fit the old rules, so they are lost."""
    op.execute("DELETE FROM config WHERE kind = 'app_setting' AND key = 'automatic_tags'")
    with op.batch_alter_table("offloads") as batch:
        batch.drop_constraint("fk_offloads_workflow_id_config", type_="foreignkey")
        batch.drop_column("workflow_id")
        batch.drop_column("copy_rows")
        batch.add_column(sa.Column("template_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_offloads_template_id_config", "config", ["template_id"], ["id"], ondelete="RESTRICT"
        )
        batch.add_column(sa.Column("as_is_folder", sa.String(length=500), nullable=True))
        batch.add_column(
            sa.Column("layout", sa.String(length=5), nullable=False, server_default="rules")
        )
        batch.create_check_constraint("offloadlayout", "layout IN ('rules', 'sort', 'as_is')")
    with op.batch_alter_table("offloads") as batch:
        batch.alter_column("layout", server_default=None)
    op.execute("UPDATE offloads SET tags = '{}', previous_attempt = NULL")
    op.execute("DELETE FROM config WHERE kind = 'workflow'")
    known = set(op.get_bind().execute(sa.text("SELECT key FROM asset_types")).scalars())
    _rewrite_paths(known)
    _set_kinds("offload_template")


def _rewrite_paths(known: set[str]) -> None:
    """A path needs a tag again: the one with its key, else camera files."""
    for row_id, key, body in _bodies("path_template"):
        tag = None if body["type"] == "folder" else key if key in known else "ocf"
        op.execute(
            sa.text("UPDATE config SET body = :body WHERE id = :id").bindparams(
                body=json.dumps({**body, "asset_type": tag}), id=row_id
            )
        )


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


def _rewrite(kind: str, change: Callable[[Body], Body]) -> None:
    for row_id, _, body in _bodies(kind):
        op.execute(
            sa.text("UPDATE config SET body = :body WHERE id = :id").bindparams(
                body=json.dumps(change(body)), id=row_id
            )
        )


def _copy_paths() -> dict[str, str]:
    """Each tag's path, if it has exactly one: until now the tag chose it."""
    found: dict[str, set[str]] = {}
    for _, key, body in _bodies("path_template"):
        if body["type"] == "copy":
            found.setdefault(body["asset_type"], set()).add(key)
    return {tag: next(iter(keys)) for tag, keys in found.items() if len(keys) == 1}


def _to_workflow(old: Body, paths: dict[str, str]) -> Body:
    """Rules become a tag step and a copy step with the same matches, in the same order."""
    keep = "together" if old["layout"] == "sort" else "all"
    tags, copies = [], []
    for rule in old["rules"]:
        match = _match(rule)
        skip = rule["action"] == "skip"
        tags.append({"match": match, "asset_type": rule["asset_type"], "skip": skip})
        path = rule["folder"] or paths.get(rule["asset_type"])
        if rule["action"] == "in_place":
            copies.append({"match": match, "path_template": None, "in_place": True, "keep": "all"})
        elif not skip and path:
            kept = "all" if rule["keep_subfolders"] else keep
            copies.append({"match": match, "path_template": path, "in_place": False, "keep": kept})
    if "ocf" in paths:
        camera = {"asset_type": "ocf"}
        row = {"match": camera, "path_template": paths["ocf"], "in_place": False, "keep": keep}
        copies.append(row)
    steps = [{"type": "tag", "rows": tags}, {"type": "copy", "rows": copies}]
    return {
        "label": old["label"],
        "filter": None,
        "steps": steps,
        "destinations": old["destinations"],
        "verify_mode": old["verify_mode"],
        "extra_checksums": old["extra_checksums"],
    }


def _match(rule: Body) -> Body:
    role = rule["match_role"]
    match = {
        "path": rule["match_glob"],
        "card_format": rule["match_card_format"],
        "role": ROLES.get(role, role),
    }
    return {name: value for name, value in match.items() if value is not None}


def _add_automatic_tags() -> None:
    now = utcnow().isoformat(timespec="milliseconds").replace("+00:00", "Z")
    op.execute(
        sa.text(
            "INSERT INTO config (kind, key, body, uuid, created_at, updated_at, version)"
            " VALUES ('app_setting', 'automatic_tags', :body, :uuid, :now, :now, 1)"
        ).bindparams(body=json.dumps({"value": AUTOMATIC_TAGS}), uuid=new_uuid(), now=now)
    )


def _change_offloads() -> None:
    rows = op.get_bind().execute(sa.text("SELECT id, tags, previous_attempt FROM offloads"))
    for offload_id, tags, previous in rows.fetchall():
        before = json.loads(previous) if previous else None
        op.execute(
            sa.text(
                "UPDATE offloads SET tags = :tags, previous_attempt = :previous WHERE id = :id"
            ).bindparams(
                tags=json.dumps(_new_tags(json.loads(tags))),
                previous=json.dumps(_new_attempt(before)) if before else None,
                id=offload_id,
            )
        )
    op.execute("ALTER TABLE offloads RENAME COLUMN template_id TO workflow_id")
    with op.batch_alter_table("offloads") as batch:
        batch.drop_constraint("fk_offloads_template_id_config", type_="foreignkey")
        batch.create_foreign_key(
            "fk_offloads_workflow_id_config", "config", ["workflow_id"], ["id"], ondelete="RESTRICT"
        )
        batch.add_column(sa.Column("copy_rows", sa.JSON(), nullable=False, server_default="[]"))
        batch.drop_constraint("offloadlayout", type_="check")
        batch.drop_column("layout")
        batch.drop_column("as_is_folder")
    with op.batch_alter_table("offloads") as batch:
        batch.alter_column("copy_rows", server_default=None)


def _new_tags(tags: dict[str, Body]) -> dict[str, Body]:
    return {path: _new_tag(tag) for path, tag in tags.items()}


def _new_tag(tag: Body) -> Body:
    renamed = {"path_template" if k == "folder" else k: v for k, v in tag.items()}
    keep = renamed.pop("keep_subfolders", None)
    if keep is not None:
        renamed["keep"] = "all" if keep else "together"
    return renamed


def _new_attempt(before: Body) -> Body:
    dropped = {"layout", "as_is_folder", "template_id"}
    kept = {name: value for name, value in before.items() if name not in dropped}
    extra = {"workflow_id": before.get("template_id"), "copy_rows": []}
    return {**kept, **extra, "tags": _new_tags(before["tags"])}
