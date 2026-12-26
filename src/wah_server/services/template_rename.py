"""Rename a template variable everywhere it is saved (dev-docs/02 config).

A field key or group token can be renamed until a project uses it; saved templates that
mention it are rewritten so they keep filling. Jobs already sent keep the steps they ran with.
"""

import json

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from wah_server.models import Config, JobRecipe, PathProfile, Project, ResolveProject
from wah_server.services import config_store

HOLD_TEMPLATES: tuple[type[Config], ...] = (PathProfile, ResolveProject, JobRecipe)


def rename_variable(db: Session, old: str, new: str, *, dotted: bool) -> None:
    """Rewrite `{old}`, `{old:…}` (and `{old.x}` when dotted) to `new` in saved templates."""
    for suffix in ["}", ":"] + (["."] if dotted else []):
        before, after = "{" + old + suffix, "{" + new + suffix
        for model in HOLD_TEMPLATES:
            for row in db.scalars(select(model)):
                body = json.dumps(row.body).replace(before, after)
                config_store.change(db, row, json.loads(body))
        template = Project.destination_template
        db.execute(
            update(Project)
            .where(func.instr(template, before) > 0)
            .values(destination_template=func.replace(template, before, after))
        )
