"""Turning a grouped source into a copy plan (dev-docs/03 Copy plans).

First which copy job takes each asset and what it is, then where it goes. The path is the one
the user picked for the file, else that of the first matching copy row: the user's own rows,
then the workflow's. What no job takes waits for one. Everything is decided per asset, never
per file, so a clip is never split.
"""

from dataclasses import replace

from sqlalchemy.orm import Session

from wah_server.models import (
    AssetType,
    FileRole,
    MatchRole,
    PlanSource,
    PlanState,
    Project,
)
from wah_server.services.asset_types import get_active_type
from wah_server.services.automatic_tags import load_automatic_tags
from wah_server.services.clip_grouping import ClipGroup, Grouping, container, under_root
from wah_server.services.plan_exclusions import Exclusions
from wah_server.services.plan_model import (
    Decision,
    Plan,
    PlanInputs,
    PlannedClip,
    PlannedFile,
)
from wah_server.services.plan_places import Places, card_details, kept_folders
from wah_server.services.plan_rows import Subject, clip_subject
from wah_server.services.plan_tags import Covering, TagLookup
from wah_server.services.plan_takers import Taker, Takers, Wanted

# Which clips a card's index files go with, best first.
LEADS = [PlanState.PLANNED, PlanState.IN_PLACE, PlanState.WAITING]


def build_plan(db: Session, project: Project, inputs: PlanInputs, grouping: Grouping) -> Plan:
    """Decide what every asset is and where it goes."""
    decider = _Decider(db, project, inputs, grouping)
    clips = [decider.clip(clip) for clip in grouping.clips]
    decider.lead_from_planned()
    loose = [decider.index_file(path, role) for path, role in grouping.loose.items()]
    return Plan(clips, loose, decider.places.folders.missing)


class _Decider:
    def __init__(
        self, db: Session, project: Project, inputs: PlanInputs, grouping: Grouping
    ) -> None:
        self.db = db
        self.grouping = grouping
        self.automatic = load_automatic_tags(db)
        self.takers = Takers(inputs.workflows, inputs.copy_rows)
        self.tags = TagLookup(inputs.tags)
        self.excluded = Exclusions(inputs.excluded)
        self.places = Places(db, project, inputs.user)
        self.types: dict[str, AssetType] = {}
        self.card = card_details(project, inputs)
        self.leads: dict[str, Decision] = {}  # by card: see _lead

    def clip(self, clip: ClipGroup) -> PlannedClip:
        """The plan for one asset."""
        first = clip.members[0][0]
        cover = self.tags.covering([path for path, _ in clip.members])
        wanted = self.takers.of(clip_subject(clip), cover, self.automatic.for_clip(clip))
        box = container(first, clip.rule, self.grouping.card_roots)
        if self.excluded.covers_clip(clip):
            decision = self._untaken(wanted.untaken, cover, box, PlanState.NOT_PLANNED)
        else:
            decision = self._decide(wanted, cover, box, first)
        self._lead(first, decision)
        kind = decision.asset_type.key if decision.asset_type else None
        return PlannedClip(
            clip, decision, self._asset_type(self.automatic.for_sidecars(clip, kind))
        )

    def lead_from_planned(self) -> None:
        """Index files that wait go where their card's clips would, had those still waited."""
        roots = {under_root(path, self.grouping.card_roots) for path in self.grouping.loose}
        for clip in self.grouping.planned:
            root = under_root(clip.members[0][0], self.grouping.card_roots)
            if root is not None and root in roots - self.leads.keys():
                self.clip(clip)

    def index_file(self, path: str, role: FileRole) -> PlannedFile:
        """A card's index files go with its clips, unless the user tags them. Clutter such as
        .DS_Store is never copied."""
        cover = self.tags.covering([path])
        automatic = self.automatic.for_index_file(path)
        subject = Subject((path,), MatchRole.CARD_INDEX)
        excluded = path in self.grouping.clutter or self.excluded.covers(path)
        if cover.text("asset_type") and not excluded:
            box = container(path, "", self.grouping.card_roots)
            decision = self._decide(self.takers.of(subject, cover, automatic), cover, box, path)
            return PlannedFile(path, role, decision.asset_type, decision)
        source = PlanSource.AUTOMATIC if automatic else None
        lead = self.leads.get(under_root(path, self.grouping.card_roots) or "")
        skip = self.takers.skips(lead.workflow, subject.tagged(automatic)) if lead else None
        if lead is None or excluded or skip:
            untaken = Taker(None, automatic, source, skip)
            decision = self._untaken(untaken, cover, "", PlanState.NOT_PLANNED)
        else:
            kind = self._asset_type(automatic)
            decision = replace(
                lead, asset_type=kind, source=source, clash=(), tag_row=None, tag_path=cover.entry
            )
        return PlannedFile(path, role, decision.asset_type, decision)

    def _lead(self, first: str, decision: Decision) -> None:
        """A card's index files go with its first copied clip, else its first one in place."""
        card = under_root(first, self.grouping.card_roots)
        if card is None or decision.state not in LEADS:
            return
        lead = self.leads.get(card)
        if lead is None or LEADS.index(decision.state) < LEADS.index(lead.state):
            self.leads[card] = decision

    def _decide(self, wanted: Wanted, cover: Covering, box: str, first: str) -> Decision:
        """Taken by the one job that wants it, skipped by a workflow, or waiting."""
        if len(wanted.takers) == 1:
            return self._taken(wanted.takers[0], cover, box, first)
        if not wanted.takers and wanted.skip_row:
            skipped = replace(wanted.untaken, tag_row=wanted.skip_row)
            return self._untaken(skipped, cover, box, PlanState.NOT_PLANNED)
        waiting = self._untaken(wanted.untaken, cover, box, PlanState.WAITING)
        return replace(waiting, clash=tuple(t.workflow for t in wanted.takers if t.workflow))

    def _taken(self, taker: Taker, cover: Covering, box: str, first: str) -> Decision:
        row = taker.copy_row
        in_place = row is not None and row.in_place and not cover.text("path_template")
        decision = Decision(
            state=PlanState.IN_PLACE if in_place else PlanState.PLANNED,
            asset_type=self._asset_type(taker.asset_type),
            source=taker.source,
            shot=self.card.shot(cover, kept_folders(cover, row), box),
            workflow=taker.workflow,
            tag_row=taker.tag_row,
            copy_row=row,
            tag_path=cover.entry,
        )
        if in_place or decision.asset_type is None:
            return decision
        return self.places.placed(decision, cover, box, first)

    def _untaken(self, taker: Taker, cover: Covering, box: str, state: PlanState) -> Decision:
        return Decision(
            state=state,
            asset_type=self._asset_type(taker.asset_type),
            source=taker.source,
            shot=self.card.shot(cover, kept_folders(cover, None), box),
            tag_row=taker.tag_row,
            tag_path=cover.entry,
        )

    def _asset_type(self, key: str | None) -> AssetType | None:
        if key is None:
            return None
        if key not in self.types:
            self.types[key] = get_active_type(self.db, key)
        return self.types[key]
