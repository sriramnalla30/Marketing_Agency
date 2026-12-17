"""Shared shapes of the conversational desk, used by the service, the HTTP API, the replay demo and the page.

Strict: unknown fields are refused. Money is integer cents, dates are ISO business dates, rate limits are percentage
points (10.0 means 10%). No provider types here.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

CONTRACT_VERSION = 1
MESSAGE_LIMIT = 2000
MONEY_LIMIT_CENTS = 100_000_000

Mode = Literal["replay", "offline", "live"]
Status = Literal["clarify", "no_match", "answered", "partial", "failed", "unresolved"]
IntentKind = Literal["inventory", "compare", "book", "explain", "change", "new_topic", "unsupported"]
FactStatus = Literal["confirmed", "pending", "unavailable", "partial", "derived", "hypothetical", "user_set"]
Origin = Literal["scenario", "user", "derived"]
Unit = Literal["usd_cents", "percent", "count", "date", "usd_cents_per_outcome", "per_100", "text"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def iso_day(value: str | None) -> str | None:
    """A date written as YYYY-MM-DD and no other way: dates are compared as text against the records."""
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("write the date as YYYY-MM-DD")
    date.fromisoformat(value)
    return value


class Patch(Model):
    """What a user may change. Everything else comes from the scenario or the dataset."""
    budget_cents: int | None = Field(None, ge=0, le=MONEY_LIMIT_CENTS)
    as_of: str | None = None
    deadline: str | None = None
    secondary_limit_pct: float | None = Field(None, ge=0, le=100, allow_inf_nan=False)
    regions: tuple[str, ...] | None = None  # "only in Boston": fund nothing elsewhere
    ad_ids: tuple[str, ...] | None = None

    _days = field_validator("as_of", "deadline")(iso_day)

    def changes(self) -> dict:
        return {name: value for name, value in self.model_dump().items() if value is not None}


class AskInput(Model):
    client_request_id: str = Field(min_length=1, max_length=100)
    parent_turn_id: str | None = None
    message: str = Field("", max_length=MESSAGE_LIMIT)
    choice_id: str | None = None  # answers the pending question of the parent turn
    scenario_id: str | None = None  # "replay an original request": the decision snapshot to start from
    patch: Patch = Patch()
    mode: Mode = "offline"


class Context(Model):
    thread_id: str
    workspace: str = "local"


class ScenarioChoice(Model):
    """One decision snapshot offered to the user. Its internal ID stays on the server."""
    id: str
    label: str
    as_of: str
    deadline: str | None = None
    budget_cents: int
    regions: tuple[str, ...]
    audience: str = ""
    objective: str
    ad_ids: tuple[str, ...] = ()


class Fact(Model):
    id: str
    label: str
    value: int | float | str | None
    unit: Unit
    status: FactStatus
    sources: tuple[str, ...] = ()  # citation IDs
    operands: dict[str, int | float] | None = None
    group: str | None = None
    display: str = ""  # the value as it is shown and as an answer may quote it: "$6", "12%", "8"
    formula: str = ""  # "$72 / 12 = $6"
    as_of: str | None = None  # None: from every report in the archive


class Citation(Model):
    id: str  # the source record's ID
    kind: str
    visible_on: str | None = None
    excerpt: str
    scenario: str | None = None


class ComparisonRow(Model):
    """One ad in one placement, from the evidence visible at the cutoff."""
    key: str
    ad_id: str
    ad_label: str
    format: str
    scope_id: str
    region: str
    spend_cents: int | None = None
    outcomes: int | None = None
    cost_per_outcome_cents: int | None = None
    outcome_status: str = "unavailable"
    rate_pct: float | None = None
    rate_numerator: int | None = None
    rate_denominator: int | None = None
    rate_status: str = "unavailable"
    rate_name: str = ""
    limit_pct: float | None = None
    operator: str = "<="
    meets_limit: bool | None = None
    eligible: bool = True
    cap_cents: int | None = None
    blocked: tuple[str, ...] = ()  # plain reasons this cannot be booked
    sources: tuple[str, ...] = ()


class AdItem(Model):
    """Inventory: an ad that has delivery history. History is not eligibility."""
    ad_id: str
    ad_label: str
    format: str
    ad_copy: str = ""
    cta: str = ""
    regions: tuple[str, ...] = ()
    deliveries: int = 0
    scenarios: int = 0
    note: str = ""


class Allocation(Model):
    ad_id: str
    ad_label: str
    scope_id: str
    region: str
    amount_cents: int = Field(ge=0)
    reason: str = ""
    sources: tuple[str, ...] = ()


class Plan(Model):
    budget_cents: int = Field(ge=0)
    held_cents: int = Field(ge=0)
    currency: str = "USD"
    allocations: tuple[Allocation, ...] = ()
    drafted_by: Literal["code", "model", "fixture"] = "code"


class Check(Model):
    name: str
    status: Literal["pass", "fail", "warn", "not_run"]
    detail: str = ""


class Stage(Model):
    name: str
    status: Literal["ran", "skipped", "cached", "failed"]
    detail: str = ""


class ModelUse(Model):
    """What one model read, wrote and cost in one turn."""
    model: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None  # None: a call of this model has no known price


class Usage(Model):
    mode: Mode
    calls: int = 0
    cost_usd: float | None = 0.0  # None: unknown, never assumed zero
    models: tuple[ModelUse, ...] = ()


class ContextLine(Model):
    client: str
    scope: str
    as_of: str | None = None
    deadline: str | None = None
    objective: str = ""
    limit_label: str = ""
    limit_pct: float | None = None
    budget_cents: int | None = None
    origins: dict[str, Origin] = {}


class Delta(Model):
    label: str
    before: str
    after: str


class Suggestion(Model):
    label: str
    message: str
    patch: Patch = Patch()


class Bar(Model):
    label: str
    value: float  # in the unit of the visual: cents, percent, count or per 100
    display: str
    note: str = ""  # "$72 / 12"
    fact_id: str = ""
    status: FactStatus = "confirmed"


class Visual(Model):
    """One picture of the facts. Code builds it from fact IDs; the model only names the kind and the facts."""
    type: Literal["bar", "bar_with_limit", "timeline", "allocation", "segments", "table"]
    title: str = ""
    unit: Unit = "count"
    bars: tuple[Bar, ...] = ()
    limit: float | None = None
    limit_display: str = ""


class ToolStep(Model):
    """One tool the agent called, as "How I got this" shows it."""
    name: str
    purpose: str
    args: str = ""
    rows_read: dict[str, int] = {}  # table -> records read
    duration_ms: int = 0
    status: Literal["ran", "asked", "failed"] = "ran"
    detail: str = ""


class AskOption(Model):
    """One answer to the agent's clarifying question. A click sends its ID as choice_id."""
    id: str
    label: str


class Alternative(Model):
    """One of several decisions the user's words fit, planned so that they can be set side by side."""
    case_id: str
    label: str
    plan: Plan
    rows: tuple[ComparisonRow, ...] = ()
    notes: tuple[str, ...] = ()  # pending reports, booking notes and rules, in plain words


class AgentReport(Model):
    """What only a turn answered by the model agent has."""
    points: tuple[str, ...] = ()
    visual: Visual | None = None
    options: tuple[AskOption, ...] = ()
    alternatives: tuple[Alternative, ...] = ()
    understood: tuple[str, ...] = ()
    steps: tuple[ToolStep, ...] = ()
    rules: tuple[str, ...] = ()
    prompt_versions: tuple[str, ...] = ()
    checked: Literal["passed", "rewritten", "facts_only", "not_needed", "no_figures"] = "not_needed"


class TurnResult(Model):
    version: int = CONTRACT_VERSION
    turn_id: str
    thread_id: str
    parent_turn_id: str | None = None
    status: Status
    intent: IntentKind
    question: str  # what the user wrote, or the label they clicked
    message: str  # the answer in a sentence or two
    title: str = ""  # a short heading for the answer
    context: ContextLine | None = None
    choices: tuple[ScenarioChoice, ...] = ()
    more_choices: int = 0
    rows: tuple[ComparisonRow, ...] = ()
    ads: tuple[AdItem, ...] = ()
    facts: tuple[Fact, ...] = ()
    plan: Plan | None = None  # None: not a booking answer. An empty plan is a zero-spend decision.
    citations: tuple[Citation, ...] = ()
    checks: tuple[Check, ...] = ()
    stages: tuple[Stage, ...] = ()
    delta: tuple[Delta, ...] = ()
    warnings: tuple[str, ...] = ()
    suggestions: tuple[Suggestion, ...] = ()
    errors: dict[str, str] = {}  # field name -> what is wrong
    data_version: str = ""
    usage: Usage
    agent: AgentReport | None = None
