"""Checks on a conversational answer, made apart from whatever produced it: what was asked against what was
answered, every source against the records, every booking against the limits, and the produced row against the
project's own evaluator. No model is involved."""
from __future__ import annotations

import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from campaign_agent.application.contracts import Check
from campaign_agent.output.writer import write_output

from .findings import ERROR, WARNING
from .main import review

NAMES = ("scope_matches_intent", "sources_visible", "no_peer_funded", "within_budget_and_caps", "evaluator_review")
SHOWN = 3  # problems spelled out in one check


@dataclass(frozen=True)
class Expected:
    """What the answer was asked to be, worked out from the words and the conversation and not from the answer."""
    campaign_id: str
    as_of: str
    budget_cents: int = 0
    regions: tuple = ()  # the places asked about; none means all
    only_regions: tuple | None = None  # money may go here and nowhere else
    only_ad_ids: tuple | None = None
    scope_regions: Mapping = field(default_factory=dict)  # scope_id -> place, for the decision's placements
    scope_caps: Mapping = field(default_factory=dict)  # scope_id -> cents or None


def _result(name: str, problems: list, warnings: tuple = ()) -> Check:
    if problems:
        return Check(name=name, status="fail", detail="; ".join(problems[:SHOWN]))
    if warnings:
        return Check(name=name, status="warn", detail="; ".join(warnings[:SHOWN]))
    return Check(name=name, status="pass")


def _scope(expected: Expected, rows, plan) -> Check:
    problems = []
    if expected.regions:
        problems += [f"a row for {r.region} was not asked for" for r in rows if r.region not in expected.regions]
    for item in plan.allocations if plan else ():
        if item.scope_id not in expected.scope_regions or expected.scope_regions[item.scope_id] != item.region:
            problems.append(f"{item.scope_id} is not a placement of this decision")
        if expected.only_regions is not None and item.region not in expected.only_regions:
            problems.append(f"money goes to {item.region}, only {', '.join(expected.only_regions)} was asked")
        if expected.only_ad_ids is not None and item.ad_id not in expected.only_ad_ids:
            problems.append(f"money goes to {item.ad_id}, which was not asked for")
    return _result(NAMES[0], problems)


def _sources(store, expected: Expected, rows, facts, citations, plan) -> Check:
    cited = {c.id for c in citations}
    used = [*(i for f in facts for i in f.sources), *(i for r in rows for i in r.sources),
            *(i for a in (plan.allocations if plan else ()) for i in a.sources)]
    problems = [f"{i} is used but not cited" for i in dict.fromkeys(used) if i not in cited]
    for citation in citations:
        late = citation.visible_on is not None and citation.visible_on > expected.as_of
        if late or not store.visible_at(citation.id, expected.as_of):
            problems.append(f"{citation.id} does not exist at {expected.as_of}")
    return _result(NAMES[1], problems)


def _peers(store, expected: Expected, plan) -> Check:
    if plan is None:
        return Check(name=NAMES[2], status="not_run")
    problems = []
    for item in plan.allocations:
        ad = store.ad(item.ad_id)
        if not ad or ad["ad_source"] != "campaign" or ad["campaign_id"] != expected.campaign_id:
            problems.append(f"{item.ad_id} is not an ad of this client")
    return _result(NAMES[2], problems)


def _money(expected: Expected, rows, plan) -> Check:
    if plan is None:
        return Check(name=NAMES[3], status="not_run")
    problems, by_scope = [], defaultdict(int)
    total = sum(a.amount_cents for a in plan.allocations)
    if plan.budget_cents != expected.budget_cents:
        problems.append("the plan is for another budget than the one asked")
    if total > expected.budget_cents:
        problems.append("more is booked than the budget")
    if plan.held_cents != plan.budget_cents - total:
        problems.append("booked and held money do not add up to the budget")
    caps = {(r.ad_id, r.scope_id): r.cap_cents for r in rows}
    for item in plan.allocations:
        by_scope[item.scope_id] += item.amount_cents
        cap = caps.get((item.ad_id, item.scope_id))
        if cap is not None and item.amount_cents > cap:
            problems.append(f"{item.ad_id} is booked above its own limit")
    for scope_id, amount in by_scope.items():
        cap = expected.scope_caps.get(scope_id)
        if cap is not None and amount > cap:
            problems.append(f"{scope_id} is booked above its limit")
    return _result(NAMES[3], problems)


def _evaluator(store, run: dict | None) -> Check:
    """The produced row through the evaluator the batch output goes through, from a one-row file of its own."""
    if run is None:
        return Check(name=NAMES[4], status="not_run")
    case_id = run["request"]["case_id"]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "output.csv"
        write_output(path, [run["trace"]["final_row"]])
        findings = review(store, path, [run["request"]], "release", {case_id: run["trace"]})
    said = {level: [f"{f.check}: {f.message}" for f in findings if f.severity == level] for level in (ERROR, WARNING)}
    return _result(NAMES[4], said[ERROR], tuple(said[WARNING]))


def check_answer(store, expected: Expected, *, rows=(), facts=(), citations=(), plan=None,
                 run: dict | None = None) -> tuple[Check, ...]:
    """`store` is the decision's own view of the records; `run` holds its request and the planning trace."""
    return (_scope(expected, rows, plan), _sources(store, expected, rows, facts, citations, plan),
            _peers(store, expected, plan), _money(expected, rows, plan), _evaluator(store, run))
