"""workflows replace job recipes, smaller render presets, and the Resolve queue

Revision ID: 000000000007
Revises: 000000000006
Create Date: 2026-12-28 09:00:00
"""

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "000000000007"
down_revision: str | None = "000000000006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = (
    "path_template",
    "workflow",
    "project_field",
    "render_preset",
    "resolve_project",
    "app_setting",
    "file_types",
)
MOVED = ("asset_type", "path_template", "link_as_proxy")  # from the preset to the render step
UNFINISHED = "status IN ('queued', 'claimed', 'running')"
INGEST = ("tag", "copy")
NO_CONDITIONS = {"asset_type": None, "path": None, "card_format": None, "role": None}

type Body = dict[str, Any]


def upgrade() -> None:
    _mark_proxies()
    presets = {key: body for _, key, body in _bodies("render_preset")}
    _recipes_to_workflows(presets)
    for row_id, _, body in _bodies("render_preset"):
        _save(row_id, {k: v for k, v in body.items() if k not in MOVED})
    _set_kinds(KINDS)
    _change_items()
    _change_jobs()


def _mark_proxies() -> None:
    op.add_column(
        "assets", sa.Column("is_proxy", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.execute(
        "UPDATE assets SET is_proxy = 1 WHERE source_asset_id IS NOT NULL AND render_preset_id IN"
        " (SELECT id FROM config WHERE json_extract(body, '$.link_as_proxy') = 1)"
    )
    with op.batch_alter_table("assets") as batch:
        batch.alter_column("is_proxy", server_default=None)


def _recipes_to_workflows(presets: dict[str, Body]) -> None:
    taken = {key for _, key, _ in _bodies("workflow", "project_id IS NULL")}
    for row_id, key, body in _bodies("job_recipe"):
        workflow = {
            "label": body["label"],
            "filter": None,
            "steps": [_new_step(step, presets) for step in body["steps"]],
            "destinations": [],
            "verify_mode": "verified_with_source",
            "extra_checksums": [],
        }
        _save(row_id, workflow)
        free = _free_key(key, taken)
        taken.add(free)
        op.execute(
            sa.text("UPDATE config SET kind = 'workflow', key = :key WHERE id = :id").bindparams(
                key=free, id=row_id
            )
        )


def _free_key(key: str, taken: set[str]) -> str:
    """An offload workflow may already have the recipe's key."""
    if key not in taken:
        return key
    names = (f"{key[:22]}_resolve{n}" for n in ("", *range(2, 100)))
    return next(name for name in names if name not in taken)


def _new_step(step: Body, presets: dict[str, Body]) -> Body:
    if step["type"] == "import":
        return {**step, "match": None}
    if step["type"] == "sync_audio":
        return _new_sync(step)
    if step["type"] == "render":
        preset = presets[step["preset"]]
        per_clip = step["per"] == "clip"
        moved = {name: preset[name] for name in MOVED}
        moved["link_as_proxy"] = moved["link_as_proxy"] and per_clip
        return {**step, **moved, "match": None}
    return step


def _new_sync(options: Body) -> Body:
    """The asset type becomes the match, and `audio_match` gets a clearer name."""
    kept = {k: v for k, v in options.items() if k not in ("audio_asset_type", "audio_match")}
    match = {**NO_CONDITIONS, "asset_type": options["audio_asset_type"]}
    return {**kept, "match": match, "audio_from": options["audio_match"]}


def _change_items() -> None:
    """Each item says which steps use it: the sync step, or the per-clip renders."""
    op.add_column(
        "resolve_job_items", sa.Column("steps", sa.JSON(), nullable=False, server_default="[]")
    )
    for job_id, steps in _job_steps():
        used = {
            "audio": [i for i, s in enumerate(steps) if s["type"] == "sync_audio"],
            "video": [
                i
                for i, s in enumerate(steps)
                if s["type"] == "render" and s["options"].get("per") == "clip"
            ],
        }
        for role, indexes in used.items():
            op.execute(
                sa.text(
                    "UPDATE resolve_job_items SET steps = :steps WHERE job_id = :job AND role = :role"
                ).bindparams(steps=json.dumps(indexes), job=job_id, role=role)
            )
    with op.batch_alter_table("resolve_job_items") as batch:
        batch.alter_column("steps", server_default=None)


def _change_jobs() -> None:
    for job_id, steps in _job_steps():
        for step in steps:
            if step["type"] == "sync_audio" and "audio_asset_type" in step["options"]:
                step["options"] = _new_sync(step["options"])
        _save_steps(job_id, steps)
    op.add_column(
        "resolve_jobs",
        sa.Column("queue_position", sa.Integer(), nullable=False, server_default="0"),
    )
    op.execute(
        "UPDATE resolve_jobs SET queue_position = (SELECT place FROM (SELECT id,"
        " row_number() OVER (ORDER BY priority DESC, id) AS place FROM resolve_jobs"
        f" WHERE {UNFINISHED}) AS queue WHERE queue.id = resolve_jobs.id) WHERE {UNFINISHED}"
    )
    with op.batch_alter_table("resolve_jobs") as batch:
        batch.drop_index("ix_resolve_jobs_claim")
        batch.drop_constraint("fk_resolve_jobs_recipe_id_config", type_="foreignkey")
        batch.alter_column(
            "recipe_id", new_column_name="workflow_id", existing_type=sa.Integer(), nullable=True
        )
        batch.drop_column("priority")
        batch.alter_column("queue_position", server_default=None)
        batch.create_index("ix_resolve_jobs_claim", ["status", "queue_position"])
    with op.batch_alter_table("resolve_jobs") as batch:
        batch.create_foreign_key(
            "fk_resolve_jobs_workflow_id_config",
            "config",
            ["workflow_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    """Resolve workflows become recipes again. What doesn't fit the old rules is lost: jobs
    with steps picked by hand, and the Resolve steps of full workflows."""
    op.execute(
        "UPDATE assets SET resolve_job_id = NULL WHERE resolve_job_id IN"
        " (SELECT id FROM resolve_jobs WHERE workflow_id IS NULL)"
    )
    op.execute(
        "DELETE FROM resolve_job_items WHERE job_id IN"
        " (SELECT id FROM resolve_jobs WHERE workflow_id IS NULL)"
    )
    op.execute("DELETE FROM resolve_jobs WHERE workflow_id IS NULL")
    _set_kinds((*KINDS, "job_recipe"))
    _restore_presets()
    _workflows_to_recipes()
    _restore_jobs()
    with op.batch_alter_table("resolve_job_items") as batch:
        batch.drop_column("steps")
    with op.batch_alter_table("assets") as batch:
        batch.drop_column("is_proxy")


def _restore_presets() -> None:
    """A preset gets back what the first render step using it says."""
    usual = {"asset_type": "proxy", "path_template": "proxy", "link_as_proxy": False}
    renders: dict[str, Body] = {}
    for _, _, body in _bodies("workflow"):
        for step in body["steps"]:
            if step["type"] == "render":
                renders.setdefault(step["preset"], {name: step[name] for name in MOVED})
    for row_id, key, body in _bodies("render_preset"):
        _save(row_id, {**body, **renders.get(key, usual)})


def _workflows_to_recipes() -> None:
    for row_id, _, body in _bodies("workflow"):
        ingest = [step for step in body["steps"] if step["type"] in INGEST]
        resolve = [_old_step(step) for step in body["steps"] if step["type"] not in INGEST]
        if ingest or not resolve:
            _save(row_id, {**body, "steps": ingest or [{"type": "tag", "rows": []}]})
            continue
        _save(row_id, {"label": body["label"], "description": None, "steps": resolve})
        op.execute(
            sa.text("UPDATE config SET kind = 'job_recipe' WHERE id = :id").bindparams(id=row_id)
        )


def _old_step(step: Body) -> Body:
    if step["type"] == "sync_audio":
        return _old_sync(step)
    lost = ("match", *MOVED) if step["type"] == "render" else ("match",)
    return {k: v for k, v in step.items() if k not in lost}


def _old_sync(options: Body) -> Body:
    kept = {k: v for k, v in options.items() if k not in ("match", "audio_from")}
    tag = options["match"]["asset_type"] or "audio_original"
    return {**kept, "audio_asset_type": tag, "audio_match": options["audio_from"]}


def _restore_jobs() -> None:
    for job_id, steps in _job_steps():
        for step in steps:
            if step["type"] == "sync_audio" and "match" in step["options"]:
                step["options"] = _old_sync(step["options"])
        _save_steps(job_id, steps)
    with op.batch_alter_table("resolve_jobs") as batch:
        batch.drop_index("ix_resolve_jobs_claim")
        batch.drop_constraint("fk_resolve_jobs_workflow_id_config", type_="foreignkey")
        batch.alter_column(
            "workflow_id", new_column_name="recipe_id", existing_type=sa.Integer(), nullable=False
        )
        batch.drop_column("queue_position")
        batch.add_column(sa.Column("priority", sa.Integer(), nullable=False, server_default="0"))
    with op.batch_alter_table("resolve_jobs") as batch:
        batch.alter_column("priority", server_default=None)
        batch.create_index("ix_resolve_jobs_claim", ["status", "priority", "id"])
        batch.create_foreign_key(
            "fk_resolve_jobs_recipe_id_config", "config", ["recipe_id"], ["id"], ondelete="RESTRICT"
        )


def _set_kinds(kinds: tuple[str, ...]) -> None:
    allowed = ", ".join(f"'{kind}'" for kind in kinds)
    with op.batch_alter_table("config") as batch:
        batch.drop_constraint("configkind", type_="check")
        batch.create_check_constraint("configkind", f"kind IN ({allowed})")


def _bodies(kind: str, where: str = "1") -> list[tuple[int, str, Body]]:
    rows = op.get_bind().execute(
        sa.text(
            f"SELECT id, key, body FROM config WHERE kind = :kind AND {where} ORDER BY id"
        ).bindparams(kind=kind)
    )
    return [(row_id, key, json.loads(body)) for row_id, key, body in rows]


def _save(row_id: int, body: Body) -> None:
    op.execute(
        sa.text("UPDATE config SET body = :body WHERE id = :id").bindparams(
            body=json.dumps(body), id=row_id
        )
    )


def _job_steps() -> list[tuple[int, list[Body]]]:
    rows = op.get_bind().execute(sa.text("SELECT id, steps FROM resolve_jobs"))
    return [(job_id, json.loads(steps)) for job_id, steps in rows]


def _save_steps(job_id: int, steps: list[Body]) -> None:
    op.execute(
        sa.text("UPDATE resolve_jobs SET steps = :steps WHERE id = :id").bindparams(
            steps=json.dumps(steps), id=job_id
        )
    )
