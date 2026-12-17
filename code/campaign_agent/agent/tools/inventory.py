"""list_ads, list_placements and find_cases: what exists, without any result numbers."""
from __future__ import annotations

from collections import Counter

from ...application.contracts import AdItem
from ...data.store import id_number
from ...format import ad_label, day, join, money
from ..types import MAX_ROWS, ToolContext, ToolResult, iso
from . import search
from .common import (ToolError, brand_of, case_label, case_options, cite, need_campaign, need_case_of, places, settle,
                     short)


def _delivered(ctx: ToolContext, campaign_id: str, region: str | None, case_id: str | None) -> list[AdItem]:
    if case_id:
        scenario = need_case_of(ctx, case_id, campaign_id)
        wanted = {s.scope_id for s in scenario.scopes if not region or s.region.casefold() == region.casefold()}
        ids = sorted({ad for ad, scope, *_ in scenario.delivered if scope in wanted}, key=id_number)
        found = ctx.catalog.inventory(campaign_id, ad_ids=ids, regions=(region,) if region else (), only=scenario)
        return [a for a in found if a.ad_id in ids]
    return list(ctx.catalog.inventory(campaign_id, regions=(region,) if region else ()))


def list_ads(ctx: ToolContext, args) -> ToolResult:
    campaign_id = need_campaign(ctx, args.campaign_id)
    brand = brand_of(ctx, campaign_id)
    if args.region or args.case_id:
        ads = _delivered(ctx, campaign_id, args.region, args.case_id)
        where = f" delivered in {args.region}" if args.region else ""
        where += f" in {args.case_id.replace('_', ' ')}" if args.case_id else ""
    else:
        history = {a.ad_id: a for a in ctx.catalog.inventory(campaign_id)}
        ads = [history.get(i.ad_id) or AdItem(ad_id=i.ad_id, ad_label=ad_label(i.ad_id, i.format), format=i.format,
                                              ad_copy=i.ad_copy, cta=i.cta, note="No delivery is recorded.")
               for i in sorted(ctx.catalog.ads.values(), key=lambda a: id_number(a.ad_id))
               if i.campaign_id == campaign_id and i.source == "campaign"]
        where = ""
    wanted = {f.casefold() for f in args.formats or ()}
    if wanted - {"text", "video", "image"}:
        raise ToolError("formats are text, video or image")
    ads = [a for a in ads if not wanted or a.format in wanted]
    ids = [a.ad_id for a in ads]
    ctx.read([{"returned_ids": ids}])
    cite(ctx, ids)
    label = f"{brand} client ads{where}"
    facts = [ctx.ledger.add(label, len(ads), "count", sources=ids, group="count")]
    for kind, count in sorted(Counter(a.format for a in ads).items()):
        facts.append(ctx.ledger.add(f"{kind.capitalize()} ads among the {label}", count, "count",
                                    sources=[a.ad_id for a in ads if a.format == kind], group="format"))
    facts.append(ctx.ledger.add(f"IDs of the {label}", ", ".join(ids) or "none", sources=ids))
    peers = [a for a in ctx.store.ads_for_campaign(campaign_id, "peer")]
    rows = [{"ad_id": a.ad_id, "format": a.format, "copy": short(a.ad_copy, 80), "button": a.cta,
             "places": list(a.regions)} for a in ads]
    notes = [] if ads else [f"No {brand} client ad matches."]
    if peers:
        named = join(f"{a['ad_id']} ({a['brand']})" for a in peers[:6])
        if args.include_peers:
            rows += [{"ad_id": a["ad_id"], "brand": a["brand"], "role": "competitor, not the client's",
                      "format": a["media_type"] or "text", "copy": short(a["ad_copy"], 80)} for a in peers]
            cite(ctx, [a["ad_id"] for a in peers])
        ctx.note_rule(f"Competitor ads ({named}) are reference only and are not counted as {brand} ads.")
        facts.append(ctx.ledger.add(f"Competitor ads kept as reference, not counted as {brand} ads", named,
                                    sources=[a["ad_id"] for a in peers]))
    if not args.region and not args.case_id:
        ctx.note_rule("Ad inventory covers every report in the archive.")
    ctx.ads = ads
    settle(ctx, campaign_id=campaign_id, region=args.region, case_id=args.case_id)
    return ToolResult(facts=facts, rows=rows, notes=notes)


def list_placements(ctx: ToolContext, args) -> ToolResult:
    campaign_id = need_campaign(ctx, args.campaign_id)
    scenarios = [need_case_of(ctx, args.case_id, campaign_id)] if args.case_id \
        else list(ctx.catalog.scenarios_of(campaign_id))
    rows, trace = [], []
    for scenario in scenarios:
        caps = {s["scope_id"]: s["max_spend_usd"] for s in ctx.store.scopes_for_case(scenario.scenario_id, trace)}
        for scope in scenario.scopes:
            if args.region and scope.region.casefold() != args.region.casefold():
                continue
            if args.platform and scope.platform.casefold() != args.platform.casefold():
                continue
            if args.eligible_only and not scope.eligible:
                continue
            cap = caps.get(scope.scope_id)
            rows.append({"case_id": scenario.scenario_id, "scope_id": scope.scope_id, "region": scope.region,
                         "platform": scope.platform, "channel": scope.channel, "audience": short(scope.audience, 60),
                         "eligible": scope.eligible, "cap": "none stated" if cap is None else money(int(cap * 100))})
    ctx.read(trace)
    ids = [r["scope_id"] for r in rows]
    brand = brand_of(ctx, campaign_id)
    add = ctx.ledger.add
    facts = [add(f"{brand} placements matching", len(rows), "count", sources=ids[:40]),
             add("Placements not eligible for booking", sum(not r["eligible"] for r in rows), "count",
                 sources=[r["scope_id"] for r in rows if not r["eligible"]][:40]),
             add("Places covered", join(sorted({r["region"] for r in rows})) or "none")]
    cite(ctx, ids[:40])
    notes = ["Each decision snapshot has its own placement IDs."]
    if len(rows) > MAX_ROWS:
        counted = Counter((r["region"], r["platform"], r["eligible"]) for r in rows)
        rows = [{"region": g, "platform": p, "eligible": e, "placements": n} for (g, p, e), n in sorted(counted.items())]
        notes.append("Too many to list one by one, so they are counted by place and platform.")
    if any(not r["eligible"] for r in rows):
        ctx.note_rule("A placement that is not eligible can be described and is never funded.")
    settle(ctx, campaign_id=campaign_id, region=args.region, case_id=args.case_id)
    return ToolResult(facts=facts, rows=rows, notes=notes)


def _tested(ctx: ToolContext, scenario, region: str | None) -> bool:
    """A test of this decision ran, in the place asked about if one is."""
    if not region:
        return bool(scenario.comparison_ids)
    places_of = {s.scope_id: s.region.casefold() for s in scenario.scopes}
    there = [d[2] for d in scenario.delivered if places_of.get(d[1]) == region.casefold()]
    return bool(there) and bool(ctx.store.ab_tests(there, scenario.as_of))


def find_cases(ctx: ToolContext, args) -> ToolResult:
    if args.question:  # by the words of the recorded question, over every campaign unless one is named
        campaign_id = need_campaign(ctx, args.campaign_id) if args.campaign_id else None
        ranked, clear = search.rank_cases(ctx, args.question, campaign_id=campaign_id, region=args.region)
        return search.found_cases(ctx, ranked, clear, limit=args.limit if args.campaign_id else search.SHOWN)
    if not args.campaign_id:
        raise ToolError("give campaign_id, or question: the words of the message")
    campaign_id = need_campaign(ctx, args.campaign_id)
    iso(args.as_of_from), iso(args.as_of_to)  # compared as text below
    found = []
    for s in ctx.catalog.scenarios_of(campaign_id):
        if args.region and args.region.casefold() not in {p.casefold() for p in places(s)}:
            continue
        if args.as_of_from and s.as_of < args.as_of_from or args.as_of_to and s.as_of > args.as_of_to:
            continue
        if args.objective and s.objective != args.objective:
            continue
        if args.has_completed_ab_test is not None and _tested(ctx, s, args.region) != args.has_completed_ab_test:
            continue
        found.append(s)
    found.sort(key=lambda s: (s.as_of, id_number(s.scenario_id)), reverse=True)
    rows = [{"case_id": s.scenario_id, "as_of": s.as_of, "deadline": s.deadline, "budget": money(s.budget_cents),
             "goal": s.objective.replace("_", " "), "limit_pct": s.limit_pct, "places": list(places(s)),
             "completed_test": bool(s.comparison_ids), "question": short(s.question, 100)}
            for s in found[:args.limit or 10]]
    ctx.read([{"returned_ids": [s.scenario_id for s in found]}])
    fact = ctx.ledger.add(f"{brand_of(ctx, campaign_id)} decision snapshots matching", len(found), "count",
                          sources=[s.scenario_id for s in found[:20]])
    cite(ctx, [s.scenario_id for s in found[:20]])
    result = ToolResult(facts=[fact], rows=rows)
    settle(ctx, campaign_id=campaign_id, region=args.region)
    if len(found) == 1:
        ctx.established_cases.add(found[0].scenario_id)
        settle(ctx, case_id=found[0].scenario_id)
        ctx.note_understood(case_label(found[0]))
    elif found:
        result.options = case_options(found)
        result.notes.append("If the question needs one decision, ask which with ask_user.")
    else:
        newest = max(ctx.catalog.scenarios_of(campaign_id), key=lambda s: s.as_of)
        result.notes.append(f"Nothing matches. The newest decision is dated {day(newest.as_of)}; places: "
                            f"{join(places(newest))}.")
    return result
