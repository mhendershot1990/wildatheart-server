"""Turning a grouped source into a copy plan (dev-docs/03 Copy plans).

First what each asset is, then where it goes. The tag is the user's, else the workflow's, else
an automatic one. The path is the one the user picked for the file, else that of the first
matching copy row: the user's own rows, then the workflow's. A file without a tag or a path
stops the commit. Everything is decided per asset, never per file, so a clip is never split.
"""

from dataclasses import dataclass, replace

from sqlalchemy.orm import Session

from wah_server.models import (
    AssetType,
    FileRole,
    KeepFolders,
    MatchRole,
    PlanSource,
    PlanState,
    Project,
)
from wah_server.models.config_bodies.workflows import TagRow
from wah_server.services.asset_types import get_active_type
from wah_server.services.automatic_tags import load_automatic_tags
from wah_server.services.clip_grouping import ClipGroup, Grouping, container, under_root
from wah_server.services.plan_exclusions import Exclusions
from wah_server.services.plan_model import Decision, Plan, PlanInputs, PlannedClip, PlannedFile
from wah_server.services.plan_places import Places, card_details, kept_folders
from wah_server.services.plan_rows import RowLookup, Subject, clip_subject
from wah_server.services.plan_tags import Covering, TagLookup


def build_plan(db: Session, project: Project, inputs: PlanInputs, grouping: Grouping) -> Plan:
    """Decide what every asset is and where it goes."""
    decider = _Decider(db, project, inputs, grouping)
    clips = [decider.clip(clip) for clip in grouping.clips]
    loose = [decider.index_file(path, role) for path, role in grouping.loose.items()]
    return Plan(clips, loose, decider.places.folders.missing)


@dataclass(frozen=True)
class _Tagged:
    """What a file is, and who said so."""

    subject: Subject  # with its final tag
    source: PlanSource | None
    taken: bool  # the workflow works on it
    row: TagRow | None = None  # the workflow's

    @property
    def skipped(self) -> bool:
        return self.row is not None and self.row.skip


class _Decider:
    def __init__(
        self, db: Session, project: Project, inputs: PlanInputs, grouping: Grouping
    ) -> None:
        self.db = db
        self.grouping = grouping
        self.automatic = load_automatic_tags(db)
        self.rows = RowLookup(inputs.workflow, inputs.copy_rows)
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
        tagged = self._tag(clip_subject(clip), cover, self.automatic.for_clip(clip))
        box = container(first, clip.rule, self.grouping.card_roots)
        decision = self._decide(tagged, cover, box, excluded=self.excluded.covers_clip(clip))
        self._lead(first, decision)
        sidecar = self.automatic.for_sidecars(clip, tagged.subject.asset_type)
        return PlannedClip(clip, decision, self._asset_type(sidecar))

    def index_file(self, path: str, role: FileRole) -> PlannedFile:
        """A card's index files go with its clips, unless the user tags them. Clutter such as
        .DS_Store is never copied."""
        cover = self.tags.covering([path])
        excluded = path in self.grouping.clutter or self.excluded.covers(path)
        automatic = self.automatic.for_index_file(path)
        tagged = self._tag(Subject((path,), MatchRole.CARD_INDEX), cover, automatic)
        if tagged.source is PlanSource.TAG:
            box = container(path, "", self.grouping.card_roots)
            decision = self._decide(tagged, cover, box, excluded=excluded)
            return PlannedFile(path, role, decision.asset_type, decision)
        kind = self._asset_type(automatic)
        source = PlanSource.AUTOMATIC if automatic else None
        lead = self.leads.get(under_root(path, self.grouping.card_roots) or "")
        if lead is None or excluded or tagged.skipped:
            shot = self.card.shot(cover, KeepFolders.ALL, "")
            decision = Decision(PlanState.NOT_PLANNED, kind, source, shot, tagged.row)
        else:
            decision = replace(
                lead, asset_type=kind, source=source, tag_row=None, tag_path=cover.entry
            )
        return PlannedFile(path, role, kind, decision)

    def _lead(self, first: str, decision: Decision) -> None:
        """A card's index files go with its first copied clip, else its first one in place."""
        card = under_root(first, self.grouping.card_roots)
        if card is None or decision.state is PlanState.NOT_PLANNED:
            return
        lead = self.leads.get(card)
        if lead is None or (lead.state, decision.state) == (PlanState.IN_PLACE, PlanState.PLANNED):
            self.leads[card] = decision

    def _tag(self, subject: Subject, cover: Covering, automatic: str | None) -> _Tagged:
        """The user's tag, else the workflow's first matching row, else the automatic tag."""
        by_user = cover.text("asset_type")
        before = subject.tagged(by_user or automatic)
        taken = self.rows.takes(before)
        if by_user:
            return _Tagged(before, PlanSource.TAG, taken)
        row = self.rows.tag_row(before) if taken else None
        if row is None or row.skip:
            return _Tagged(before, PlanSource.AUTOMATIC if automatic else None, taken, row)
        return _Tagged(subject.tagged(row.asset_type), PlanSource.WORKFLOW, taken, row)

    def _decide(self, tagged: _Tagged, cover: Covering, box: str, *, excluded: bool) -> Decision:
        """Whether it is copied and, if it has a tag, through which path."""
        row = self.rows.copy_row(tagged.subject, taken=tagged.taken)
        by_hand = cover.text("path_template")
        state = PlanState.PLANNED
        if excluded or tagged.skipped:
            state = PlanState.NOT_PLANNED
        elif row and row.in_place and not by_hand:
            state = PlanState.IN_PLACE
        decision = Decision(
            state=state,
            asset_type=self._asset_type(tagged.subject.asset_type),
            source=tagged.source,
            shot=self.card.shot(cover, kept_folders(cover, row), box),
            tag_row=tagged.row,
            copy_row=row,
            tag_path=cover.entry,
        )
        if state is not PlanState.PLANNED or decision.asset_type is None:
            return decision
        return self.places.placed(decision, cover, box, tagged.subject.paths[0])

    def _asset_type(self, key: str | None) -> AssetType | None:
        if key is None:
            return None
        if key not in self.types:
            self.types[key] = get_active_type(self.db, key)
        return self.types[key]
