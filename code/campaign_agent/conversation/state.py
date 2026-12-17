"""The merge of a parent turn with what the user says next. Explicit on purpose: money, dates and places are only
ever carried within one decision, never silently into another one."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace

from ..application.contracts import Patch
from ..discovery.types import Scenario
from ..format import day

NOT_CARRIED = "The budget, dates, limit and places you set for the earlier decision were not carried over to this one."


@dataclass(frozen=True)
class Frame:
    """What one turn leaves for its children."""
    campaign_id: str | None = None
    scenario_id: str | None = None
    regions: tuple[str, ...] = ()  # where the user is looking
    ad_ids: tuple[str, ...] = ()  # which ads the user is looking at
    patch: Patch = Patch()  # what the user set so far; its regions and ad_ids say where money may go at all
    answer: str = ""  # "inventory", "compare" or "book": what a changed value works out again
    plan_turn_id: str | None = None  # the last booking in this line of the conversation
    evidence_turn_id: str | None = None  # the turn whose rows a "why" is about

    def dump(self) -> dict:
        return {**asdict(replace(self, patch=Patch())), "patch": self.patch.changes()}

    @classmethod
    def load(cls, data: dict) -> "Frame":
        lists = {name: tuple(data.get(name) or ()) for name in ("regions", "ad_ids")}
        return cls(**{**data, **lists, "patch": Patch(**(data.get("patch") or {}))})


def merge_patch(base: Patch, update: Patch) -> Patch:
    return Patch(**{**base.changes(), **update.changes()})


def unknown_names(scenario: Scenario, patch: Patch, delivered: tuple) -> dict[str, str]:
    """Places and ads the decision does not have. Passing them on would silently book nothing, or something else."""
    places = {scope.region.casefold() for scope in scenario.scopes}
    wrong = {"regions": [r for r in patch.regions or () if r.casefold() not in places],
             "ad_ids": [a for a in patch.ad_ids or () if a not in delivered]}
    words = {"regions": "not a place of this decision", "ad_ids": "not an ad that ran for this decision"}
    return {field: f"{', '.join(names)}: {words[field]}." for field, names in wrong.items() if names}


def carry(parent: Frame | None, campaign_id: str | None, scenario_id: str | None) -> tuple[Frame, tuple[str, ...]]:
    """(what the next decision starts from, what to tell the user was left behind)."""
    if parent and (parent.campaign_id, parent.scenario_id) == (campaign_id, scenario_id):
        return parent, ()
    dropped = (NOT_CARRIED,) if parent and parent.patch.changes() else ()
    return Frame(campaign_id=campaign_id, scenario_id=scenario_id), dropped


def date_errors(scenario: Scenario, patch: Patch) -> dict[str, str]:
    """A result cannot be needed before the evidence was read; the error names the date the user moved."""
    as_of, deadline = patch.as_of or scenario.as_of, patch.deadline or scenario.deadline
    if not deadline or deadline >= as_of:
        return {}
    field = "deadline" if patch.deadline else "as_of"
    return {field: f"The deadline {day(deadline)} is before the evidence cutoff {day(as_of)}."}
