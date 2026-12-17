"""Between a stored conversation turn and the agent: what a turn remembers, and what the page is given.

A thread keeps two views of the same settlement: the agent's state, and the `Frame` the typed controls work on
(budget, date, limit, places), so that a control used after an answer of the agent changes that answer, and a question
asked after a control sees what the control set."""
from __future__ import annotations

from dataclasses import replace

from ..agent import verify
from ..agent.loop import TurnOutcome, options_of
from ..agent.types import AgentState, PlanSnapshot
from ..conversation.state import Frame
from . import presenter
from .contracts import AgentReport, ContextLine, Patch, Suggestion

PLANS_KEPT = 3
# Facts a plan's own card is drawn from: shown with the answer whether or not a sentence points at them.
PLAN_GROUPS = ("headline", "budget", "allocation", "unallocated", "not_booked", "rate", "rule", "pending", "cap",
               "before", "after")


def _delivered(scenario) -> tuple:
    return tuple(dict.fromkeys(d[0] for d in scenario.delivered))


def patch_for(state: AgentState, catalog) -> Patch:
    """What the user has set so far, as the planner and the controls read it."""
    scenario = catalog.scenarios.get(state.case_id) if state.case_id else None
    ads = None
    if scenario is not None and state.exclude_ad_ids:
        ads = tuple(a for a in _delivered(scenario) if a not in state.exclude_ad_ids)
    return Patch(budget_cents=state.budget_cents, as_of=state.as_of, deadline=state.deadline,
                 secondary_limit_pct=state.secondary_limit_pct, regions=state.regions_only or None, ad_ids=ads)


def with_controls(state: AgentState, catalog, patch: Patch) -> AgentState:
    """Values sent beside the words (a suggestion or a control) are settled before the model reads the question."""
    changes = patch.changes()
    if not changes:
        return state
    regions = changes.pop("regions", None)
    ads = changes.pop("ad_ids", None)
    if regions is not None:
        changes["regions_only"] = tuple(regions)
    scenario = catalog.scenarios.get(state.case_id) if state.case_id else None
    if ads is not None and scenario is not None:
        changes["exclude_ad_ids"] = tuple(a for a in _delivered(scenario) if a not in ads)
    return replace(state, **changes)


def frame_after(outcome: TurnOutcome, catalog, before: Frame | None, turn_id: str) -> Frame:
    state = outcome.state
    if state.campaign_id is None:
        return before or Frame()
    same = bool(before) and (before.campaign_id, before.scenario_id) == (state.campaign_id, state.case_id)
    regions = state.regions_only or ((state.region,) if state.region else ())
    return Frame(
        campaign_id=state.campaign_id, scenario_id=state.case_id, regions=regions, patch=patch_for(state, catalog),
        ad_ids=state.focus_ads,
        answer="book" if outcome.plan else before.answer if same else "compare",
        plan_turn_id=turn_id if outcome.plan else before.plan_turn_id if same else None,
        evidence_turn_id=turn_id if outcome.rows else before.evidence_turn_id if same else None)


def state_after_control(previous: AgentState, frame: Frame, catalog, message: str, plan, context) -> AgentState:
    """What the agent should remember after a turn that code worked out without it."""
    if frame.campaign_id is None:
        return previous
    kept = previous.campaign_id == frame.campaign_id and previous.case_id in (None, frame.scenario_id)
    base = previous if kept else AgentState(
        plans=previous.plans if previous.campaign_id == frame.campaign_id else ())
    plans = base.plans
    if plan is not None and frame.scenario_id:
        plans = (*plans, PlanSnapshot(
            case_id=frame.scenario_id, budget_cents=plan.budget_cents, held_cents=plan.held_cents,
            allocations=tuple({"ad_id": a.ad_id, "scope_id": a.scope_id, "region": a.region,
                               "amount_cents": a.amount_cents} for a in plan.allocations),
            as_of=(context.as_of if context else "") or "", question=message[:200]))[-PLANS_KEPT:]
    patch, scenario = frame.patch, catalog.scenarios.get(frame.scenario_id or "")
    excluded = () if patch.ad_ids is None or scenario is None else tuple(
        a for a in _delivered(scenario) if a not in patch.ad_ids)
    return AgentState(
        client=catalog.brand_of(frame.campaign_id), campaign_id=frame.campaign_id, case_id=frame.scenario_id,
        region=base.region, as_of=patch.as_of, deadline=patch.deadline, budget_cents=patch.budget_cents,
        secondary_limit_pct=patch.secondary_limit_pct, regions_only=patch.regions or (), exclude_ad_ids=excluded,
        focus_ads=base.focus_ads, plans=plans, summary=" ".join(message.split())[:300])


def context_of(outcome: TurnOutcome, catalog) -> ContextLine | None:
    """The line over an answer: only what this turn actually read."""
    state, used = outcome.state, outcome.used
    case_id = used.get("case_id") or (state.case_id if outcome.plan else None)
    scenario = catalog.scenarios.get(case_id) if case_id else None
    if scenario is not None:
        patch = patch_for(state, catalog) if state.case_id == case_id else Patch()
        shown = (used["region"],) if used.get("region") else ()
        return presenter.context_line(scenario, patch, shown, "book" if outcome.plan else "compare")
    campaign_id = used.get("campaign_id")
    if not campaign_id:
        return None
    return ContextLine(client=catalog.brand_of(campaign_id), scope=used.get("region") or "All places",
                       as_of=used.get("as_of"))


def stages_of(outcome: TurnOutcome) -> dict:
    """Stage name -> what was done, for the stages this turn ran."""
    names = {name for name, _ in outcome.calls}
    found = {"route": "the model read the question"} if outcome.status != "failed" else {}
    if "resolve_entity" in names:
        found["resolve"] = "names matched to the data"
    if names - {"resolve_entity", "ask_user"}:
        found["retrieve"] = "tools read the dataset"
    if outcome.plan is not None:
        found["rules"] = "booking rules applied"
        found["plan"] = "amounts set by code"
    if outcome.checked not in ("not_needed", "no_figures"):
        found["check"] = "numbers checked against the facts"
    return found


def cited(outcome: TurnOutcome) -> tuple[tuple, tuple]:
    """(facts, citations) the answer stands on. What was read and not used is left out. An answer whose wording was
    refused is its facts, so all of them stay."""
    if outcome.checked == "facts_only":
        return outcome.facts, outcome.citations
    words = " ".join((outcome.answer, *outcome.points))
    named = {f"F{n}" for mark in verify.CITATION.findall(words) for n in verify.DIGITS.findall(mark)}
    if outcome.visual:
        named |= {bar.fact_id for bar in outcome.visual.bars}
    planned = outcome.plan is not None or bool(outcome.alternatives)
    facts = tuple(f for f in outcome.facts if f.id in named or (planned and f.group in PLAN_GROUPS))
    plans = [p for p in (outcome.plan, *(a.plan for a in outcome.alternatives)) if p is not None]
    used = {source for fact in facts for source in fact.sources}
    used |= {source for plan in plans for a in plan.allocations for source in a.sources}
    rows = (*outcome.rows, *(row for a in outcome.alternatives for row in a.rows))
    used |= {source for row in rows for source in row.sources}
    used |= {ad.ad_id for ad in outcome.ads}
    return facts, tuple(c for c in outcome.citations if c.id in used)


def fields_of(outcome: TurnOutcome, catalog) -> dict:
    """The turn result's fields that come from the agent; the service adds identity, usage and the delta."""
    outside = outcome.status == "out_of_scope"
    facts, citations = cited(outcome)
    return {
        "status": "no_match" if outside else outcome.status,
        "intent": "unsupported" if outside else outcome.kind,
        "title": outcome.title,
        "message": presenter.clean(outcome.answer),
        "context": context_of(outcome, catalog),
        "rows": outcome.rows, "ads": outcome.ads, "facts": facts, "plan": outcome.plan,
        "citations": citations, "checks": outcome.checks, "warnings": outcome.warnings,
        "suggestions": tuple(Suggestion(label=f, message=f) for f in outcome.follow_ups),
        "agent": AgentReport(
            points=tuple(map(presenter.clean, outcome.points)), visual=outcome.visual, options=options_of(outcome),
            alternatives=outcome.alternatives,
            understood=outcome.understood, steps=outcome.steps, rules=outcome.rules,
            prompt_versions=outcome.prompt_versions, checked=outcome.checked),
    }
