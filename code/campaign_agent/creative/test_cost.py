"""What a proposed test would cost and whether it fits the money, the people and the date. Code only."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from ..planning.draft import money
from ..output.rationale import dollars

CENT = 0.005


@dataclass(frozen=True)
class Feasibility:
    label: str | None
    fields: dict
    sentence: str


@dataclass(frozen=True)
class _Slot:
    label: str | None
    arms: int
    cost: float
    size: float  # people per arm the slot is built for
    enough_people: bool
    result_date: str | None


def _slot(fields: dict, arms: int) -> _Slot | None:
    arms = int(fields.get("arms") or arms)
    total, per_arm = fields.get("total_usd"), fields.get("arm_price_usd")
    if total is None and per_arm is None:
        return None
    cost = total if total is not None else per_arm * arms + (fields.get("fee_usd") or 0)
    needed, available = fields.get("min_per_arm"), fields.get("available_per_arm")
    due = None
    start, daily = fields.get("start_date"), fields.get("per_day_per_arm")
    if start and needed and daily:
        days = math.ceil(needed / daily) + int(fields.get("review_days") or 0)
        due = (date.fromisoformat(start) + timedelta(days=days)).isoformat()
    return _Slot(fields.get("label"), arms, round(cost, 2), needed or 0,
                 not (needed and available is not None and available < needed), due)


def feasibility(terms, available: float, arms: int, deadline: str | None, preferred: str | None) -> Feasibility | None:
    """None when no price was stated. Picks the largest slot that fits everything, else the cheapest."""
    arms = max(arms, 2)
    options = [t.fields for t in terms if t.kind == "test_option"]
    shared = {key: fields[key] for fields in options if _slot(fields, arms) is None
              for key in ("start_date", "review_days") if fields.get(key) is not None}
    slots = [s for fields in options for s in [_slot({**shared, **fields}, arms)] if s]
    if not slots:
        slots = [_Slot(None, arms, round(t.value * arms, 2), 0, True, None)
                 for t in terms if t.kind == "min_media_per_arm"]
    if not slots:
        return None
    available = max(round(available, 2), 0)

    def on_time(s):
        return None if not (deadline and s.result_date) else s.result_date <= deadline

    def named(group):
        return next((s for s in group if preferred and s.label and s.label.lower() == preferred.lower()), None)

    fitting = [s for s in slots if s.cost <= available + CENT and s.enough_people and on_time(s) is not False]
    if fitting:
        best = max(s.size for s in fitting)
        largest = [s for s in fitting if s.size == best]
        chosen = named(largest) or min(largest, key=lambda s: s.cost)
    else:
        chosen = named(slots) or min(slots, key=lambda s: s.cost)

    fields = {"estimated_cost_usd": money(chosen.cost), "available_for_test_usd": money(available),
              "fits_budget": chosen.cost <= available + CENT}
    if on_time(chosen) is not None:
        fields["fits_deadline"] = on_time(chosen)
    return Feasibility(chosen.label, fields, _sentence(chosen, available, deadline, fields))


def _sentence(slot: _Slot, available: float, deadline, fields: dict) -> str:
    name = f"The {slot.label} test" if slot.label else f"A {slot.arms}-arm test"
    per_arm = dollars(round(slot.cost / slot.arms, 2))
    text = f"{name} needs {dollars(slot.cost)} ({per_arm} per arm)"
    if fields["fits_budget"]:
        text += f" and fits the {dollars(available)} left after the rollout"
    else:
        text += (f"; {dollars(available)} remains after the rollout, {dollars(round(available / slot.arms, 2))} "
                 f"per arm, {dollars(round(slot.cost - available, 2))} short")
    if not slot.enough_people:
        text += ", but there are not enough eligible people for its minimum sample"
    if slot.result_date:
        text += f"; results are due {slot.result_date}"
        if deadline:
            text += (f", within the {deadline} deadline" if fields.get("fits_deadline")
                     else f", after the {deadline} deadline")
    elif deadline:
        text += f"; whether results would arrive by the {deadline} deadline could not be checked"
    return text + "."
