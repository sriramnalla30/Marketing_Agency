"""What several tools need: names of decisions, the gate on decisions, citations and the slots a call settles."""
from __future__ import annotations

import unicodedata
from collections import Counter

from ...data.view import ANY_DATE
from ...discovery.catalog import run_key
from ...discovery.compare import cite as cite_records
from ...format import day, join, money
from .. import retrieval
from ..types import ToolContext, ToolResult

__all__ = ["ANY_DATE", "ToolError", "brand_of", "carried", "case_label", "case_options", "cite", "dated", "gate", "name_key",
           "need_ad", "need_campaign", "need_case", "need_case_of", "note_hidden", "place_name", "places",
           "pooled_cutoff", "pooled_runs", "row_names", "search_index", "settle", "short"]

# What belongs to one decision: a call about another one must not keep it.
CASE_SLOTS = ("case_id", "region", "as_of", "deadline", "budget_cents", "secondary_limit_pct",
              "min_confirmed_outcomes", "regions_only", "exclude_ad_ids")


class ToolError(Exception):
    """A call that cannot be answered; the words say how to fix it."""


def short(text: str | None, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else f"{text[:limit - 3]}..."


def name_key(text: str) -> str:
    """A name without capitals, accents, spaces or punctuation."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", text.casefold()) if ch.isalnum())


def place_name(catalog, typed: str) -> str | None:
    """The data's spelling of a place: a hyphen for its long dash, or other capitals, is still that place."""
    return next((place for place in catalog.regions() if name_key(place) == name_key(typed)), None)


def row_names(rows) -> dict:
    """{row key: how to call it}. One decision can hold two placements in one city, and they must not be confused."""
    shared = Counter((r.ad_id, r.region) for r in rows)
    return {r.key: f"{r.ad_label} in {r.region}" + (f" ({r.scope_id})" if shared[(r.ad_id, r.region)] > 1 else "")
            + ("" if r.eligible else " [placement not eligible]") for r in rows}


def need_campaign(ctx: ToolContext, campaign_id: str) -> str:
    if not ctx.catalog.scenarios_of(campaign_id):
        raise ToolError(f"there is no campaign {campaign_id!r}; get IDs from resolve_entity or get_campaign")
    return campaign_id


def need_case(ctx: ToolContext, case_id: str):
    scenario = ctx.catalog.scenarios.get(case_id)
    if scenario is None:
        raise ToolError(f"there is no case {case_id!r}; get IDs from find_cases")
    return scenario


def need_case_of(ctx: ToolContext, case_id: str, campaign_id: str):
    """The decision, only if it is one of this client's."""
    scenario = need_case(ctx, case_id)
    if scenario.campaign_id != campaign_id:
        raise ToolError(f"{case_id} is not a decision of {campaign_id}")
    return scenario


def carried(ctx: ToolContext, case_id: str, name: str, value):
    """What the call gave, else what the conversation had already set for this decision."""
    if value is not None or ctx.state.case_id != case_id:
        return value
    found = getattr(ctx.state, name)
    return None if found == () else found


def need_ad(ctx: ToolContext, ad_id: str):
    ad = ctx.catalog.ads.get(ad_id)
    if ad is None:
        raise ToolError(f"there is no ad {ad_id!r}; get IDs from list_ads")
    return ad


def search_index(ctx: ToolContext):
    if ctx.index is None:
        ctx.index = retrieval.index_of(ctx.store, ctx.catalog)
    return ctx.index


def brand_of(ctx: ToolContext, campaign_id: str) -> str:
    return ctx.catalog.brand_of(campaign_id)


def settle(ctx: ToolContext, *, campaign_id: str | None = None, **slots) -> None:
    """Record what this call settled, for the thread's state. A second client, or a second decision, in one turn keeps
    nothing of the first one's."""
    if campaign_id:
        if ctx.used.get("campaign_id", campaign_id) != campaign_id:
            ctx.used.clear()
        ctx.used["campaign_id"], ctx.used["client"] = campaign_id, brand_of(ctx, campaign_id)
    case_id = slots.get("case_id")
    if case_id and ctx.used.get("case_id", case_id) != case_id:
        for name in CASE_SLOTS:
            ctx.used.pop(name, None)
    ctx.used.update({name: value for name, value in slots.items() if value is not None})


def places(scenario, *, eligible_only: bool = False) -> tuple[str, ...]:
    return tuple(sorted({s.region for s in scenario.scopes if s.eligible or not eligible_only}))


def dated(scenario, as_of: str) -> str:
    """How to name a decision: by its own date. A what-if evidence date is said apart, never as its date."""
    own = day(scenario.as_of)
    return own if as_of == scenario.as_of else f"{own}, using only reports up to {day(as_of)}"


def case_label(scenario) -> str:
    return (f"Decision of {day(scenario.as_of)}: {money(scenario.budget_cents)} budget, "
            f"{join(places(scenario)) or 'no places'} ({scenario.scenario_id.replace('_', ' ')})")


def case_options(scenarios, limit: int = 4) -> list[dict]:
    """The newest decisions first, as choices for one clarifying question."""
    newest = sorted(scenarios, key=lambda s: (s.as_of, s.scenario_id), reverse=True)
    return [{"label": case_label(s), "resolves": {"case_id": s.scenario_id}} for s in newest[:limit]]


def gate(ctx: ToolContext, case_id: str) -> ToolResult | None:
    """A decision is used only when the user settled on it. None: go ahead."""
    scenario = need_case(ctx, case_id)
    siblings = ctx.catalog.scenarios_of(scenario.campaign_id)
    if case_id in ctx.established_cases or len(siblings) == 1:
        return None
    wanted = (ctx.used.get("region") or ctx.state.region or "").casefold()
    found = [s for s in siblings if not wanted or wanted in {p.casefold() for p in places(s)}] or list(siblings)
    return ToolResult(
        error="ambiguous", options=case_options(found),
        notes=[f"{len(found)} decision snapshots fit and the user has not picked one. Ask with ask_user; do not choose."])


def pooled_cutoff(ctx: ToolContext, campaign_id: str, as_of: str | None) -> str:
    """The evidence date of a look over all decisions: the one asked for, else the one this client's thread holds."""
    set_earlier = ctx.state.as_of if ctx.state.campaign_id == campaign_id else None
    return as_of or set_earlier or ANY_DATE


def pooled_runs(ctx: ToolContext, campaign_id: str, cutoff: str, *, ads=(), delivery_ids=(), region: str | None = None,
                by_case: bool = False) -> tuple[dict, int]:
    """({key: (run, region, case_id, success_event)}, repeats) of a client's delivered runs over all its decisions.
    The same ad, date, spend, impressions and clicks seen again is one run. `by_case`: each decision keeps every run it
    saw, so a copy is only a repeat inside one decision."""
    seen, repeats = {}, 0
    for s in ctx.catalog.scenarios_of(campaign_id):
        regions = {p.scope_id: p.region for p in s.scopes}
        for ad_id, scope_id, delivery_id, delivered_on in s.delivered:
            if delivered_on > cutoff or (ads and ad_id not in ads) or (delivery_ids and delivery_id not in delivery_ids) \
                    or (region and regions[scope_id].casefold() != region.casefold()):
                continue
            run = ctx.store.delivery(delivery_id, cutoff)
            key = (s.scenario_id, run_key(run)) if by_case else run_key(run)
            if key in seen:
                repeats += 1
                continue
            seen[key] = (run, regions[scope_id], s.scenario_id, s.success_event)
    return seen, repeats


def cite(ctx: ToolContext, ids, as_of: str = ANY_DATE, view=None) -> None:
    missing = [i for i in ids if i not in ctx.citations]
    ctx.citations.update({c.id: c for c in cite_records(view or ctx.store, missing, as_of)})


def note_hidden(ctx: ToolContext, case_id: str, view) -> None:
    hidden = view.hidden_after_cutoff(case_id)
    count = sum(len(ids) for ids in hidden.values())
    as_of = view.request(case_id)["as_of"]
    ctx.note_rule(f"Only records reported by {day(as_of)} are used" + (f"; {count} later ones were ignored." if count
                                                                      else "."))
