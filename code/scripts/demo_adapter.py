"""Guided playback for the public demo: answers computed in advance from the invented fixture.

This is not the planner and never a live answer. The policy is the fixture's own: one placement, one ad, the cheapest
confirmed cost per first order among the eligible ads that pass the ceiling, subject to the caps. Money is integer
cents, rates are percentage points, and only evidence dated on or before the cutoff is read.
"""
from __future__ import annotations

import re
from fractions import Fraction

from campaign_agent.application.contracts import (
    Allocation, Check, Citation, ComparisonRow, ContextLine, Delta, Fact, Plan, Stage, TurnResult, Usage,
)

THREAD = "demo"
TERMS = "sample-terms"  # the citation for the fixture's own goal, budget and caps
RATE = "7-day uninstall rate"
DISCLAIMER = ("Every brand, ad and figure here is invented for this demonstration. The answers were computed in "
              "advance by one small rule: one placement, one ad, the cheapest confirmed cost per first order among "
              "eligible ads that pass the ceiling, within the caps. Nothing here is a live answer or a customer result.")
INTENTS = {"compare": "compare", "book": "book", "why": "explain"}


def money(cents: int) -> str:
    return f"${cents // 100:,}" if cents % 100 == 0 else f"${cents / 100:,.2f}"


def percent(value: float) -> str:
    return f"{value:g}%"


def _name(ad: dict) -> str:
    return f"{ad['format']} ad"


def _passes(uninstalls: int, installs: int, operator: str, limit: float) -> bool:
    """At full precision, and a value equal to the limit passes."""
    rate, bound = Fraction(uninstalls * 100, installs), Fraction(str(limit))
    return rate >= bound if operator == ">=" else rate <= bound


class Answer:
    """What the policy says for one budget and ceiling, from the evidence visible at the cutoff."""

    def __init__(self, fixture: dict, budget_cents: int, limit_pct: float):
        self.fixture, self.budget, self.limit = fixture, budget_cents, float(limit_pct)
        self.operator = fixture["secondary"]["operator"]
        self.region = fixture["placement"]
        self.scope = re.sub(r"[^a-z0-9]+", "-", self.region.lower()).strip("-")
        cutoff = fixture["as_of"]
        self.ads = [e for e in fixture["evidence"] if e["delivery_date"] <= cutoff and e["reported_on"] <= cutoff]
        self.rows = [self._row(ad) for ad in self.ads]
        passing = [ad for ad, row in zip(self.ads, self.rows) if row.eligible and row.meets_limit and ad["orders"] > 0
                   and ad["status"] == "confirmed"]
        self.best = min(passing, key=lambda a: (Fraction(a["spend_cents"], a["orders"]), a["id"]), default=None)
        self.amount = min(self.budget, self._cap(self.best)) if self.best else 0

    def _cap(self, ad: dict) -> int:
        own = ad["ad_cap_cents"]
        return self.fixture["scope_cap_cents"] if own is None else min(own, self.fixture["scope_cap_cents"])

    def _row(self, ad: dict) -> ComparisonRow:
        confirmed, orders, installs = ad["status"] == "confirmed", ad["orders"], ad["installs"]
        blocked = []
        if not ad["eligible"]:
            blocked.append("Not eligible for this placement")
        if not confirmed:
            blocked.append("Result not settled")
        if confirmed and orders <= 0:
            blocked.append("No first orders to price")
        rate = round(100 * ad["uninstalls"] / installs, 4) if confirmed and installs > 0 else None
        meets = None if rate is None else _passes(ad["uninstalls"], installs, self.operator, self.limit)
        if meets is False:
            blocked.append("Misses the uninstall ceiling")
        return ComparisonRow(
            key=f"{ad['id']}|{self.scope}", ad_id=ad["id"], ad_label=_name(ad), format=ad["format"].lower(),
            scope_id=self.scope, region=self.region, spend_cents=ad["spend_cents"], outcomes=orders,
            cost_per_outcome_cents=round(Fraction(ad["spend_cents"], orders)) if confirmed and orders > 0 else None,
            outcome_status=ad["status"], rate_pct=rate, rate_numerator=ad["uninstalls"], rate_denominator=installs,
            rate_status=ad["status"], rate_name=RATE, limit_pct=self.limit, operator=self.operator,
            meets_limit=meets, eligible=ad["eligible"], cap_cents=self._cap(ad), blocked=tuple(blocked),
            sources=(ad["id"],))

    def row(self, ad: dict) -> ComparisonRow:
        return next(r for r in self.rows if r.ad_id == ad["id"])

    def cheapest(self) -> ComparisonRow | None:
        priced = [r for r in self.rows if r.cost_per_outcome_cents is not None]
        return min(priced, key=lambda r: (r.cost_per_outcome_cents, r.ad_id), default=None)

    def reason(self) -> str:
        """Which of the three bounds set the amount."""
        own, scope = self.best["ad_cap_cents"], self.fixture["scope_cap_cents"]
        if own is not None and self.amount == own and own < scope:
            return f"the {money(own)} cap on this ad, lower than the {money(scope)} placement cap"
        if self.amount == scope:
            return f"the {money(scope)} placement cap"
        return f"the whole {money(self.budget)} budget"

    def plan(self) -> Plan:
        booked = ()
        if self.best and self.amount > 0:
            booked = (Allocation(
                ad_id=self.best["id"], ad_label=_name(self.best), scope_id=self.scope, region=self.region,
                amount_cents=self.amount, sources=(self.best["id"], TERMS),
                reason=f"Cheapest confirmed cost per first order among the ads that pass the ceiling. The amount is "
                       f"{self.reason()}."),)
        return Plan(budget_cents=self.budget, held_cents=self.budget - sum(a.amount_cents for a in booked),
                    allocations=booked, drafted_by="fixture")

    def citations(self) -> tuple:
        found = [Citation(
            id=ad["id"], kind="delivery report", visible_on=ad["reported_on"], scenario="Invented sample",
            excerpt=f"{_name(ad)}, {self.region}, delivered {ad['delivery_date']}: {money(ad['spend_cents'])} spent, "
                    f"{ad['orders']} first orders, {ad['uninstalls']} of {ad['installs']} installs uninstalled within "
                    f"seven days. Status {ad['status']}."
                    + (f" Booking cap for this ad: {money(ad['ad_cap_cents'])}." if ad["ad_cap_cents"] else ""))
            for ad in self.ads]
        f = self.fixture
        found.append(Citation(
            id=TERMS, kind="campaign terms", visible_on=f["as_of"], scenario="Invented sample",
            excerpt=f"Goal: {f['goal']}. Budget {money(f['budget_cents'])}. Placement cap "
                    f"{money(f['scope_cap_cents'])}. At most {f['max_bookings']} booking. {RATE} "
                    f"{'at least' if self.operator == '>=' else 'at most'} {percent(f['secondary']['limit_pct'])}."))
        return tuple(found)

    def figures(self, hypothetical: bool) -> list:
        found = []
        for row in self.rows:
            if row.cost_per_outcome_cents is not None:
                found.append(Fact(
                    id=f"cost-{row.ad_id}", label=f"{row.ad_label}: cost per first order",
                    value=row.cost_per_outcome_cents, unit="usd_cents_per_outcome", status="derived",
                    sources=row.sources, operands={"spend_cents": row.spend_cents, "outcomes": row.outcomes}))
            if row.rate_pct is not None:
                found.append(Fact(
                    id=f"rate-{row.ad_id}", label=f"{row.ad_label}: {RATE}", value=row.rate_pct, unit="percent",
                    status="derived", sources=row.sources,
                    operands={"numerator": row.rate_numerator, "denominator": row.rate_denominator}))
        found.append(Fact(id="ceiling", label="Uninstall ceiling", value=self.limit, unit="percent",
                          status="hypothetical" if hypothetical else "confirmed", sources=(TERMS,)))
        return found

    def context(self, changed: dict) -> ContextLine:
        f = self.fixture
        return ContextLine(
            client=f["brand"], scope=self.region, as_of=f["as_of"], deadline=f["deadline"], objective=f["goal"],
            limit_label="Uninstall ceiling", limit_pct=self.limit, budget_cents=self.budget,
            origins={"client": "scenario", "scope": "scenario", "as_of": "scenario", "deadline": "scenario",
                     "objective": "scenario",
                     "limit_pct": "user" if "secondary_limit_pct" in changed else "scenario",
                     "budget_cents": "user" if "budget_cents" in changed else "scenario"})

    def checks(self) -> tuple:
        plan = self.plan()
        booked = plan.budget_cents - plan.held_cents
        found = [Check(name="Within budget", status="pass",
                       detail=f"{money(booked)} of {money(plan.budget_cents)} booked, {money(plan.held_cents)} held.")]
        if plan.allocations:
            row = self.row(self.best)
            found += [
                Check(name="Within the caps", status="pass",
                      detail=f"{money(booked)} is no more than {money(row.cap_cents)}."),
                Check(name="Passes the ceiling", status="pass",
                      detail=f"{percent(row.rate_pct)} against {percent(self.limit)}, {self.operator} including equal."),
                Check(name="One booking", status="pass", detail="One ad in one placement.")]
        else:
            found.append(Check(name="Passes the ceiling", status="warn", detail="No ad qualifies, so nothing is booked."))
        found.append(Check(name="Best possible choice", status="not_run",
                           detail="Passing these checks does not prove that no better plan exists."))
        return tuple(found)

    def stages(self, planned: bool) -> tuple:
        return (
            Stage(name="Read the evidence", status="ran",
                  detail=f"{len(self.ads)} reports dated on or before {self.fixture['as_of']}."),
            Stage(name="Work out the figures", status="ran",
                  detail="Cost is spend divided by first orders. Rate is uninstalls divided by installs."),
            Stage(name="Apply the ceiling", status="ran",
                  detail=f"{sum(bool(r.meets_limit) for r in self.rows)} of {len(self.rows)} ads pass "
                         f"{percent(self.limit)}."),
            Stage(name="Draft the plan", status="ran" if planned else "skipped",
                  detail="One ad, one placement, within the caps." if planned else "This question books nothing."),
            Stage(name="Ask a model", status="skipped", detail="Precomputed example: no model was called."))


def _comparison(answer: Answer) -> str:
    cheap, best = answer.cheapest(), answer.best
    if cheap is None:
        return "No ad has a settled result to compare."
    limit = percent(answer.limit)
    said = f"{cheap.ad_label} was cheaper at {money(cheap.cost_per_outcome_cents)} per first order"
    if best is None:
        return f"{said}, but no ad passes the {limit} uninstall ceiling."
    other = answer.row(best)
    if cheap.ad_id == other.ad_id:
        return f"{said} and it passes the {limit} uninstall ceiling at {percent(cheap.rate_pct)}."
    return (f"{said}, but it misses the {limit} uninstall ceiling at {percent(cheap.rate_pct)}. {other.ad_label}, at "
            f"{money(other.cost_per_outcome_cents)}, is the cheapest ad that passes, at {percent(other.rate_pct)}.")


def _booking(answer: Answer) -> str:
    plan = answer.plan()
    if not plan.allocations:
        return f"Book nothing and hold {money(plan.held_cents)}: no ad qualifies under this ceiling."
    first = plan.allocations[0]
    return (f"Book the {first.ad_label.lower()}: {money(first.amount_cents)} of {money(plan.budget_cents)}, with "
            f"{money(plan.held_cents)} held. The amount is {answer.reason()}.")


def _explanation(answer: Answer) -> str:
    """Why the cheapest ad is not the one booked."""
    cheap = answer.cheapest()
    if cheap is None or cheap.meets_limit:
        return "No cheaper ad was turned down: the cheapest one passes the ceiling."
    return (f"{cheap.rate_numerator} of {cheap.rate_denominator} installs from the {cheap.ad_label.lower()} were "
            f"uninstalled within seven days, {percent(cheap.rate_pct)}, above the {percent(answer.limit)} ceiling. Its "
            f"lower cost of {money(cheap.cost_per_outcome_cents)} per first order does not override the limit.")


def _changes(before: Answer, after: Answer) -> tuple:
    old, new = before.plan(), after.plan()

    def booked(plan: Plan) -> str:
        return money(plan.budget_cents - plan.held_cents)

    def ad(plan: Plan) -> str:
        return plan.allocations[0].ad_label if plan.allocations else "Nothing"

    pairs = [("Uninstall ceiling", percent(before.limit), percent(after.limit)),
             ("Budget", money(before.budget), money(after.budget)), ("Ad", ad(old), ad(new)),
             ("Funded", booked(old), booked(new)), ("Held", money(old.held_cents), money(new.held_cents))]
    return tuple(Delta(label=label, before=was, after=now) for label, was, now in pairs if was != now)


def _turn(fixture: dict, action: dict, parent: Answer | None) -> tuple[TurnResult, Answer]:
    patch = action.get("patch") or {}
    unknown = set(patch) - {"budget_cents", "secondary_limit_pct"}
    if unknown:
        raise ValueError(f"the demo cannot change {', '.join(sorted(unknown))}")
    answer = Answer(fixture, patch.get("budget_cents", fixture["budget_cents"]),
                    patch.get("secondary_limit_pct", fixture["secondary"]["limit_pct"]))
    intent = "change" if patch else INTENTS.get(action["id"])
    if intent is None:
        raise ValueError(f"the demo has no answer for the action {action['id']}")
    plan = answer.plan() if intent in ("book", "change") else None
    warnings, delta, title = [], (), ""
    facts = answer.figures(hypothetical="secondary_limit_pct" in patch)
    headline = []
    if intent == "compare":
        message, title = _comparison(answer), "Cheaper is not the same as bookable"
        cheap = answer.cheapest()
        if cheap:
            headline = [(f"cost-{cheap.ad_id}", f"Cheapest: {cheap.ad_label.lower()}")]
            if answer.best and answer.best["id"] != cheap.ad_id:
                headline.append((f"cost-{answer.best['id']}", f"Cheapest that passes: {_name(answer.best).lower()}"))
    elif intent == "book":
        message, title = _booking(answer), "What to book"
    elif intent == "explain":
        message, title = _explanation(answer), "Why not the cheaper ad"
        cheap = answer.cheapest()
        if cheap:
            headline = [(f"rate-{cheap.ad_id}", f"{cheap.ad_label}: uninstall rate"), ("ceiling", "Uninstall ceiling"),
                        (f"cost-{cheap.ad_id}", f"{cheap.ad_label}: cost per first order")]
    else:
        delta = _changes(parent, answer) if parent else ()
        if "secondary_limit_pct" in patch:
            message = f"Hypothetical: with a {percent(answer.limit)} ceiling, {_booking(answer).replace('Book', 'book', 1)}"
            title = f"With a {percent(answer.limit)} ceiling"
            warnings.append(f"Hypothetical: the {percent(answer.limit)} ceiling is an assumption you chose, not the "
                            "recorded limit. The original answer is unchanged.")
        else:
            message = f"With a {money(answer.budget)} budget: {_booking(answer).replace('Book', 'book', 1)}"
            title = f"With a {money(answer.budget)} budget"
    named = dict(headline)
    order = [fact_id for fact_id, _ in headline]
    facts = sorted((f.model_copy(update={"group": "headline", "label": named[f.id]}) if f.id in named else f
                    for f in facts), key=lambda f: order.index(f.id) if f.id in order else len(order))
    result = TurnResult(
        turn_id=f"demo-{action['id']}", thread_id=THREAD,
        parent_turn_id=f"demo-{action['parent']}" if action.get("parent") else None, status="answered", intent=intent,
        question=action["label"], message=message, title=title, context=answer.context(patch),
        rows=tuple(answer.rows), facts=tuple(facts), plan=plan, citations=answer.citations(), checks=answer.checks(),
        stages=answer.stages(plan is not None), delta=delta, warnings=tuple(warnings),
        data_version=f"fixture-{fixture['version']}", usage=Usage(mode="replay", calls=0, cost_usd=0.0))
    return result, answer


def build_replay(fixture: dict) -> dict:
    """The clickable paths of the demo, each with its finished answer."""
    actions = {action["id"]: action for action in fixture["actions"]}
    roots = [key for key, action in actions.items() if not action.get("parent")]
    children = {key: [k for k, a in actions.items() if a.get("parent") == key] for key in actions}
    answers: dict = {}
    built: dict = {}
    for key, action in actions.items():  # the fixture lists a parent before its branches
        parent = action.get("parent")
        result, answers[key] = _turn(fixture, action, answers[parent] if parent else None)
        beside = children[parent] if parent else roots
        built[key] = {"label": action["label"], "parent": parent,
                      "next": children[key] or [k for k in beside if k != key],
                      "turn": result.model_dump(mode="json")}
    return {"brand": fixture["brand"], "placement": fixture["placement"], "disclaimer": DISCLAIMER, "start": roots,
            "actions": built}
