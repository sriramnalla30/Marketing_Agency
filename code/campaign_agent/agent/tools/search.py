"""search_catalog, and the search by words behind find_cases: what the user says, matched to campaigns, decisions and
ads. Word similarity and exact figures first; the model judges meaning only where the words do not settle it."""
from __future__ import annotations

from ...data.store import id_number
from ...format import cents, day, join, money
from .. import meaning, retrieval, verify
from ..types import ToolContext, ToolResult, iso
from .common import ToolError, brand_of, case_label, case_options, cite, need_campaign, places, search_index, settle, short

SHOWN = 3
FLOOR = 0.2  # a text that shares less than this with every entry has found none of them
AGREE = 0.15  # what one exact figure adds where the words alone do not settle it
BY_MEANING = "meaning"


def _figures(args) -> dict:
    """The typed figures and dates of a search, as the decisions hold them."""
    iso(getattr(args, "as_of", None)), iso(getattr(args, "deadline", None))
    budget = getattr(args, "budget_usd", None)
    return {"budget_cents": None if budget is None else cents(budget), "as_of": getattr(args, "as_of", None),
            "deadline": getattr(args, "deadline", None), "limit_pct": getattr(args, "secondary_limit_pct", None),
            "min_confirmed_outcomes": getattr(args, "min_confirmed_outcomes", None)}


def campaign_entries(ctx: ToolContext) -> list[dict]:
    return [{"id": c.campaign_id, "about": f"{c.brand}: {short(c.goal, 220)} Counts: {short(c.counts, 200)} "
                                           f"Places: {join(c.places)}."} for c in search_index(ctx).cards]


def _by_meaning(ctx: ToolContext, kind: str, wanted: str, entries: list[dict]) -> list | None:
    return meaning.match(ctx.client_factory, ctx.usage, kind=kind, wanted=wanted, message=ctx.question,
                         entries=entries)


def top(scores: dict, floor: float = FLOOR) -> list:
    found = sorted((key for key, score in scores.items() if score >= floor), key=lambda k: (-scores[k], str(k)))
    return found[:SHOWN]


# ---- decisions --------------------------------------------------------------------

def rank_cases(ctx: ToolContext, wanted: str, *, campaign_id: str | None = None, region: str | None = None,
               figures: dict | None = None) -> tuple[list, tuple]:
    """(decisions best first, the ones the words clearly are)."""
    index = search_index(ctx)
    # A later search of the same turn keeps what an earlier one was told: they read one message.
    ctx.figures.update({name: value for name, value in (figures or {}).items() if value is not None})
    figures = dict(ctx.figures)
    ranked = index.cases(wanted, ctx.question, campaigns={campaign_id} if campaign_id else None, figures=figures)

    def here(found) -> list:
        if not region:
            return list(found)
        return [m for m in found
                if region.casefold() in {p.casefold() for p in places(ctx.catalog.scenarios[m.case_id])}]

    ranked = here(ranked)
    clear = index.clear(ranked)
    if clear:
        return ranked, clear
    if not campaign_id:  # the words are not a recorded question: whose campaign do they describe?
        named = _by_meaning(ctx, "campaign", wanted, campaign_entries(ctx))
        if named:
            scores = {m.case_id: m.score for m in ranked}
            every = index.cases(wanted, ctx.question, campaigns=set(named), figures=figures)
            held = {m.case_id: m for m in every}
            ranked = here(
                retrieval.Match(s.scenario_id, scores.get(s.scenario_id, 0.0),
                                (BY_MEANING, *held.get(s.scenario_id, retrieval.Match("", 0.0, ())).matched))
                for campaign in named for s in sorted(ctx.catalog.scenarios_of(campaign), key=lambda s: s.as_of,
                                                      reverse=True))
    ranked.sort(key=lambda m: -_weight(m))
    return ranked, tied(ranked, ctx.catalog)


def _exact(found) -> int:
    """How many of the stated figures and dates the decision holds."""
    return sum(x not in ("wording", BY_MEANING) for x in found.matched)


def _weight(found) -> float:
    return found.score + AGREE * _exact(found)


def tied(ranked: list, catalog) -> tuple:
    """The closest decisions, when there are several and nothing said can tell them apart: they hold a stated figure,
    weigh the same, and record the very same question or hold two or more of the figures. A single close decision is
    offered, never taken."""
    if not ranked or not _exact(ranked[0]):
        return ()
    best = _weight(ranked[0])
    found = [m for m in ranked if _exact(m) and abs(_weight(m) - best) <= retrieval.TIE]
    alike = len({catalog.scenarios[m.case_id].question for m in found}) == 1
    if len(found) < 2 or not (alike or all(_exact(m) >= 2 for m in found)):
        return ()
    return tuple(sorted((m.case_id for m in found), key=id_number))


def _case_row(ctx: ToolContext, found) -> dict:
    s = ctx.catalog.scenarios[found.case_id]
    return {"id": s.scenario_id, "case_id": s.scenario_id, "campaign_id": s.campaign_id, "brand": s.brand,
            "as_of": s.as_of, "deadline": s.deadline, "budget": money(s.budget_cents), "places": list(places(s)),
            "limit_pct": s.limit_pct, "matched": list(found.matched), "question": short(s.question, 160)}


def found_cases(ctx: ToolContext, ranked: list, clear: tuple, limit: int = SHOWN) -> ToolResult:
    """The result of a search for decisions, and what it settles."""
    shown = [m for m in ranked if m.case_id in clear] or ranked[:limit]
    ids = [m.case_id for m in shown]
    ctx.ranked = [m.case_id for m in ranked[:SHOWN]]
    ctx.matched = clear or ctx.matched  # a vaguer search does not undo what an exacter one found
    fact = ctx.ledger.add("Decisions the words match" if clear else "Decisions closest to the words", len(shown),
                          "count", sources=ids, group="count")
    ctx.read([{"returned_ids": ids}])
    cite(ctx, ids)
    result = ToolResult(facts=[fact], rows=[_case_row(ctx, m) for m in shown])
    if len(clear) == 1:
        scenario = ctx.catalog.scenarios[clear[0]]
        ctx.established_cases.add(clear[0])
        settle(ctx, campaign_id=scenario.campaign_id, case_id=clear[0])
        ctx.note_understood(case_label(scenario))
    elif clear:
        result.notes.append(f"{len(clear)} decisions fit equally. Call plan_budget with any one of them: each "
                            "is planned, side by side. Then ask which with ask_user.")
    elif shown:
        result.options = case_options([ctx.catalog.scenarios[i] for i in ids])
        result.notes.append("No recorded question is these words. These are the closest decisions, not a match: ask "
                            "which with ask_user if the question needs one.")
    else:
        result.notes.append("No decision matches these words or figures.")
    return result


# ---- the tool -----------------------------------------------------------------------

def _rows(ctx: ToolContext, kind: str, ids: list, how: str) -> list[dict]:
    if kind == "campaign":
        cards = {c.campaign_id: c for c in search_index(ctx).cards}
        return [{"id": i, "campaign_id": i, "brand": cards[i].brand, "goal": short(cards[i].goal, 160),
                 "places": list(cards[i].places), "total_budget": cards[i].budget, "matched": [how]} for i in ids]
    ads = ctx.catalog.ads
    return [{"id": i, "campaign_id": ads[i].campaign_id, "brand": ads[i].brand, "format": ads[i].format,
             "copy": short(ads[i].ad_copy, 120), "matched": [how]} for i in ids]


def _search_others(ctx: ToolContext, kind: str, wanted: str, campaign_id: str | None) -> ToolResult:
    """Campaigns or ads, by meaning and by words."""
    index = search_index(ctx)
    scores = (index.campaigns if kind == "campaign" else index.ads).scores(wanted)
    if kind == "campaign":
        entries = campaign_entries(ctx)
    else:
        ours = {i for i, a in ctx.catalog.ads.items() if campaign_id in (None, a.campaign_id)}
        scores = {i: s for i, s in scores.items() if i in ours}
        chosen = ours if campaign_id else set(sorted(scores, key=lambda i: -scores[i])[:40])
        entries = [{"id": i, "about": f"{ctx.catalog.ads[i].brand} {ctx.catalog.ads[i].format} ad: "
                                      f"{short(ctx.catalog.ads[i].ad_copy, 160)}"} for i in sorted(chosen)]
    methods = {"words": top(scores)}
    if ctx.client_factory is not None:
        methods[BY_MEANING] = _by_meaning(ctx, kind, wanted, entries)
    named = methods.get(BY_MEANING)
    ids, how = (named, BY_MEANING) if named else (methods["words"], "words")
    if ids:
        result = ToolResult(rows=_rows(ctx, kind, ids, how))
        result.facts = [ctx.ledger.add(f"{kind.capitalize()}s closest to the words", len(ids), "count", sources=ids,
                                       group="count")]
        cite(ctx, ids)
        if named is not None and not named:
            result.candidates = list(ids)
            result.notes.append("These share words only; none is what was described. Do not take one without asking.")
        return result
    if verify.proven_absent(methods):
        fact = ctx.ledger.add(f"{kind} described as {short(wanted, 80)!r}", None, "text", status="unavailable",
                              display="not in the data")
        return ToolResult(facts=[fact], missing=True, notes=["Two searches found nothing."])
    return ToolResult(candidates=top(scores, 0.0),
                      notes=["The search could not be completed, so this may still be in the data."])


def search_catalog(ctx: ToolContext, args) -> ToolResult:
    wanted = args.text or ctx.question
    if not wanted:
        raise ToolError("give text: what to look for")
    campaign_id = need_campaign(ctx, args.campaign_id) if args.campaign_id else None
    figures = _figures(args)
    # Figures and dates belong to decisions: a search for a campaign that has any is a search for one of its decisions.
    if args.kind == "case" or (args.kind == "campaign" and any(v is not None for v in figures.values())):
        ranked, clear = rank_cases(ctx, wanted, campaign_id=campaign_id, region=args.region, figures=figures)
        return found_cases(ctx, ranked, clear)
    return _search_others(ctx, args.kind, wanted, campaign_id)
