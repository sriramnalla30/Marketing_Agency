"""check_guardrail and get_limits: whether a placement may be funded, and up to how much."""
from __future__ import annotations

from ...application.contracts import Patch
from ...data.store import id_number
from ...data.view import RequestView
from ...discovery.compare import comparison_rows
from ...format import ad_label, cents, day, join, metric_words, money
from ...metrics.snapshots import choose
from ..types import ToolContext, ToolResult, iso
from .common import (ToolError, brand_of, carried, cite, dated, gate, need_ad, need_campaign, need_case, need_case_of,
                     note_hidden, pooled_cutoff, pooled_runs, row_names, settle, short)

PENDING_RULE = "A pending guardrail neither passes nor fails; it is never read as zero."


def check_guardrail(ctx: ToolContext, args) -> ToolResult:
    if args.pool_across_cases:
        return _pooled(ctx, args)
    if not args.case_id:
        raise ToolError("give a case_id, or a campaign_id with pool_across_cases true")
    if args.campaign_id:
        need_case_of(ctx, args.case_id, args.campaign_id)
    refused = gate(ctx, args.case_id)
    if refused:
        return refused
    for ad_id in args.ad_ids or ():
        need_ad(ctx, ad_id)
    scenario = need_case(ctx, args.case_id)
    limit_pct = carried(ctx, args.case_id, "secondary_limit_pct", args.limit_pct)
    cutoff = iso(carried(ctx, args.case_id, "as_of", args.as_of))
    view = RequestView(ctx.store, args.case_id, Patch(as_of=cutoff, secondary_limit_pct=limit_pct))
    request = view.request(args.case_id)
    as_of = request["as_of"]
    deadline = iso(carried(ctx, args.case_id, "deadline", None)) or request["decision_deadline"]
    operator = request["secondary_operator"]  # which side of the limit passes is the data's rule, not the model's
    limit = request["secondary_limit_pct"]
    metric = metric_words(request["secondary_metric"])
    # Every ad of the place is checked, the ones asked about first: why one is refused is clearer beside what passes.
    rows, evidence = comparison_rows(view, args.case_id, regions=(args.region,) if args.region else ())
    asked = set(args.ad_ids or ())
    rows = tuple(sorted(rows, key=lambda r: r.ad_id not in asked))
    ctx.rows = list(rows)
    ctx.citations.update({c.id: c for c in evidence})
    ctx.read([{"returned_ids": [i for r in rows for i in r.sources]}])
    side = "at most" if operator == "<=" else "at least"
    add = ctx.ledger.add
    hypothetical = limit_pct is not None and limit_pct != scenario.limit_pct
    facts = [add(f"Limit on the {metric}: {side}{' (your what-if)' if hypothetical else ''}", limit, "percent",
                 status="hypothetical" if hypothetical else "confirmed", sources=[args.case_id], group="limit")]
    if deadline:
        facts.append(add("Decision deadline", deadline, "date", sources=[args.case_id], group="deadline"))
    table = []
    reports = ctx.store.secondaries([i for r in rows for i in r.sources if i.rsplit("_", 1)[0] == "delivery"], as_of)
    names = row_names(rows)
    for row in rows:
        name = names[row.key]
        own = [i for i in row.sources if i.rsplit("_", 1)[0] in ("secondary-report", "delivery")]
        meets = None if row.rate_pct is None else row.rate_pct <= limit if operator == "<=" else row.rate_pct >= limit
        verdict = "passes" if meets else "fails" if meets is False else row.rate_status
        formula = f"{row.rate_numerator} / {row.rate_denominator} = {row.rate_pct:g}%" \
            if row.rate_pct is not None and row.rate_numerator is not None else ""
        status = "confirmed" if row.rate_pct is not None else \
            "pending" if row.rate_status == "pending" else "unavailable"
        facts.append(add(f"{metric.capitalize()} of {name}: {verdict}", row.rate_pct, "percent", status=status,
                         sources=own, formula=formula, as_of=as_of, group="rate",
                         display=status if row.rate_pct is None else ""))
        if row.rate_pct is None:
            facts += _expected(ctx, reports, row, request["secondary_metric"], name, own)
        table.append({"ad_id": row.ad_id, "format": row.format, "region": row.region, "scope_id": row.scope_id,
                      "guardrail": verdict, "eligible": row.eligible, "other_blocks": list(row.blocked[:2])})
    cite(ctx, [args.case_id], as_of, view)
    note_hidden(ctx, args.case_id, view)
    ctx.note_rule(PENDING_RULE)
    settle(ctx, campaign_id=scenario.campaign_id, case_id=args.case_id, region=args.region, as_of=args.as_of,
           secondary_limit_pct=args.limit_pct)
    notes = [f"Guardrail as of {day(as_of)}. Fund only what passes."]
    if asked and any(r.ad_id not in asked for r in rows):
        notes.append(f"Asked about: {', '.join(sorted(asked))}. The other ads are listed to compare with.")
    if not rows:
        notes = [f"No delivery matches in the decision dated {dated(scenario, as_of)}."]
    return ToolResult(facts=facts, rows=table, notes=notes)


def _pooled(ctx: ToolContext, args) -> ToolResult:
    """Each ad's rate over every run on record, against the strictest limit any decision set. It describes the history;
    it does not clear an ad for booking, which is checked for one decision."""
    case = need_case(ctx, args.case_id) if args.case_id else None
    campaign_id = need_campaign(ctx, args.campaign_id or (case.campaign_id if case else ctx.state.campaign_id))
    for ad_id in args.ad_ids or ():
        need_ad(ctx, ad_id)
    cutoff = pooled_cutoff(ctx, campaign_id, iso(args.as_of))
    scenarios = sorted(ctx.catalog.scenarios_of(campaign_id), key=lambda s: (s.as_of, id_number(s.scenario_id)))
    requests = [ctx.store.request(s.scenario_id) for s in scenarios if s.as_of <= cutoff] \
        or [ctx.store.request(s.scenario_id) for s in scenarios]
    metric, operator = requests[-1]["secondary_metric"], requests[-1]["secondary_operator"]
    recorded: dict = {}  # limit -> the decisions that set it
    for r in requests:
        if (r["secondary_metric"], r["secondary_operator"]) == (metric, operator):
            recorded.setdefault(r["secondary_limit_pct"], []).append(r["case_id"])
    ordered = sorted(recorded, reverse=operator != "<=")
    strictest, loosest = ordered[0], ordered[-1]
    limit = strictest if args.limit_pct is None else args.limit_pct
    seen, _ = pooled_runs(ctx, campaign_id, cutoff, region=args.region)
    if not seen:
        return ToolResult(notes=["No delivery matches these filters."])

    reports = ctx.store.secondaries([run["delivery_id"] for run, *_ in seen.values()], cutoff)
    ads: dict = {}
    for run, *_ in seen.values():
        g = ads.setdefault(run["ad_id"], {"num": 0, "den": 0, "settled": 0, "pending": 0, "missing": 0, "sources": []})
        found = reports.get((run["delivery_id"], metric))
        row = choose(found["history"]).chosen if found else None
        g["sources"].append(row["report_id"] if row else run["delivery_id"])
        if row and row["numerator"] is None:
            g["pending"] += 1
        elif row and row["denominator"]:
            g["num"], g["den"] = g["num"] + row["numerator"], g["den"] + row["denominator"]
            g["settled"] += 1
        else:
            g["missing"] += 1

    words = metric_words(metric)
    side = "at most" if operator == "<=" else "at least"
    cases = {case_id for _, _, case_id, _ in seen.values()}
    scope = f"pooled across {len(cases)} snapshots"
    add = ctx.ledger.add
    if args.limit_pct is None:
        facts = [add(f"Strictest limit on the {words} recorded by any decision: {side}", strictest, "percent",
                     sources=recorded[strictest][-5:], group="limit")]
        if loosest != strictest:
            facts.append(add(f"Loosest limit on the {words} recorded by any decision: {side}", loosest, "percent",
                             sources=recorded[loosest][-5:], group="limit"))
    else:
        facts = [add(f"Limit on the {words}: {side} (your what-if)", limit, "percent", status="hypothetical",
                     group="limit")]
    table, failing = [], []
    asked = set(args.ad_ids or ())
    for ad_id, g in sorted(ads.items(), key=lambda a: (a[0] not in asked, id_number(a[0]))):
        name = ad_label(ad_id, ctx.catalog.ads[ad_id].format) + (f" in {args.region}" if args.region else "")
        rate = 100 * g["num"] / g["den"] if g["den"] else None
        meets = None if rate is None else rate <= limit if operator == "<=" else rate >= limit
        status = "confirmed" if rate is not None else "pending" if g["pending"] else "unavailable"
        verdict = "passes" if meets else "fails" if meets is False else status
        if meets is False:
            failing.append(name)
        facts.append(add(f"{words.capitalize()} of {name}, {scope}: {verdict}",
                         None if rate is None else round(rate, 2), "percent", status=status, sources=g["sources"][:20],
                         formula="" if rate is None else f"{g['num']} / {g['den']} = {round(rate, 2):g}%",
                         group="rate", display=status if rate is None else ""))
        if g["pending"]:
            facts.append(add(f"Runs whose {words} is still pending, {name}", g["pending"], "count",
                             sources=g["sources"][:20], group="pending_runs"))
        table.append({"ad_id": ad_id, "guardrail": verdict, "runs_with_a_result": g["settled"],
                      "runs_pending": g["pending"], "runs_without_a_report": g["missing"]})
    facts.append(add(f"Ads over the {limit:g}% limit on their settled runs", join(failing) or "none", "text",
                     group="over_limit"))
    cite(ctx, [s for g in ads.values() for s in g["sources"][:6]], cutoff)
    ctx.read([{"returned_ids": [run["delivery_id"] for run, *_ in seen.values()]}])
    ctx.note_rule(PENDING_RULE)
    ctx.note_understood(f"All {brand_of(ctx, campaign_id)} history, {scope}")
    settle(ctx, campaign_id=campaign_id, region=args.region)
    return ToolResult(facts=facts, rows=table, notes=[
        "Pooled rates cover the runs with a settled result only. This describes the history; whether an ad may be "
        "booked is checked for one decision."])


def _expected(ctx: ToolContext, reports: dict, row, metric: str, name: str, sources: list) -> list:
    """When a pending result is due, from the visible report."""
    for delivery_id in row.sources:
        found = reports.get((delivery_id, metric))
        if found and found["latest"]["numerator"] is None and found["latest"]["settles_on"]:
            return [ctx.ledger.add(f"Result for {name} expected on", found["latest"]["settles_on"], "date",
                                   sources=[found["latest"]["report_id"], *sources], group="expected")]
    return []


def get_limits(ctx: ToolContext, args) -> ToolResult:
    scenario = need_case(ctx, args.case_id)
    request = ctx.store.request(args.case_id)
    as_of = iso(carried(ctx, args.case_id, "as_of", args.as_of)) or request["as_of"]
    deadline = iso(carried(ctx, args.case_id, "deadline", args.deadline)) or request["decision_deadline"] or as_of
    trace: list = []
    scopes = ctx.store.scopes_for_case(args.case_id, trace)
    scope_ids = [s["scope_id"] for s in scopes]
    current = ctx.store.ad_limits(scope_ids, as_of, trace)
    upcoming = ctx.store.upcoming_limits(scope_ids, as_of, trace)
    ctx.read(trace)
    regions = {p.scope_id: p.region for p in scenario.scopes}
    add, facts, rows = ctx.ledger.add, [], []
    for s in scopes:
        if s["max_spend_usd"] is not None:
            facts.append(add(f"Placement cap, {regions[s['scope_id']]} ({s['scope_id']})", cents(s["max_spend_usd"]),
                             "usd_cents", sources=[s["scope_id"]], group="scope_cap"))
    pairs = [(group["current"], "in force") for group in current.values()]
    pairs += [(r, "takes effect before the deadline" if r["effective_on"] <= deadline
               else "takes effect after the deadline, so it does not bind this decision") for r in upcoming]
    for record, state in pairs:
        where = f"{record['ad_id']} in {regions.get(record['scope_id'], record['scope_id'])}"
        cap = record["max_spend_usd"]
        facts.append(add(f"Limit on {where} from {day(record['effective_on'])}: {state}", cents(cap), "usd_cents",
                         sources=[record["limit_id"]], group="ad_limit",
                         display="" if cap is not None else "no spending cap stated"))
        rows.append({"limit_id": record["limit_id"], "ad_id": record["ad_id"], "scope_id": record["scope_id"],
                     "state": state, "max_spend": None if cap is None else money(cents(cap)),
                     "remaining_capacity": record["remaining_capacity"], "note": short(record["reason"], 400)})
    cite(ctx, [f["limit_id"] for f in rows], as_of)
    cite(ctx, scope_ids, as_of)
    ctx.note_rule("A $0 cap is a real cap. A limit applies only once it has taken effect.")
    settle(ctx, campaign_id=scenario.campaign_id, case_id=args.case_id, as_of=args.as_of, deadline=args.deadline)
    notes = [] if facts else ["No spending limit is recorded for this decision."]
    return ToolResult(facts=facts, rows=rows, notes=notes)
