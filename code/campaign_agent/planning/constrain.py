"""Code's view of what a plan may do, built from the engine's numbers and verified terms. No model is involved."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from ..data.store import id_number
from ..metrics import projection
from ..metrics.types import Candidate, MetricBundle
from .spec import Spec

CENT = 0.005


@dataclass(frozen=True)
class Option:
    """One ad in one scope: how much it may take and why it may take nothing."""
    ad_id: str
    scope_id: str
    cap_usd: float
    booking_price: float | None
    blocked: tuple
    projected_outcomes: int | None
    projected_net_usd: float | None
    score: float | None  # higher is better; None when the objective cannot be judged


@dataclass(frozen=True)
class Constraints:
    budget: float
    rollout_allowed: bool
    max_bookings: int | None
    scope_caps: Mapping[str, float | None]
    group_caps: tuple  # (frozenset of ad_ids, cap in USD)
    options: tuple

    def option(self, ad_id: str, scope_id: str) -> Option | None:
        return next((o for o in self.options if (o.ad_id, o.scope_id) == (ad_id, scope_id)), None)

    def ranked(self) -> tuple:
        """Fundable options, best for the objective first."""
        def order(o: Option):
            rank = (1, 0) if o.score is None else (0, -o.score)
            return (rank, id_number(o.scope_id), id_number(o.ad_id))

        return tuple(sorted((o for o in self.options if not o.blocked), key=order))


def constrain(bundle: MetricBundle, request: dict, spec: Spec, terms, conditions: Mapping | None = None,
              unread=()) -> Constraints:
    """`conditions` is {(ad_id, scope_id): True | False | None} from the media check. `unread` names the bookings
    whose note has a rule that could not be read."""
    terms = tuple(terms)
    # A rule with no ad and no scope is about the whole plan; a booking note's rule is about its own booking.
    plan_wide = [t for t in terms if t.ad_id is None and t.scope_id is None]
    rollout_allowed = spec.rollout_allowed and not any(t.kind == "no_rollout" for t in plan_wide)
    bookings = [spec.max_bookings, *(t.count for t in plan_wide if t.kind == "max_bookings")]
    held = {(u["ad_id"], u["scope_id"]) for u in unread if u["ad_id"] and u["kind"] != "conditional_test"}
    options = tuple(_option(c, request, spec, terms, rollout_allowed, conditions or {}, held)
                    for c in bundle.candidates)
    return Constraints(
        budget=request["budget_usd"],
        rollout_allowed=rollout_allowed,
        max_bookings=min((b for b in bookings if b is not None), default=None),
        scope_caps={c.scope_id: c.scope_cap_usd for c in bundle.candidates},
        group_caps=tuple((frozenset(t.ad_ids), t.value) for t in terms if t.kind == "shared_cap"),
        options=options,
    )


def conditions_for(terms, ad_id: str, scope_id: str) -> tuple:
    """The creative conditions a pair must meet: its own, or else those stated for other ads of its scope."""
    rules = [t for t in terms if t.kind == "creative_condition"]
    own = tuple(t for t in rules if t.ad_id in (ad_id, None) and t.scope_id in (scope_id, None))
    return own or tuple(t for t in rules if t.scope_id == scope_id)


def booking_price_for(terms, ad_id: str, scope_id: str) -> float | None:
    """The most specific stated price for this pair."""
    matches = [t for t in terms
               if t.kind == "booking_price" and t.ad_id in (ad_id, None) and t.scope_id in (scope_id, None)]
    if not matches:
        return None
    return max(matches, key=lambda t: (t.ad_id is not None, t.scope_id is not None)).value


def _closed(terms, ad_id: str, scope_id: str) -> bool:
    """A note that says this booking cannot be made."""
    return any((t.kind == "no_rollout" or (t.kind == "max_bookings" and t.count == 0))
               and t.ad_id in (ad_id, None) and t.scope_id in (scope_id, None) for t in terms)


def _minimum(spec: Spec, terms, ad_id: str, scope_id: str) -> int | None:
    stated = [spec.min_confirmed_outcomes, *(t.count for t in terms if t.kind == "min_confirmed_outcomes"
                                             and t.ad_id in (ad_id, None) and t.scope_id in (scope_id, None))]
    return max((m for m in stated if m is not None), default=None)


def _option(candidate: Candidate, request, spec: Spec, terms, rollout_allowed, conditions, held) -> Option:
    ad_id, scope_id, result = candidate.ad_id, candidate.scope_id, candidate.result
    objective = request["objective"]
    limits = (candidate.max_fundable_usd, candidate.capacity_spend_cap_usd, request["budget_usd"])
    cap = min(value for value in limits if value is not None)

    price = booking_price_for(terms, ad_id, scope_id)
    project = price is not None and any(t.kind == "project_from_price" for t in terms)
    projected = projection.projected_outcomes(price, result.outcomes, result.spend_usd) if project else None
    projected_net = None
    if projected is not None and objective == "net_value" and result.value_usd is not None:
        projected_net = projection.projected_net_usd(
            projected, result.value_usd, request["incentive_cost_usd"] or 0.0, price)

    reasons = list(candidate.blocked_reasons)
    if not rollout_allowed or _closed(terms, ad_id, scope_id):
        reasons.append("rollout_not_allowed")
    if _filtered_out(ad_id, scope_id, spec):
        reasons.append("filtered_out")
    minimum = _minimum(spec, terms, ad_id, scope_id)
    if minimum is not None and (result.outcomes is None or result.outcomes < minimum):
        reasons.append("below_min_outcomes")
    if objective == "net_value":
        net = projected_net if projected_net is not None else result.primary.value
        if net is not None and net <= 0:
            reasons.append("non_positive_net_value")
    if price is not None:
        if price > cap + CENT:
            reasons.append("booking_does_not_fit")
        capacity = candidate.ad_limit["remaining_capacity"] if candidate.ad_limit else None
        if projected is not None and capacity is not None and projected > capacity:
            reasons.append("over_capacity")
    if conditions_for(terms, ad_id, scope_id):
        met = conditions.get((ad_id, scope_id))
        if met is not True:
            reasons.append("creative_failed" if met is False else "creative_unverified")
    if (ad_id, scope_id) in held:
        reasons.append("rule_unread")

    return Option(
        ad_id=ad_id, scope_id=scope_id, cap_usd=cap, booking_price=price, blocked=tuple(reasons),
        projected_outcomes=projected, projected_net_usd=projected_net,
        score=_score(candidate, objective, spec.per_dollar_ranking, price, projected, projected_net),
    )


def _filtered_out(ad_id: str, scope_id: str, spec: Spec) -> bool:
    return bool((spec.scope_include and scope_id not in spec.scope_include) or scope_id in spec.scope_exclude
                or (spec.ad_include and ad_id not in spec.ad_include) or ad_id in spec.ad_exclude)


def _score(candidate: Candidate, objective: str, per_dollar: bool, price, projected, projected_net) -> float | None:
    """Ranks on the booking forecast when there is one, else on the history."""
    result = candidate.result
    if projected is not None:
        spend, outcomes, net = price, projected, projected_net
    else:
        spend, outcomes = result.spend_usd, result.outcomes
        net = result.primary.value if objective == "net_value" else None
    value = net if objective == "net_value" else outcomes
    if per_dollar:
        return None if value is None or not spend else value / spend
    if objective == "cost_per_outcome":
        return None if not outcomes or spend is None else -spend / outcomes
    return value
