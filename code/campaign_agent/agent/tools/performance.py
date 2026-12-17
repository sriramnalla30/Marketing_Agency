"""get_performance, get_ab_tests and get_video_segments. Code does all the arithmetic."""
from __future__ import annotations

from collections import Counter

from ...application.contracts import Patch
from ...data.dossier import build_dossier, strip_audit
from ...data.view import RequestView
from ...discovery.compare import comparison_rows
from ...format import ad_label, cents, day, join, metric_words, money
from ...metrics.engine import compute
from ...metrics.snapshots import choose
from ..types import ToolContext, ToolResult, iso
from .common import (ANY_DATE, ToolError, brand_of, carried, case_label, cite, dated, need_ad, need_campaign, need_case,
                     need_case_of, note_hidden, pooled_cutoff, pooled_runs, row_names, settle, short)

SEGMENTS_AS_FACTS = 12
GROUPS_AS_FACTS = 12
THIN_RUNS = 5  # a group with fewer runs that have a result is said to rest on thin evidence
UNPOOLED = {"missing_delivery": "one of its runs is not visible", "different_scopes": "its runs ran in different places",
            "different_snapshot_tiers": "its runs have results of different completeness"}


def _view(ctx: ToolContext, case_id: str, as_of: str | None, limit_pct: float | None = None):
    return RequestView(ctx.store, case_id, Patch(as_of=iso(as_of), secondary_limit_pct=limit_pct))


def _matching(ctx: ToolContext, campaign_id: str, args, among=None) -> list:
    """Decisions whose delivered ads fit the filters."""
    ads, ids = set(args.ad_ids or ()), set(args.delivery_ids or ())
    found = []
    for s in among or ctx.catalog.scenarios_of(campaign_id):
        regions = {p.scope_id: p.region.casefold() for p in s.scopes}
        if args.as_of and s.as_of > args.as_of:
            continue
        if any((not ads or ad in ads) and (not ids or delivery in ids)
               and (not args.region or regions[scope] == args.region.casefold())
               for ad, scope, delivery, _ in s.delivered):
            found.append(s)
    return found


def _current(ctx: ToolContext, campaign_id: str, args):
    """The decision this conversation is about, when it has what is asked for. An earlier evidence date does not
    change which decision that is."""
    if not ctx.state.case_id:
        return None
    same = [s for s in ctx.catalog.scenarios_of(campaign_id) if s.scenario_id == ctx.state.case_id]
    if same and _matching(ctx, campaign_id, args.model_copy(update={"as_of": None}), among=same):
        return same[0]
    return None


def _ambiguous(ctx: ToolContext, found: list, args) -> ToolResult:
    options = []
    newest = sorted(found, key=lambda s: s.as_of, reverse=True)
    for s in [s for s in newest if s.comparison_ids][:3]:
        regions = {p.scope_id: p.region for p in s.scopes}
        arms = [(ad, regions[scope]) for ad, scope, delivery, _ in s.delivered
                if delivery in _arm_deliveries(ctx, s.comparison_ids[0])]
        ran = join(dict.fromkeys(f"{ctx.catalog.ads[ad].format} {ad}" for ad, _ in arms))
        where = join(dict.fromkeys(r for _, r in arms))
        options.append({"label": f"The completed test of {day(s.as_of)} in {where}: {ran}",
                        "resolves": {"case_id": s.scenario_id, "comparison_id": s.comparison_ids[0]}})
    for s in [s for s in newest if not s.comparison_ids][:3 - len(options)]:  # no test ran, the runs still did
        regions = {p.scope_id: p.region for p in s.scopes}
        asked = [(ad, regions[scope]) for ad, scope, *_ in s.delivered if not args.ad_ids or ad in args.ad_ids]
        ran = join(dict.fromkeys(f"{ctx.catalog.ads[ad].format} {ad}" for ad, _ in asked))
        where = join(dict.fromkeys(r for _, r in asked))
        options.append({"label": f"The decision of {day(s.as_of)} in {where}: {ran} "
                                 f"({s.scenario_id.replace('_', ' ')})",
                        "resolves": {"case_id": s.scenario_id}})
    options.append({"label": f"All runs pooled across {len(found)} decision snapshots, repeat records counted once",
                    "resolves": {"pool_across_cases": True}})
    return ToolResult(error="ambiguous", options=options[:4], notes=[
        f"These ads ran in {len(found)} separate decision snapshots, which give different numbers. For which ad "
        "is best, worst or worth money with no decision named, call again with pool_across_cases true; otherwise ask "
        "which to use with ask_user."])


def _arm_deliveries(ctx: ToolContext, comparison_id: str) -> set:
    record = ctx.store.lookup(comparison_id) or {}
    return {a["delivery_id"] for a in record.get("arms", ())}


def get_performance(ctx: ToolContext, args) -> ToolResult:
    campaign_id = need_campaign(ctx, args.campaign_id)
    for ad_id in args.ad_ids or ():
        need_ad(ctx, ad_id)
    iso(args.as_of)
    if args.case_id:
        scenario = need_case_of(ctx, args.case_id, campaign_id)
    elif not args.pool_across_cases:
        scenario = _current(ctx, campaign_id, args)
        if scenario is None:
            found = _matching(ctx, campaign_id, args)
            if not found:
                return ToolResult(notes=["No delivery matches these filters, so there are no results to report."])
            if len(found) > 1:
                return _ambiguous(ctx, found, args)
            scenario = found[0]
    else:
        return _pooled(ctx, campaign_id, args)
    return _one_case(ctx, scenario, args)


def _one_case(ctx: ToolContext, scenario, args) -> ToolResult:
    case_id = scenario.scenario_id
    view = _view(ctx, case_id, carried(ctx, case_id, "as_of", args.as_of),
                 carried(ctx, case_id, "secondary_limit_pct", None))
    as_of = view.request(case_id)["as_of"]
    rows, evidence = comparison_rows(view, case_id, regions=(args.region,) if args.region else (),
                                     ad_ids=tuple(args.ad_ids or ()))
    if args.delivery_ids:
        rows = tuple(r for r in rows if set(r.sources) & set(args.delivery_ids))
    ctx.rows = list(rows)
    ctx.citations.update({c.id: c for c in evidence})
    ctx.read([{"returned_ids": [i for r in rows for i in r.sources]}])
    facts, table = [], []
    wanted = set(args.metrics or ())
    add = ctx.ledger.add
    net = _net_values(view, case_id) if scenario.objective == "net_value" else {}
    names = row_names(rows)
    for row in rows:
        name = names[row.key]
        cost = row.cost_per_outcome_cents
        status = "confirmed" if cost is not None else "pending" if row.outcome_status == "pending" else "unavailable"
        formula = f"{money(row.spend_cents)} / {row.outcomes} = {money(cost)}" \
            if cost is not None and row.spend_cents is not None else ""
        facts.append(add(f"Cost per outcome, {name}", cost, "usd_cents_per_outcome", status=status,
                         sources=row.sources, formula=formula, as_of=as_of, group="cost",
                         display="pending" if status == "pending" else ""))
        if row.outcomes is not None:
            facts.append(add(f"Outcomes, {name}", row.outcomes, "count", sources=row.sources, as_of=as_of,
                             group="outcomes"))
        if row.spend_cents is not None:
            facts.append(add(f"Spend, {name}", row.spend_cents, "usd_cents", sources=row.sources, as_of=as_of,
                             group="spend"))
        if row.limit_pct is not None:  # a cost alone does not say the ad may be funded
            facts.append(_guardrail(ctx, row, name, as_of))
        if (row.ad_id, row.scope_id) in net:
            facts.append(add(f"Net value, {name}", net[(row.ad_id, row.scope_id)], "usd_cents",
                             sources=row.sources, as_of=as_of, group="net"))
        if wanted & {"ctr", "clicks", "impressions"}:
            facts += _clicks(ctx, row, name, as_of)
        table.append({"ad_id": row.ad_id, "format": row.format, "region": row.region, "scope_id": row.scope_id,
                      "eligible": row.eligible,
                      "meets_limit": "unknown" if row.meets_limit is None else row.meets_limit,
                      "cannot_be_booked": list(row.blocked[:2])})
    facts += _cheapest(ctx, rows, names, as_of)
    facts += _waiting(ctx, rows, names, as_of)
    note_hidden(ctx, case_id, view)
    ctx.note_understood(case_label(scenario))
    settle(ctx, campaign_id=scenario.campaign_id, case_id=case_id, region=args.region, as_of=args.as_of,
           focus_ads=tuple(args.ad_ids) if args.ad_ids else None)
    notes = [f"Numbers are from the decision dated {dated(scenario, as_of)}. "
             f"Outcome: {metric_words(scenario.success_event)}."]
    if not rows:
        notes = [f"No delivery matches in the decision dated {dated(scenario, as_of)}."]
    return ToolResult(facts=facts, rows=table, notes=notes)


def _guardrail(ctx: ToolContext, row, name: str, as_of: str):
    verdict = "passes" if row.meets_limit else "fails" if row.meets_limit is False else row.rate_status
    status = "confirmed" if row.rate_pct is not None else "pending" if row.rate_status == "pending" else "unavailable"
    return ctx.ledger.add(
        f"{metric_words(row.rate_name).capitalize()} of {name}: {verdict} the {row.limit_pct:g}% limit", row.rate_pct,
        "percent", status=status, sources=row.sources, as_of=as_of, group="rate",
        display=status if row.rate_pct is None else "")


def _net_values(view, case_id: str) -> dict:
    bundle = compute(strip_audit(build_dossier(view, case_id)))
    return {(c.ad_id, c.scope_id): cents(c.result.primary.value) for c in bundle.candidates
            if c.result.primary.value is not None}


def _clicks(ctx: ToolContext, row, name: str, as_of: str) -> list:
    runs = [ctx.store.delivery(i, as_of) for i in row.sources if i.rsplit("_", 1)[0] == "delivery"]
    runs = [r for r in runs if r and r["impressions"] and r["clicks"] is not None]
    if not runs:
        return []
    clicks, shown_to = sum(r["clicks"] for r in runs), sum(r["impressions"] for r in runs)
    return [ctx.ledger.add(f"Click-through rate, {name}", round(100 * clicks / shown_to, 2), "percent",
                           sources=row.sources, formula=f"{clicks:,} / {shown_to:,} impressions", as_of=as_of,
                           group="ctr")]


def _waiting(ctx: ToolContext, rows, names: dict, as_of: str) -> list:
    """Stated by code: which bookable ads cannot be booked yet because their limit result is not in."""
    waiting = [r for r in rows if r.eligible and r.limit_pct is not None and r.rate_status == "pending"]
    if not waiting:
        return []
    return [ctx.ledger.add("Result still pending, so it cannot be booked yet", join(r.ad_id for r in waiting), "text",
                           sources=list(dict.fromkeys(i for r in waiting for i in r.sources)), as_of=as_of,
                           group="pending", display=join(names[r.key] for r in waiting))]


def _cheapest(ctx: ToolContext, rows, names: dict, as_of: str) -> list:
    """Stated by code so that no one has to compare numbers in prose. It is not a booking decision."""
    priced = [r for r in rows if r.cost_per_outcome_cents is not None]
    if len(priced) < 2:
        return []
    found = []
    passing = [r for r in priced if r.eligible and r.meets_limit and not r.blocked]
    for label, group in (("Lowest cost per outcome shown", priced),
                         ("Lowest cost per outcome among placements that can be booked and pass the limit", passing)):
        if not group:
            continue
        best = min(group, key=lambda r: (r.cost_per_outcome_cents, r.ad_id))
        found.append(ctx.ledger.add(label, best.ad_id, "text", sources=best.sources, as_of=as_of, group="best",
                                    display=f"{names[best.key]} at {money(best.cost_per_outcome_cents)}"))
    return found


def _pooled(ctx: ToolContext, campaign_id: str, args) -> ToolResult:
    cutoff = pooled_cutoff(ctx, campaign_id, args.as_of)
    group_by = next((g for g in args.group_by or () if g in ("ad", "region", "format", "case")), "ad")
    seen, repeats = pooled_runs(ctx, campaign_id, cutoff, ads=set(args.ad_ids or ()),
                                delivery_ids=set(args.delivery_ids or ()), region=args.region,
                                by_case=group_by == "case")  # grouped by decision, a run can be under several
    if not seen:
        return ToolResult(notes=["No delivery matches these filters."])
    outcomes = ctx.store.outcomes([v[0]["delivery_id"] for v in seen.values()], cutoff)
    groups: dict = {}
    for run, region, case_id, event in seen.values():
        fmt = ctx.catalog.ads[run["ad_id"]].format
        name = {"ad": ad_label(run["ad_id"], fmt), "region": region, "format": fmt, "case": case_id}[group_by]
        found = groups.setdefault(name, {"runs": 0, "spend": 0, "counted_spend": 0, "outcomes": 0, "waiting": 0,
                                         "sources": [], "cases": set()})
        found["runs"] += 1
        found["cases"].add(case_id)
        found["sources"].append(run["delivery_id"])
        spend = cents(run["spend_usd"])
        found["spend"] += spend or 0
        reports = outcomes.get((run["delivery_id"], event))
        count = choose(reports["history"]).chosen["count"] if reports else None
        if count is None or spend is None:
            found["waiting"] += 1
        else:
            found["counted_spend"] += spend
            found["outcomes"] += count
    result = _pooled_facts(ctx, campaign_id, groups, seen, repeats, cutoff, group_by)
    if group_by == "case":
        result.notes.append("Each decision is shown with its own runs, so one run can appear under several of them; do "
                            "not add the decisions together.")
    settle(ctx, campaign_id=campaign_id, region=args.region, focus_ads=tuple(args.ad_ids) if args.ad_ids else None)
    return result


def _pooled_facts(ctx, campaign_id: str, groups: dict, seen: dict, repeats: int, cutoff: str,
                  group_by: str) -> ToolResult:
    cases = {v[2] for v in seen.values()}
    scope = f"pooled across {len(cases)} snapshots"
    add, facts, rows = ctx.ledger.add, [], []
    ordered = sorted(groups.items(), key=lambda g: (g[1]["counted_spend"] / g[1]["outcomes"])
                     if g[1]["outcomes"] else float("inf"))
    for name, g in ordered:
        rows.append({"group": name, "runs": g["runs"], "runs_without_a_result": g["waiting"],
                     "snapshots": len(g["cases"])})
    for name, g in ordered[:GROUPS_AS_FACTS]:
        cost = round(g["counted_spend"] / g["outcomes"]) if g["outcomes"] else None
        counted, sources = g["runs"] - g["waiting"], g["sources"][:20]
        facts.append(add(f"Cost per outcome, {name}, {scope}", cost, "usd_cents_per_outcome",
                         status="confirmed" if cost is not None else "unavailable", sources=sources, group="cost",
                         formula=f"{money(g['counted_spend'])} / {g['outcomes']} = {money(cost)}" if cost else ""))
        facts.append(add(f"Outcomes, {name}, {scope}", g["outcomes"] if counted else None, "count", sources=sources,
                         status="confirmed" if counted else "unavailable", group="outcomes",
                         display="" if counted else "no settled result"))
        facts.append(add(f"Runs counted, {name}, {scope}", counted, "count", sources=sources, group="runs"))
        facts.append(add(f"Spend on all runs, {name}, {scope}", g["spend"], "usd_cents", sources=sources,
                         group="spend"))
    facts += _ends(ctx, ordered, "ads" if group_by == "ad" else "groups")
    facts.append(add("Decision snapshots pooled", len(cases), "count"))
    facts.append(add("Repeat records counted once", repeats, "count"))
    cite(ctx, [s for g in groups.values() for s in g["sources"][:6]], cutoff)
    ctx.read([{"returned_ids": [v[0]["delivery_id"] for v in seen.values()]}])
    ctx.note_rule(f"Pooled across {len(cases)} decision snapshots; {repeats} repeat records counted once "
                  "(same ad, date, spend, impressions and clicks).")
    ctx.note_rule("Runs without a settled result are left out of the cost per outcome, not counted as zero.")
    ctx.note_understood(f"All {brand_of(ctx, campaign_id)} history, {scope}")
    notes = ["Pooled history is not a controlled comparison: say it is pooled and make no causal claim.",
             "Pooled cost does not prove an ad useless: say which costs most and on how many runs."]
    if len(ordered) > GROUPS_AS_FACTS:
        notes.append(f"Figures are given for the {GROUPS_AS_FACTS} with the lowest cost per outcome.")
    return ToolResult(facts=facts, rows=rows, notes=notes)


def _ends(ctx: ToolContext, ordered: list, what: str) -> list:
    """Stated by code so that no one has to compare numbers in prose: the cheapest and costliest of the pooled groups,
    with and without the thin ones, and which are thin. `ordered`: (name, group), cheapest first."""
    priced = [(name, g, round(g["counted_spend"] / g["outcomes"]), g["runs"] - g["waiting"])
              for name, g in ordered if g["outcomes"]]
    solid = [p for p in priced if p[3] >= THIN_RUNS]
    among = f" among {what} with {THIN_RUNS} or more runs"
    picks = [("Lowest pooled cost per outcome", priced[:1]), (f"Lowest pooled cost per outcome{among}", solid[:1]),
             (f"Highest pooled cost per outcome{among}", solid[1:][-1:]),
             ("Highest pooled cost per outcome", priced[1:][-1:])]
    facts = [ctx.ledger.add(label, name, "text", sources=g["sources"][:20], group="best",
                            display=f"{name} at {money(cost)} on {runs} {'run' if runs == 1 else 'runs'}")
             for label, found in picks for name, g, cost, runs in found] if len(priced) > 1 else []
    thin = [(name, g) for name, g in ordered if g["runs"] - g["waiting"] < THIN_RUNS]
    if thin:
        facts.append(ctx.ledger.add(f"Thin evidence, fewer than {THIN_RUNS} runs with a result",
                                    join(name for name, _ in thin), "text",
                                    sources=[s for _, g in thin for s in g["sources"][:3]][:20], group="thin"))
    return facts


def _test(ctx: ToolContext, comparison_id: str, scenario, as_of: str | None):
    """(dossier, test, arms) as visible in one decision, or None. An arm that ran as several deliveries is one result,
    pooled by the engine."""
    view = _view(ctx, scenario.scenario_id, as_of)
    dossier = strip_audit(build_dossier(view, scenario.scenario_id))
    test = next((t for t in dossier["ab_tests"] if t["comparison_id"] == comparison_id), None)
    if test is None:
        return None
    runs = {d["delivery_id"]: d for d in dossier["deliveries"]}
    bundle = compute({**dossier, "request": {**dossier["request"], "objective": "cost_per_outcome"}})
    regions = {p.scope_id: p.region for p in scenario.scopes}
    arms = []
    for arm in bundle.arms:
        found = [runs[i] for i in arm.delivery_ids if i in runs]
        if arm.comparison_id == comparison_id and found:
            arms.append({"arm_id": arm.arm_id, "ad_id": found[0]["ad_id"],
                         "region": regions.get(found[0]["scope_id"], ""),
                         "delivery_ids": [d["delivery_id"] for d in found], "result": arm.result,
                         "blocked": arm.pooling_blocked_reason, "changed_element": arm.changed_element,
                         "held_fixed": arm.held_fixed})
    return dossier, test, arms


def get_ab_tests(ctx: ToolContext, args) -> ToolResult:
    campaign_id = need_campaign(ctx, args.campaign_id)
    iso(args.as_of)
    scenarios = [need_case_of(ctx, args.case_id, campaign_id)] if args.case_id \
        else ctx.catalog.scenarios_of(campaign_id)
    set_earlier = ctx.state.as_of if ctx.state.campaign_id == campaign_id else None
    tests: dict = {}
    for s in scenarios:
        for comparison_id in s.comparison_ids:
            tests.setdefault(comparison_id, []).append(s)
    kept = []
    for comparison_id, found in sorted(tests.items()):
        scenario = next((s for s in found if s.scenario_id in ctx.established_cases), found[-1])
        read = _test(ctx, comparison_id, scenario, args.as_of or set_earlier)
        if read is None:
            continue
        dossier, test, arms = read
        if args.region and args.region.casefold() not in {a["region"].casefold() for a in arms}:
            continue
        complete = arms and all(a["result"] and a["result"].outcomes is not None for a in arms)
        if (args.status or "completed") == "completed" and not complete:
            continue
        kept.append((comparison_id, scenario, dossier, test, arms))
    facts, rows, options = [], [], []
    for comparison_id, scenario, dossier, test, arms in kept[:4]:
        facts += _test_facts(ctx, comparison_id, scenario, test, arms, rows)
        ran = join(dict.fromkeys(f"{ctx.catalog.ads[a['ad_id']].format} {a['ad_id']}" for a in arms))
        where = join(dict.fromkeys(a["region"] for a in arms))
        options.append({"label": f"Test reported {day(test['reported_on'])} in {where}: {ran}",
                        "resolves": {"case_id": scenario.scenario_id, "comparison_id": comparison_id}})
    settle(ctx, campaign_id=campaign_id, region=args.region)
    if not kept:
        return ToolResult(notes=["No A/B test matches. Without a test, no causal claim can be made."])
    result = ToolResult(facts=facts, rows=rows)
    if len(kept) == 1:
        arms = kept[0][4]
        ids = ", ".join(i for a in arms for i in a["delivery_ids"])
        result.notes.append(f"Spend and outcomes of these runs: get_performance with case_id "
                            f"{kept[0][1].scenario_id} and delivery_ids {ids}.")
        scenario = kept[0][1]
        ctx.established_cases.add(scenario.scenario_id)
        settle(ctx, case_id=scenario.scenario_id, focus_ads=tuple(dict.fromkeys(a["ad_id"] for a in kept[0][4])))
        ctx.note_understood(case_label(scenario))
    else:
        held = [c for c, scenario, *_ in kept if scenario.scenario_id == ctx.state.case_id]
        if held:  # the user already settled on a decision: its test is the one meant
            result.notes.append(f"{len(kept)} tests match, and this conversation is about decision {ctx.state.case_id}, "
                                f"whose test is {join(held)}. Answer for it unless the user names another or asks for "
                                "all of them.")
        else:
            result.options = options[:4]
            result.notes.append(f"{len(kept)} tests match. If the question means one of them, ask which with ask_user.")
    return result


def _test_facts(ctx: ToolContext, comparison_id: str, scenario, test: dict, arms: list, rows: list) -> list:
    add = ctx.ledger.add
    changed = next((a["changed_element"] for a in arms if a["changed_element"]), None)
    held = next((a["held_fixed"] for a in arms if a["held_fixed"]), None)
    facts = [add(f"A/B test {comparison_id}, reported", test["reported_on"], "date", sources=[comparison_id],
                 group="test")]
    if changed:
        facts.append(add(f"What {comparison_id} changed", short(changed, 240), sources=[comparison_id], group="test"))
    if held:
        facts.append(add(f"What {comparison_id} held fixed", short(held, 200), sources=[comparison_id], group="test"))
    for arm in arms:
        result, ids = arm["result"], arm["delivery_ids"]
        ad = ctx.catalog.ads[arm["ad_id"]]
        who = f"{ad_label(ad.ad_id, ad.format)} in {arm['region']} ({comparison_id})"
        cost, status, formula, sources = None, "unavailable", "", [*ids, comparison_id]
        if result is None:
            who += f", not pooled because {UNPOOLED.get(arm['blocked'], 'its runs do not match')}"
        else:
            sources = [*ids, *result.outcome_report_ids, comparison_id]
            cost = cents(result.primary.value)
            status = "confirmed" if cost is not None else \
                "pending" if result.primary.status == "pending" else "unavailable"
        if cost is not None:
            formula = f"{money(cents(result.spend_usd))} / {result.outcomes} = {money(cost)}" \
                + (f", its {len(ids)} runs together" if len(ids) > 1 else "")
        facts.append(add(f"Cost per outcome, {who}", cost, "usd_cents_per_outcome", status=status, sources=sources,
                         formula=formula, as_of=scenario.as_of, group="cost",
                         display="pending" if status == "pending" else ""))
        rows.append({"comparison_id": comparison_id, "arm": arm["arm_id"], "ad_id": ad.ad_id, "format": ad.format,
                     "region": arm["region"], "delivery_id": ", ".join(ids), "case_id": scenario.scenario_id})
        cite(ctx, sources, scenario.as_of)
        ctx.read([{"returned_ids": sources}])
    return facts


def get_video_segments(ctx: ToolContext, args) -> ToolResult:
    iso(args.as_of)
    if args.ad_id:
        need_ad(ctx, args.ad_id)
    case_id = args.case_id or (None if args.ad_id or args.delivery_id else ctx.state.case_id)
    cutoff, runs = args.as_of or ANY_DATE, {}
    if not case_id:  # no decision named: the conversation's own date still applies to its client's records
        cutoff = args.as_of or _cutoff(ctx, args.ad_id)
    if args.delivery_id:
        run = ctx.store.delivery(args.delivery_id, cutoff)
        if run is None:
            raise ToolError(f"there is no delivery {args.delivery_id!r} at that date")
        runs[args.delivery_id] = run["ad_id"]
    elif case_id:
        scenario = need_case(ctx, case_id)
        cutoff = carried(ctx, case_id, "as_of", args.as_of) or scenario.as_of
        runs = {d: ad for ad, _, d, _ in scenario.delivered if args.ad_id in (None, ad)}
        ctx.note_understood(case_label(scenario))
        settle(ctx, campaign_id=scenario.campaign_id, case_id=case_id)
    elif args.ad_id:
        ad = ctx.catalog.ads[args.ad_id]
        runs = {d: a for s in ctx.catalog.scenarios_of(ad.campaign_id) for a, _, d, _ in s.delivered if a == ad.ad_id}
    else:
        raise ToolError("give an ad_id, a delivery_id or a case_id")
    segments = ctx.store.video_segments(list(runs), cutoff)
    if not segments:
        return ToolResult(notes=["No per-segment playback data exists for this."])
    return _segment_facts(ctx, segments, runs, cutoff)


def _cutoff(ctx: ToolContext, ad_id: str | None) -> str:
    state = ctx.state
    if not state.campaign_id or (ad_id and ctx.catalog.ads[ad_id].campaign_id != state.campaign_id):
        return ANY_DATE
    scenario = ctx.catalog.scenarios.get(state.case_id) if state.case_id else None
    return state.as_of or (scenario.as_of if scenario else ANY_DATE)


def _window(start: int, end: int) -> str:
    return f"{start / 1000:g}s to {end / 1000:g}s"


def _segment_facts(ctx: ToolContext, segments: list, runs: dict, cutoff: str) -> ToolResult:
    add, facts, rows, priced = ctx.ledger.add, [], [], []
    for seg in segments:
        starts, clicks = seg["playbacks_at_start"], seg["cta_clicks"]
        per_100 = round(100 * clicks / starts, 2) if starts else None
        ad_id = runs[seg["delivery_id"]]
        window = _window(seg["segment_start_ms"], seg["segment_end_ms"])
        rows.append({"segment": seg["segment_report_id"], "ad_id": ad_id, "delivery_id": seg["delivery_id"],
                     "window": window, "start_ms": seg["segment_start_ms"], "end_ms": seg["segment_end_ms"],
                     "playbacks": starts, "clicks": clicks, "per_100": per_100})
        if per_100 is not None:
            priced.append((per_100, seg, ad_id, window))
    sources = [s["segment_report_id"] for s in segments]
    shared = Counter(ad for ad, _ in {(runs[s["delivery_id"]], s["delivery_id"]) for s in segments})
    for per_100, seg, ad_id, window in priced[:SEGMENTS_AS_FACTS]:
        who = f"{ad_id} ({seg['delivery_id']})" if shared[ad_id] > 1 else ad_id  # two runs of one video differ
        facts.append(add(f"Button clicks per 100 playbacks, {who} from {window}", per_100, "per_100",
                         sources=[seg["segment_report_id"]], group="segment",
                         formula=f"{seg['cta_clicks']} clicks / {seg['playbacks_at_start']:,} playbacks"))
    if len(priced) > 1:
        opening = min(priced, key=lambda p: (p[1]["segment_start_ms"], -p[0]))
        best = max(priced, key=lambda p: p[0])
        for label, (per_100, seg, ad_id, window) in (("Opening stretch", opening), ("Highest click rate", best)):
            facts.append(add(f"{label} of {ad_id}", f"{seg['segment_start_ms']}-{seg['segment_end_ms']} ms", "text",
                             sources=[seg["segment_report_id"]], group="window",
                             display=f"{window}, {per_100:g} per 100 ({seg['segment_report_id']})"))
    cite(ctx, sources[:24], cutoff)
    ctx.read([{"returned_ids": [*sources, *runs]}])
    ctx.note_rule("Segment rates describe what was watched. Moving a segment is an idea to test, not a known gain.")
    return ToolResult(facts=facts, rows=rows)
