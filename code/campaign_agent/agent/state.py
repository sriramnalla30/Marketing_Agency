"""How a thread's memory moves on. Code writes it from what the tools settled; the model only reads it."""
from __future__ import annotations

from dataclasses import replace

from .types import AgentState, ToolContext

SUMMARY_LIMIT = 300
PLANS_KEPT = 3
CARRIED = ("client", "case_id", "region", "as_of", "deadline", "budget_cents", "secondary_limit_pct",
           "min_confirmed_outcomes", "regions_only", "exclude_ad_ids", "focus_ads")


def next_state(state: AgentState, ctx: ToolContext, answer: str, pending: dict | None = None) -> AgentState:
    """Nothing of one client, or of one decision's money and dates, is carried silently into another."""
    used = ctx.used
    campaign_id = used.get("campaign_id") or state.campaign_id
    base = state
    if campaign_id != state.campaign_id:
        base = AgentState(campaign_id=campaign_id)
    elif used.get("case_id") and state.case_id and used["case_id"] != state.case_id:
        base = AgentState(client=state.client, campaign_id=campaign_id, region=state.region, plans=state.plans)
    changes = {name: used[name] for name in CARRIED if name in used}
    plans = (*base.plans, *ctx.plans_made)[-PLANS_KEPT:]
    return replace(base, campaign_id=campaign_id, plans=plans, pending_question=pending,
                   summary=" ".join(answer.split())[:SUMMARY_LIMIT], **changes)


def apply_choice(state: AgentState, resolves: dict, client_of) -> AgentState:
    """What a click settles. `client_of(campaign_id, case_id)` -> (client, campaign_id)."""
    changes: dict = {}
    if resolves.get("case_id") or resolves.get("campaign_id"):
        client, campaign_id = client_of(resolves.get("campaign_id"), resolves.get("case_id"))
        if campaign_id != state.campaign_id:
            state = AgentState()
        changes.update(client=client, campaign_id=campaign_id)
    if resolves.get("case_id"):
        if state.case_id and resolves["case_id"] != state.case_id:
            state = replace(state, as_of=None, deadline=None, budget_cents=None, secondary_limit_pct=None,
                            min_confirmed_outcomes=None, regions_only=(), exclude_ad_ids=())
        changes["case_id"] = resolves["case_id"]
    if resolves.get("region"):
        changes["region"] = resolves["region"]
    if resolves.get("deadline"):
        changes["deadline"] = resolves["deadline"]
    if resolves.get("ad_ids"):
        changes["focus_ads"] = tuple(resolves["ad_ids"])
    return replace(state, pending_question=None, **changes)


def for_model(state: AgentState) -> dict:
    """The state as the model reads it: what is settled, nothing else."""
    found = {name: getattr(state, name) for name in
             ("client", "campaign_id", "case_id", "region", "as_of", "deadline", "budget_cents",
              "secondary_limit_pct", "min_confirmed_outcomes", "regions_only", "exclude_ad_ids", "focus_ads",
              "summary")}
    found = {name: value for name, value in found.items() if value not in (None, "", ())}
    if state.plans:
        last = state.plans[-1]
        found["last_plan"] = {"case_id": last.case_id, "budget_cents": last.budget_cents,
                              "allocations": [f"{a['ad_id']} in {a['region']}: {a['amount_cents']} cents"
                                              for a in last.allocations]}
    return found
