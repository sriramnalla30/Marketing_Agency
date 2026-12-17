"""Shapes shared by the tools and the agent loop.

A tool reads the dataset, computes, and returns facts. It never talks to the user and never decides where money goes
(`plan_budget` hands that to the planner). Every number a turn may quote is a fact in the ledger."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from pydantic import BaseModel

from ..application.contracts import AdItem, Check, Citation, ComparisonRow, Fact, Patch, Plan, iso_day
from ..format import day, money

MAX_ROWS = 50
# Record-ID prefix -> the table it is read from, for "rows read per table".
TABLES = {
    "scope": "case_scopes", "delivery": "delivery_report", "outcome-report": "outcome_reports",
    "secondary-report": "secondary_reports", "ad-limit": "ad_limits", "ad": "ads", "ab-test": "ab_tests",
    "video-segment": "video_segment_metrics", "case": "marketing_requests", "campaign": "campaign_briefs",
}


@dataclass(frozen=True)
class PlanSnapshot:
    """One booking the thread has made, kept so that a later one can be compared with it."""
    case_id: str
    budget_cents: int
    held_cents: int
    allocations: tuple[dict, ...]  # {"ad_id", "scope_id", "region", "amount_cents"}
    as_of: str
    question: str = ""


@dataclass(frozen=True)
class AgentState:
    """What a thread remembers. Only code writes it, from the tools that ran and the clicks made."""
    client: str | None = None
    campaign_id: str | None = None
    case_id: str | None = None
    region: str | None = None
    as_of: str | None = None
    deadline: str | None = None
    budget_cents: int | None = None
    secondary_limit_pct: float | None = None
    min_confirmed_outcomes: int | None = None  # a booking rule the user stated
    regions_only: tuple[str, ...] = ()  # the user's "only here"
    exclude_ad_ids: tuple[str, ...] = ()
    focus_ads: tuple[str, ...] = ()
    summary: str = ""
    pending_question: dict | None = None  # {"question": original words, "options": {id: {"label", "resolves"}}}
    plans: tuple[PlanSnapshot, ...] = ()  # newest last

    def dump(self) -> dict:
        return asdict(self)

    @classmethod
    def load(cls, data: dict | None) -> "AgentState":
        data = dict(data or {})
        data["plans"] = tuple(PlanSnapshot(**{**p, "allocations": tuple(p["allocations"])})
                              for p in data.get("plans") or ())
        for name in ("regions_only", "exclude_ad_ids", "focus_ads"):
            data[name] = tuple(data.get(name) or ())
        return cls(**data)


def shown(value, unit: str) -> str:
    """A value as the user reads it, and as an answer may quote it."""
    if value is None:
        return "not available"
    if unit in ("usd_cents", "usd_cents_per_outcome"):
        return money(int(value))
    if unit == "percent":
        return f"{value:g}%"
    if unit == "count":
        return f"{value:,}"
    if unit == "per_100":
        return f"{value:g} per 100"
    if unit == "date":
        return day(value) if isinstance(value, str) else str(value)
    return str(value)


class FactLedger:
    """The turn's facts, numbered F1, F2 ... in the order the tools found them."""

    def __init__(self):
        self._facts: list[Fact] = []

    def add(self, label: str, value, unit: str = "text", *, status: str = "confirmed", sources=(),
            formula: str = "", operands: dict | None = None, as_of: str | None = None, group: str | None = None,
            display: str = "") -> Fact:
        fact = Fact(id=f"F{len(self._facts) + 1}", label=label, value=value, unit=unit, status=status,
                    sources=tuple(dict.fromkeys(sources)), formula=formula, operands=operands, as_of=as_of,
                    group=group, display=display or shown(value, unit))
        self._facts.append(fact)
        return fact

    def all(self) -> tuple[Fact, ...]:
        return tuple(self._facts)

    def get(self, fact_id: str) -> Fact | None:
        return next((f for f in self._facts if f.id == fact_id), None)


@dataclass
class ToolResult:
    """What one tool call hands back. `for_model` is all the model sees of it."""
    facts: list[Fact] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)  # compact rows: IDs, names, a few values
    notes: list[str] = field(default_factory=list)  # one plain sentence each
    error: str = ""  # "ambiguous", or what went wrong and how to fix the call
    options: list[dict] = field(default_factory=list)  # {"label": str, "resolves": {slot: value}} for ask_user
    candidates: list[str] = field(default_factory=list)  # the closest entries of a name no search could place
    missing: bool = False  # nothing is called this: proven by two searches

    def for_model(self) -> dict:
        found: dict = {}
        if self.error:
            found["error"] = self.error
        if self.options:
            found["options"] = self.options
        if self.facts:
            found["facts"] = [{"id": f.id, "label": f.label, "value": f.display,
                               **({"status": f.status} if f.status != "confirmed" else {})} for f in self.facts]
        if self.rows:
            found["rows"] = self.rows[:MAX_ROWS]
            if len(self.rows) > MAX_ROWS:
                found["truncated"] = f"{len(self.rows) - MAX_ROWS} more rows are not shown"
        if self.notes:
            found["notes"] = self.notes
        return found or {"notes": ["nothing matched"]}


@dataclass
class ToolContext:
    """What the tools of one turn read from and write into."""
    store: object  # data.store.EvidenceStore
    catalog: object  # discovery.catalog.Catalog
    state: AgentState
    ledger: FactLedger = field(default_factory=FactLedger)
    client_factory: Callable | None = None  # () -> llm.client.LLMClient, for plan_budget and inspect_creative
    media: object | None = None  # creative.media.MediaLibrary
    usage: list = field(default_factory=list)  # llm.usage.UsageRow of the calls tools made
    question: str = ""  # the user's words this turn answers
    reads: dict[str, set] = field(default_factory=dict)  # table -> record IDs read by the current call
    rules: list[str] = field(default_factory=list)  # data rules applied this turn, in plain words
    understood: list[str] = field(default_factory=list)  # "Starbucks -> campaign_03 (client)"
    used: dict = field(default_factory=dict)  # state slots this turn's calls settled
    established_cases: set = field(default_factory=set)  # decisions the user (not the model) settled on
    rows: list[ComparisonRow] = field(default_factory=list)  # for the side panel
    ads: list[AdItem] = field(default_factory=list)
    plan: Plan | None = None
    plans_made: list[PlanSnapshot] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)  # the evaluator's checks of a plan
    citations: dict[str, Citation] = field(default_factory=dict)  # record ID -> citation
    warnings: list[str] = field(default_factory=list)
    index: object | None = None  # agent.retrieval.SearchIndex, built on first use
    matched: tuple = ()  # decisions the user's words and figures fit, and no other fits better
    figures: dict = field(default_factory=dict)  # figures and dates of the user's, as searches of this turn gave them
    ranked: list = field(default_factory=list)  # decisions the last search by words ranked, best first
    alternatives: list = field(default_factory=list)  # one plan for each decision the words fit

    def read(self, trace: list) -> None:
        """Count the records a store call returned, by table. `trace` is the list the store appended to."""
        for call in trace:
            for record_id in call.get("returned_ids", ()):
                table = TABLES.get(str(record_id).rsplit("_", 1)[0])
                if table:
                    self.reads.setdefault(table, set()).add(record_id)

    def note_rule(self, text: str) -> None:
        if text and text not in self.rules:
            self.rules.append(text)

    def note_understood(self, text: str) -> None:
        if text and text not in self.understood:
            self.understood.append(text)


@dataclass(frozen=True)
class Tool:
    name: str
    args: type[BaseModel]
    run: Callable[[ToolContext, BaseModel], ToolResult]
    purpose: str  # plain words for "How I got this", e.g. "Listed the campaign's ads"


def patch_of(state: AgentState) -> Patch:
    """The state's settings in the planner's terms."""
    return Patch(budget_cents=state.budget_cents, as_of=state.as_of, deadline=state.deadline,
                 secondary_limit_pct=state.secondary_limit_pct, regions=state.regions_only or None)


def iso(value: str | None) -> str | None:
    """A date written as YYYY-MM-DD, or None; ValueError says it is not one."""
    return iso_day(value or None)
