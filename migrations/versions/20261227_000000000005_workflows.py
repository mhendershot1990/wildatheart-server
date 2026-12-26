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
# What the server did on its own until now. Sidecars first: they have their clip's format too.
AUTOMATIC_TAGS = [
    {"match": {"role": "sidecar", "asset_type": "ocf"}, "asset_type": "ocf_sidecar"},
    *({"match": {"card_format": f}, "asset_type": "ocf"} for f in CAMERA_FORMATS),
    {"match": {"role": "card_index"}, "asset_type": "card_extras"},
]
ROLES = {"essence": "video", "system": "card_index"}

type Body = dict[str, Any]


def upgrade() -> None:
    _set_kinds("offload_template", "workflow")
    _templates_to_workflows()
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


def _templates_to_workflows() -> None:
    rows = op.get_bind().execute(
        sa.text("SELECT id, project_id, body FROM config WHERE kind = 'offload_template'")
    )
    for row_id, project_id, body in rows.fetchall():
        workflow = _to_workflow(json.loads(body), _copy_paths(project_id))
        op.execute(
            sa.text("UPDATE config SET body = :body WHERE id = :id").bindparams(
                body=json.dumps(workflow), id=row_id
            )
        )


def _copy_paths(project_id: int | None) -> dict[str, str]:
    """Each tag's path, if it has exactly one: until now the tag chose it."""
    rows = op.get_bind().execute(
        sa.text(
            "SELECT key, body FROM config WHERE kind = 'path_template' AND archived_at IS NULL"
            " AND (project_id IS NULL OR project_id = :project) ORDER BY project_id"
        ).bindparams(project=project_id)
    )
    bodies = {key: json.loads(body) for key, body in rows}  # a project's own replace the studio's
    found: dict[str, list[str]] = {}
    for key, body in bodies.items():
        if body["type"] == "copy" and body["folder"].split("/")[0] == "{project_path}":
            found.setdefault(body["asset_type"], []).append(key)
    paths = {tag: keys[0] for tag, keys in found.items() if len(keys) == 1}
    if "ocf" in paths:
        paths["card_extras"] = paths["ocf"]  # they went with the clips
    return paths


def _to_workflow(old: Body, paths: dict[str, str]) -> Body:
    """The rules' tags become the tag step; where each tag went becomes the copy step."""
    # Rules for sidecars, or to copy index files, never did anything.
    rules = [
        rule
        for rule in old["rules"]
        if rule["match_role"] != "sidecar"
        and (rule["match_role"] != "system" or rule["action"] == "skip")
    ]
    tags = [
        {
            "match": _match(rule),
            "asset_type": rule["asset_type"],
            "skip": rule["action"] == "skip",
        }
        for rule in rules
    ]
    copies = _copy_rows(old["layout"], [r for r in rules if r["action"] != "skip"], paths)
    return {
        "label": old["label"],
        "filter": None,
        "steps": [{"type": "tag", "rows": tags}, {"type": "copy", "rows": copies}],
        "destinations": old["destinations"],
        "verify_mode": old["verify_mode"],
        "extra_checksums": old["extra_checksums"],
    }


def _copy_rows(layout: str, rules: list[Body], paths: dict[str, str]) -> list[Body]:
    """One row per tag; a tag with a rule that did something else also gets a row per rule."""
    if layout == "as_is":  # it used no path, so the user picks one
        paths = {}
        rules = [rule for rule in rules if rule["action"] == "in_place"]
    keep = "together" if layout == "sort" else "all"
    usual = {
        tag: _copy_row({"asset_type": tag}, paths[tag], keep)
        for tag in dict.fromkeys([*(rule["asset_type"] for rule in rules), "ocf"])
        if tag in paths
    }
    pairs = [(rule, _rule_row(rule, layout, paths, keep)) for rule in rules]
    special = {
        rule["asset_type"]
        for rule, row in pairs
        if row and {**row, "match": None} != {**usual.get(rule["asset_type"], {}), "match": None}
    }
    own = [row for rule, row in pairs if row and rule["asset_type"] in special]
    return own + list(usual.values())


def _rule_row(rule: Body, layout: str, paths: dict[str, str], keep: str) -> Body | None:
    """The copy row of one rule; None if its tag had no single path."""
    match = _match(rule, rule["asset_type"])
    if rule["action"] == "in_place":
        return _copy_row(match, None, "all")
    path = rule["folder"] or paths.get(rule["asset_type"])
    if path is None:
        return None
    return _copy_row(match, path, "all" if layout == "sort" and rule["keep_subfolders"] else keep)


def _copy_row(match: Body, path: str | None, keep: str) -> Body:
    full = {"asset_type": None, "path": None, "card_format": None, "role": None, **match}
    return {"match": full, "path_template": path, "in_place": path is None, "keep": keep}


def _match(rule: Body, asset_type: str | None = None) -> Body:
    role = rule["match_role"]
    return {
        "asset_type": asset_type,
        "path": rule["match_glob"],
        "card_format": rule["match_card_format"],
        "role": ROLES.get(role, role),
    }


def _add_automatic_tags() -> None:
    now = utcnow().isoformat(timespec="milliseconds").replace("+00:00", "Z")
    op.execute(
        sa.text(
            "INSERT INTO config (kind, key, body, uuid, created_at, updated_at, version)"
            " VALUES ('app_setting', 'automatic_tags', :body, :uuid, :now, :now, 1)"
        ).bindparams(body=json.dumps({"value": AUTOMATIC_TAGS}), uuid=new_uuid(), now=now)
    )


def _change_offloads() -> None:
    rows = op.get_bind().execute(sa.text("SELECT id, layout, tags, previous_attempt FROM offloads"))
    for offload_id, layout, tags, previous in rows.fetchall():
        before = json.loads(previous) if previous else None
        op.execute(
            sa.text(
                "UPDATE offloads SET tags = :tags, previous_attempt = :previous WHERE id = :id"
            ).bindparams(
                tags=json.dumps(_new_tags(json.loads(tags), layout)),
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


def _new_tags(tags: dict[str, Body], layout: str) -> dict[str, Body]:
    return {path: _new_tag(tag, layout) for path, tag in tags.items()}


def _new_tag(tag: Body, layout: str) -> Body:
    """A picked path keeps all folders now, so a sorted one says that it doesn't."""
    renamed = {"path_template" if k == "folder" else k: v for k, v in tag.items()}
    keep = renamed.pop("keep_subfolders", None)
    if keep is None and layout == "sort" and "path_template" in renamed:
        keep = False
    if keep is not None:
        renamed["keep"] = "all" if keep else "together"
    return renamed


def _new_attempt(before: Body) -> Body:
    dropped = {"layout", "as_is_folder", "template_id"}
    kept = {name: value for name, value in before.items() if name not in dropped}
    extra = {"workflow_id": before.get("template_id"), "copy_rows": []}
    return {**kept, **extra, "tags": _new_tags(before["tags"], before["layout"])}
