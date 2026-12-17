"""The bounded, typed face of an answer: the facts, sentences and suggestions the user sees, written by code from
rows and allocations. No prompt, model text, internal case ID or local path goes through here."""
from __future__ import annotations

import json
import re
from decimal import Decimal

from ..format import day, join, metric_words, money
from ..output.rationale import PHRASES
from ..runner import ABSOLUTE
from .contracts import (Allocation, ComparisonRow, ContextLine, Delta, Fact, Patch, Plan, Suggestion, TurnResult)

OBJECTIVES = {"cost_per_outcome": "lower cost per outcome", "net_value": "most net value",
              "max_confirmed_outcomes": "most confirmed outcomes"}
CASE_ID = re.compile(r"\bcase_\d+\b")
ROWS_SPOKEN = 6
# The engine's blocks, which a row already explains in its own words; the rest are the planner's alone.
ENGINE_BLOCKS = {"ineligible_scope", "zero_scope_cap", "zero_ad_limit", "zero_capacity", "primary_pending",
                 "primary_unavailable", "secondary_pending", "secondary_unavailable", "secondary_fails"}
SAID_BY_THE_ROW = {"ineligible_scope", "secondary_pending", "secondary_unavailable", "secondary_fails"}
FACT_STATUS = {"confirmed": "confirmed", "pending": "pending", "unavailable": "unavailable",
               "partial": "partial", "partial_window": "partial"}


def clean(text: str) -> str:
    return ABSOLUTE.sub("<path>", CASE_ID.sub("this request", text))


def usd_cents(amount) -> int:
    return int((Decimal(str(amount)) * 100).quantize(Decimal(1)))


def name(row: ComparisonRow) -> str:
    return f"{row.ad_label} in {row.region}"


def placement(row: ComparisonRow) -> str:
    """The key under which the planner's blocks of a placement are saved."""
    return f"{row.ad_id}|{row.scope_id}"


# ---- context ------------------------------------------------------------------

def context_line(scenario, patch: Patch, shown: tuple, answer: str) -> ContextLine:
    """What the answer is about, and which of its values the user set."""
    places = sorted({scope.region for scope in scenario.scopes})
    if patch.regions is not None:
        scope = f"{join(patch.regions) or 'Nowhere'} only"
    elif shown and answer != "book":
        scope = join(shown)
    else:
        scope = f"All places ({join(places)})"
    if patch.ad_ids is not None:
        scope += f", {join(patch.ad_ids) or 'no ad'} only"
    origins = {key: "scenario" if getattr(patch, field) is None else "user"
               for key, field in (("budget_cents", "budget_cents"), ("limit_pct", "secondary_limit_pct"),
                                  ("as_of", "as_of"), ("deadline", "deadline"), ("scope", "regions"))}
    if patch.ad_ids is not None:
        origins["scope"] = "user"
    return ContextLine(
        client=scenario.brand, scope=scope, as_of=patch.as_of or scenario.as_of,
        deadline=patch.deadline or scenario.deadline or None,
        objective=OBJECTIVES.get(scenario.objective, metric_words(scenario.objective)),
        limit_label=f"{metric_words(scenario.secondary_metric)} {scenario.secondary_operator}",
        limit_pct=scenario.limit_pct if patch.secondary_limit_pct is None else patch.secondary_limit_pct,
        budget_cents=scenario.budget_cents if patch.budget_cents is None else patch.budget_cents, origins=origins)


def assumptions(scenario, patch: Patch) -> tuple[str, ...]:
    """Said aloud whenever the answer rests on a value the records do not hold."""
    said = []
    if patch.secondary_limit_pct is not None and patch.secondary_limit_pct != scenario.limit_pct:
        said.append(f"Hypothetical: the recorded {metric_words(scenario.secondary_metric)} limit is "
                    f"{scenario.limit_pct:g}%; {patch.secondary_limit_pct:g}% is your assumption.")
    if patch.budget_cents is not None and patch.budget_cents > scenario.budget_cents:
        said.append(f"Hypothetical: the recorded budget is {money(scenario.budget_cents)}; "
                    f"{money(patch.budget_cents)} is your figure.")
    if patch.as_of is not None and patch.as_of != scenario.as_of:
        said.append(f"Only records visible on {day(patch.as_of)} are used.")
    return tuple(said)


# ---- evidence -----------------------------------------------------------------

def facts(rows, metric: str) -> tuple[Fact, ...]:
    found = []
    for row in rows:
        cost = row.cost_per_outcome_cents
        found.append(Fact(
            id=f"{row.key}:cost", label=f"Cost per outcome, {name(row)}", value=cost, unit="usd_cents_per_outcome",
            status="confirmed" if cost is not None else FACT_STATUS.get(row.outcome_status, "unavailable"),
            sources=row.sources, group=row.key,
            operands=None if cost is None or row.spend_cents is None or row.outcomes is None
            else {"spend_cents": row.spend_cents, "outcomes": row.outcomes}))
        rate = row.rate_pct
        counted = row.rate_numerator is not None and row.rate_denominator is not None
        found.append(Fact(
            id=f"{row.key}:rate", label=f"{metric_words(metric).capitalize()}, {name(row)}", value=rate,
            unit="percent", status=FACT_STATUS.get(row.rate_status, "unavailable"), sources=row.sources,
            group=row.key,
            operands={"numerator": row.rate_numerator, "denominator": row.rate_denominator} if counted else None))
    return tuple(found)


def row_sentence(row: ComparisonRow, metric: str, subject: str = "") -> str:
    words = metric_words(metric)
    if row.cost_per_outcome_cents is not None:
        cost = f"costs {money(row.cost_per_outcome_cents)} per outcome"
    else:
        cost = f"has no cost per outcome yet (result {row.outcome_status})"
    if row.rate_pct is None:
        still = "still " if row.rate_status == "pending" else ""
        rate = f"its {words} is {still}{row.rate_status}, so it neither passes nor fails the limit"
    else:
        counts = ""
        if row.rate_numerator is not None and row.rate_denominator is not None:
            counts = f" ({row.rate_numerator} of {row.rate_denominator})"
        verdict = "passes" if row.meets_limit else "fails"
        limit = "" if row.limit_pct is None else f" the {row.limit_pct:g}% limit"
        rate = f"its {words} is {row.rate_pct:g}%{counts}, which {verdict}{limit}"
    never = "" if row.eligible else " It is not eligible for booking."
    return f"{subject or name(row)} {cost}; {rate}.{never}"


def comparison_message(rows, metric: str) -> str:
    if not rows:
        return "No delivery of these ads is visible at that date, so there is nothing to compare."
    said = [row_sentence(row, metric) for row in rows[:ROWS_SPOKEN]]
    if len(rows) > ROWS_SPOKEN:
        said.append(f"{len(rows) - ROWS_SPOKEN} more placements are in the table.")
    return " ".join(said)


def _phrases(codes, metric: str, but: set) -> list[str]:
    return [PHRASES[code].format(metric=metric_words(metric)) for code in codes or ()
            if code in PHRASES and code not in but]


def reasons(row: ComparisonRow, codes, metric: str) -> str:
    """Why a placement got nothing: what the evidence row says, then what only the planner knows."""
    said = [*(why.rstrip(".") for why in row.blocked), *_phrases(codes, metric, ENGINE_BLOCKS)]
    return "; ".join(dict.fromkeys(said))


# ---- plans --------------------------------------------------------------------

def plan_of(trace: dict, budget_cents: int, rows, labels: dict, regions: dict, metric: str,
            drafted_by: str) -> Plan:
    """The produced row's allocations, each with the reason and the records it stands on."""
    table = {(p["ad_id"], p["scope_id"]): p for p in trace["placements"]}
    by_key = {(r.ad_id, r.scope_id): r for r in rows}
    allocations = []
    for item in json.loads(trace["final_row"]["allocations_json"]):
        ad_id, scope_id = item["ad_variant_id"], item["scope"]["scope_id"]
        row, planned = by_key.get((ad_id, scope_id)), table.get((ad_id, scope_id), {})
        limit = (planned.get("booking_limit") or {}).get("limit_id")
        sources = [*(row.sources if row else ()), *([limit] if limit else [])]
        allocations.append(Allocation(
            ad_id=ad_id, ad_label=labels.get(ad_id, ad_id), scope_id=scope_id, region=regions.get(scope_id, scope_id),
            amount_cents=usd_cents(item["allocation_usd"]), reason=_booked_because(row, limit, metric),
            sources=tuple(dict.fromkeys(sources))))
    held = budget_cents - sum(a.amount_cents for a in allocations)
    return Plan(budget_cents=budget_cents, held_cents=max(held, 0), allocations=tuple(allocations),
                drafted_by=drafted_by)


def _booked_because(row: ComparisonRow | None, limit: str | None, metric: str) -> str:
    said = []
    if row is not None and row.rate_pct is not None and row.limit_pct is not None:
        said.append(f"{metric_words(metric).capitalize()} {row.rate_pct:g}% meets the {row.limit_pct:g}% limit.")
    if row is not None and row.cost_per_outcome_cents is not None:
        said.append(f"{money(row.cost_per_outcome_cents)} per outcome.")
    if limit:
        said.append(f"A booking note ({limit}) applies.")
    return " ".join(said)


def booking_message(plan: Plan, rows, blocked: dict, metric: str) -> str:
    if plan.allocations:
        parts = join(f"{money(a.amount_cents)} for {a.ad_label} in {a.region}" for a in plan.allocations)
        held = f"{money(plan.held_cents)} stays held." if plan.held_cents else "Nothing is left unallocated."
        return f"Book {parts}. {held}"
    if plan.budget_cents == 0:
        return "No rollout: the budget is $0, so nothing is booked."
    said = f"No rollout: nothing is booked and {money(plan.held_cents)} stays held."
    found = ((name(r), reasons(r, blocked.get(placement(r)), metric)) for r in rows)
    why = [f"{who}: {what}" for who, what in found if what]
    return " ".join([said, *(f"{line}." for line in why[:ROWS_SPOKEN])])


def plan_facts(plan: Plan, patch: Patch) -> tuple[Fact, ...]:
    booked = plan.budget_cents - plan.held_cents
    return (Fact(id="plan:budget", label="Budget", value=plan.budget_cents, unit="usd_cents",
                 status="confirmed" if patch.budget_cents is None else "user_set"),
            Fact(id="plan:held", label="Held, not booked", value=plan.held_cents, unit="usd_cents", status="derived",
                 operands={"budget_cents": plan.budget_cents, "booked_cents": booked}))


def proposed_test(rows) -> Fact:
    """A test worth running later, from two of the decision's own eligible ads. It is named, never run or paid."""
    value = "No two eligible ads share a place here, so no test is named. Nothing is run or paid for."
    for region in dict.fromkeys(r.region for r in rows):
        arms = list(dict.fromkeys(r.ad_label for r in rows if r.region == region and r.eligible))[:2]
        if len(arms) == 2:
            value = (f"Proposed, not run: compare {arms[0]} with {arms[1]} in {region} in a later decision. "
                     "No money is set aside for it here.")
            break
    return Fact(id="proposed-test", label="Proposed test (not run)", value=value, unit="text", status="hypothetical")


def delta(before: TurnResult, context: ContextLine, plan: Plan | None) -> tuple[Delta, ...]:
    """Old and new, for the values that moved and each placement whose money moved."""
    found = []

    def moved(label: str, old, new, say) -> None:
        if old != new:
            found.append(Delta(label=label, before=say(old), after=say(new)))

    was = before.context
    if was:
        moved("Budget", was.budget_cents, context.budget_cents, money)
        moved("Limit", was.limit_pct, context.limit_pct, lambda v: f"{v:g}%")
        moved("Evidence cutoff", was.as_of, context.as_of, day)
        moved("Deadline", was.deadline, context.deadline, lambda v: day(v) if v else "none")
    if before.plan and plan:
        old = {(a.ad_id, a.scope_id): a for a in before.plan.allocations}
        new = {(a.ad_id, a.scope_id): a for a in plan.allocations}
        for key in dict.fromkeys((*old, *new)):
            item = new.get(key) or old[key]
            moved(f"{item.ad_label} in {item.region}", old[key].amount_cents if key in old else 0,
                  new[key].amount_cents if key in new else 0, money)
        moved("Held", before.plan.held_cents, plan.held_cents, money)
    return tuple(found)


# ---- what to ask next -----------------------------------------------------------

def suggestions(answer: str, rows, plan: Plan | None, regions: tuple) -> tuple[Suggestion, ...]:
    found = []
    if answer == "book" and plan is not None and plan.budget_cents:
        booked = {a.ad_id for a in plan.allocations}
        passed_over = next((r for r in rows if r.ad_id not in booked and r.format == "video"), None) \
            or next((r for r in rows if r.ad_id not in booked), None)
        if passed_over:
            found.append(Suggestion(label=f"Why not {passed_over.format}?",
                                    message=f"Why not the {passed_over.format}?"))
        smaller = (plan.budget_cents - plan.held_cents) * 3 // 400 * 100  # three quarters, in whole dollars
        if smaller > 0:
            found.append(Suggestion(label="Try a smaller budget", message=f"Try {money(smaller)} instead.",
                                    patch=Patch(budget_cents=smaller)))
    elif answer == "compare" and rows:
        only = f" only in {regions[0]}" if len(regions) == 1 else ""
        found.append(Suggestion(label="Plan a booking", message=f"What should I book{only}?"))
    return tuple(found)
