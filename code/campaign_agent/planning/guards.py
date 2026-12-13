"""The last check before a plan is written. It reads only the constraints, never the planner's reasoning."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .constrain import CENT, Constraints

# Why an option is blocked -> the guard that reports it. A cap that is merely too small is reported by amount.
BLOCK_CODES = {
    "ineligible_scope": "G2",
    "secondary_fails": "G6", "secondary_pending": "G6", "secondary_unavailable": "G6",
    "primary_pending": "G7", "primary_unavailable": "G7",
    "rollout_not_allowed": "G8", "filtered_out": "G8", "below_min_outcomes": "G8",
    "zero_scope_cap": "G3", "zero_ad_limit": "G4", "zero_capacity": "G4", "over_capacity": "G4",
    "booking_does_not_fit": "G4",
    "creative_failed": "G16", "creative_unverified": "G16", "rule_unread": "G16", "non_positive_net_value": "G16",
}


@dataclass(frozen=True)
class Violation:
    code: str
    message: str
    ad_id: str | None = None
    scope_id: str | None = None


def blocked_violations(constraints: Constraints, pairs) -> list[Violation]:
    """For pairs someone asked to fund: unknown ones and blocked ones."""
    found = []
    for ad_id, scope_id in pairs:
        option = constraints.option(ad_id, scope_id)
        if option is None:
            found.append(Violation("G5", f"{ad_id} in {scope_id} is not a placement of this campaign", ad_id, scope_id))
            continue
        for reason in option.blocked:
            message = f"{ad_id} in {scope_id} cannot be funded: {reason}"
            found.append(Violation(BLOCK_CODES[reason], message, ad_id, scope_id))
    return found


def check(allocations: list[dict], constraints: Constraints) -> list[Violation]:
    found: list[Violation] = []
    valid: dict[tuple, float] = {}

    for item in allocations:
        ad_id, scope_id = item["ad_variant_id"], item["scope"]["scope_id"]
        amount = item["allocation_usd"]

        def add(code, message):
            found.append(Violation(code, message, ad_id, scope_id))

        if not _is_amount(amount):
            add("G1", f"allocation must be a number above 0, got {amount!r}")
            continue
        if (ad_id, scope_id) in valid:
            add("G1", f"{ad_id} in {scope_id} is allocated twice")
            continue
        valid[(ad_id, scope_id)] = amount

        found += blocked_violations(constraints, [(ad_id, scope_id)])
        option = constraints.option(ad_id, scope_id)
        if option is None:
            continue
        # A blocked option already says why; an amount check on top would only repeat it.
        if not option.blocked and amount > option.cap_usd + CENT:
            add("G4", f"{amount} is above the {option.cap_usd} cap of {ad_id} in {scope_id}")
        if option.booking_price is not None and abs(amount - option.booking_price) > CENT:
            add("G12", f"{ad_id} in {scope_id} is booked at exactly {option.booking_price}, not {amount}")

    total = sum(valid.values())
    if total > constraints.budget + CENT:
        found.append(Violation("G1", f"total {total:g} is above the budget {constraints.budget:g}"))
    for scope_id, cap in constraints.scope_caps.items():
        spent = sum(a for (_, s), a in valid.items() if s == scope_id)
        if cap is not None and spent > cap + CENT:
            found.append(Violation("G3", f"{spent:g} in {scope_id} is above its cap {cap:g}", scope_id=scope_id))
    for ads, cap in constraints.group_caps:
        spent = sum(a for (ad, _), a in valid.items() if ad in ads)
        if spent > cap + CENT:
            found.append(Violation("G11", f"{spent:g} across {', '.join(sorted(ads))} is above the shared {cap:g}"))
    if constraints.max_bookings is not None and len(valid) > constraints.max_bookings:
        found.append(Violation("G8", f"{len(valid)} bookings, at most {constraints.max_bookings} allowed"))
    return found


def _is_amount(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0
