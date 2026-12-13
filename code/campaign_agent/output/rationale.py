"""The decision, stated by code from the allocations themselves, ahead of whatever the model adds."""
from __future__ import annotations

from ..metrics.types import MetricBundle
from ..planning.constrain import Constraints

PHRASES = {
    "ineligible_scope": "the scope is not eligible", "zero_scope_cap": "the scope spend cap is $0",
    "zero_ad_limit": "its booking limit is $0", "zero_capacity": "no fulfillment capacity remains",
    "primary_pending": "the main result is still pending", "primary_unavailable": "there is no usable main result",
    "secondary_pending": "{metric} is still pending", "secondary_unavailable": "{metric} is unavailable",
    "secondary_fails": "{metric} misses the limit", "rollout_not_allowed": "no rollout is allowed",
    "filtered_out": "the request leaves it out", "below_min_outcomes": "it has too few confirmed outcomes",
    "non_positive_net_value": "it adds no net value", "booking_does_not_fit": "the fixed booking price does not fit",
    "over_capacity": "the booking would exceed the remaining capacity",
    "creative_failed": "the creative does not meet the booking note",
    "creative_unverified": "the booking note's creative condition could not be verified",
    "rule_unread": "a rule in its booking note could not be verified",
}
UNVERIFIED = {"creative_unverified", "rule_unread"}
SHOWN = 4


def dollars(value: float) -> str:
    return f"${int(value):,}" if value == int(value) else f"${value:,.2f}"


def decision_sentence(allocations: list, constraints: Constraints) -> str:
    budget = constraints.budget
    if allocations:
        parts = [f"{dollars(a['allocation_usd'])} for {a['ad_variant_id']} in {a['scope']['scope_id']}"
                 for a in allocations]
        listed = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + f" and {parts[-1]}"
        left = round(budget - sum(a["allocation_usd"] for a in allocations), 2)
        rest = f"{dollars(left)} of the {dollars(budget)} stays unallocated" if left > 0 else "the budget is fully used"
        return f"Fund {listed}; {rest}."
    if budget == 0:
        return "Allocate nothing: the budget is $0."
    if not constraints.rollout_allowed:
        return f"Allocate nothing: no rollout is allowed now, so the {dollars(budget)} stays unallocated."
    return f"Allocate nothing: the {dollars(budget)} stays unallocated."


def withheld_sentence(bundle: MetricBundle, constraints: Constraints) -> str:
    """Why the eligible placements that got nothing could not be funded."""
    metric = next((c.result.secondary.name for c in bundle.candidates), "the limit metric")
    eligible = {(c.ad_id, c.scope_id) for c in bundle.candidates if c.eligible}
    blocked = [o for o in constraints.options if o.blocked and (o.ad_id, o.scope_id) in eligible]
    if not eligible:
        return "No eligible placement has delivery history at the cutoff."
    parts = [f"{o.ad_id} in {o.scope_id} ({PHRASES[o.blocked[0]].format(metric=metric)})" for o in blocked[:SHOWN]]
    if not parts:
        return ""
    extra = f" and {len(blocked) - SHOWN} more" if len(blocked) > SHOWN else ""
    return f"Withheld: {'; '.join(parts)}{extra}."


def unverified_sentence(constraints: Constraints) -> str:
    """Placements held back only because something could not be checked. Code says so whatever the model wrote."""
    held = [o for o in constraints.options if o.blocked and set(o.blocked) <= UNVERIFIED]
    parts = [f"{o.ad_id} in {o.scope_id} ({PHRASES[o.blocked[0]]})" for o in held[:SHOWN]]
    if not parts:
        return ""
    extra = f" and {len(held) - SHOWN} more" if len(held) > SHOWN else ""
    return f"Not funded pending verification: {'; '.join(parts)}{extra}."


def compose(allocations: list, constraints: Constraints, bundle: MetricBundle, model_text: str) -> str:
    said = (model_text, unverified_sentence(constraints)) if model_text else (withheld_sentence(bundle, constraints),)
    return " ".join(part for part in (decision_sentence(allocations, constraints), *said) if part)
