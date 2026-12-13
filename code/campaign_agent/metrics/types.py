"""What the metric engine produces. Every number the agent later writes comes from one of these."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping


@dataclass(frozen=True)
class Overrides:
    """Values the request states only in text, verified elsewhere."""
    outcome_value_usd: Mapping[str, float] = field(default_factory=dict)  # ad_id -> USD per outcome


@dataclass(frozen=True)
class Primary:
    name: str
    value: float | int | None
    unit: str
    status: str


@dataclass(frozen=True)
class Secondary:
    name: str
    value: float | None
    status: str
    operator: str
    limit: float
    meets_limit: bool | None
    numerator: float | None = None
    denominator: float | None = None
    settles_on: str | None = None
    unit: str = "percent"


@dataclass(frozen=True)
class Result:
    """The history of one or more deliveries taken together."""
    delivery_ids: tuple
    spend_usd: float | None
    outcomes: int | None
    primary: Primary
    secondary: Secondary
    outcome_report_ids: tuple
    secondary_report_ids: tuple
    snapshot_conflict: bool
    provisional: bool
    value_usd: float | None


@dataclass(frozen=True)
class Candidate:
    ad_id: str
    scope_id: str
    scope_label: str
    eligible: bool
    result: Result
    scope_cap_usd: float | None
    ad_limit: dict | None
    max_fundable_usd: float
    capacity_spend_cap_usd: float | None
    blocked_reasons: tuple
    per_dollar: dict


@dataclass(frozen=True)
class Arm:
    comparison_id: str
    arm_id: str
    arm_ref: str
    delivery_ids: tuple
    pooled: bool
    pooling_blocked_reason: str | None
    result: Result | None
    parts: tuple
    changed_element: str | None
    held_fixed: str | None
    assignment_method: str | None


@dataclass(frozen=True)
class Segment:
    segment_report_id: str
    delivery_id: str
    ad_id: str
    scope_id: str
    start_ms: int
    end_ms: int
    starts: int
    ends: int
    cta_clicks: int
    cta_per_100_starts: float | None
    retention: float | None
    timestamp: str


@dataclass(frozen=True)
class MetricBundle:
    case_id: str
    as_of: str
    candidates: tuple
    arms: tuple
    segments: tuple
    peers: tuple
    limit_rows: dict
    objective: str

    def candidate(self, ad_id: str, scope_id: str) -> Candidate | None:
        return next((c for c in self.candidates if (c.ad_id, c.scope_id) == (ad_id, scope_id)), None)

    def reportable(self) -> tuple:
        """Eligible pairs by scope number, best result first, unknown last."""
        higher_is_better = self.objective != "cost_per_outcome"

        def order(c: Candidate):
            value = c.result.primary.value
            rank = (1, 0) if value is None else (0, -value if higher_is_better else value)
            return (_number(c.scope_id), rank, _number(c.ad_id))

        return tuple(sorted((c for c in self.candidates if c.eligible), key=order))


def _number(source_id: str) -> int:
    return int(source_id.rsplit("_", 1)[1])
