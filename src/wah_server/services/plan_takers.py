"""Which copy job takes an asset (dev-docs/03 Copy plans).

A workflow takes it when its filter fits and one of its rows matches. What no workflow takes
is the user's own job's, if they placed it by hand. Several takers are a clash that the user
settles, by picking one, or several that copy it to different places; the order of the
workflows never does.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from wah_server.models import PlanSource
from wah_server.models.config_bodies import WorkflowBody
from wah_server.models.config_bodies.workflows import CopyRow, TagRow
from wah_server.services.plan_rows import Subject, first_row, matches
from wah_server.services.plan_tags import Covering


@dataclass(frozen=True)
class Taker:
    """What one job would do with an asset."""

    workflow: str | None  # null: placed by hand
    asset_type: str | None
    source: PlanSource | None
    tag_row: TagRow | None = None
    copy_row: CopyRow | None = None


@dataclass(frozen=True)
class Wanted:
    takers: list[Taker]
    untaken: Taker  # its tag when no job, or more than one, takes it
    skip_row: TagRow | None = None  # of a workflow that skips it


class Takers:
    """The rows of every workflow picked, and the user's own copy rows."""

    def __init__(self, workflows: Mapping[str, WorkflowBody], copy_rows: Sequence[CopyRow]) -> None:
        self.workflows = workflows
        self.copy_rows = copy_rows

    def of(self, subject: Subject, cover: Covering, automatic: str | None) -> Wanted:
        """Everyone who wants it. The user's tag beats a tag row, which beats the automatic tag."""
        by_user = cover.text("asset_type")
        before = subject.tagged(by_user or automatic)
        source = PlanSource.AUTOMATIC if automatic else None
        untaken = Taker(None, before.asset_type, PlanSource.TAG if by_user else source)
        rows = {} if by_user else self._tag_rows(before)
        takers = [
            taker
            for uuid in self.workflows
            if self._fits(uuid, before)
            and (taker := self._taker(uuid, before, untaken, rows.get(uuid)))
        ]
        if picked := cover.many("workflows"):
            takers = [taker for taker in takers if taker.workflow in picked]
        by_hand = first_row(self.copy_rows, before)
        if not takers and (by_hand or cover.many("path_templates")):
            takers = [Taker(None, before.asset_type, untaken.source, copy_row=by_hand)]
        skip = next((row for row in rows.values() if row.skip), None)
        return Wanted(takers, untaken, skip)

    def skips(self, uuid: str | None, subject: Subject) -> TagRow | None:
        """The row with which a workflow skips an index file of a card it takes clips from.
        Its filter doesn't count: it is about the clips."""
        workflow = self.workflows.get(uuid or "")
        row = first_row(workflow.tag_rows, subject) if workflow else None
        return row if row and row.skip else None

    def _tag_rows(self, subject: Subject) -> dict[str, TagRow]:
        """Each workflow's first matching tag row."""
        found = {
            uuid: first_row(workflow.tag_rows, subject)
            for uuid, workflow in self.workflows.items()
            if self._fits(uuid, subject)
        }
        return {uuid: row for uuid, row in found.items() if row is not None}

    def _taker(
        self, uuid: str, before: Subject, untaken: Taker, row: TagRow | None
    ) -> Taker | None:
        if row is not None and row.skip:
            return None
        tagged = before.tagged(row.asset_type) if row else before
        own = first_row(self.workflows[uuid].copy_rows, tagged)
        if row is None and own is None:
            return None
        source = PlanSource.WORKFLOW if row else untaken.source
        copy_row = first_row(self.copy_rows, tagged) or own
        return Taker(uuid, tagged.asset_type, source, row, copy_row)

    def _fits(self, uuid: str, subject: Subject) -> bool:
        wanted = self.workflows[uuid].filter
        return wanted is None or matches(wanted, subject)
