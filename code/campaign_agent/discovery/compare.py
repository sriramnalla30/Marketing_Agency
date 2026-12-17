"""Read-only comparison of the ads of one decision, from the evidence visible at its cutoff.

The numbers are the planner's own: the dossier is built and stripped as for a run, and the metric engine does the
arithmetic. Nothing is booked, drafted or decided here.
"""
from __future__ import annotations

from ..application.contracts import Citation, ComparisonRow
from ..data.dossier import build_dossier, strip_audit
from ..data.store import DATE_COLUMNS
from ..metrics.engine import compute, result_of
from ..format import ad_label, cents, day, metric_words, money

KINDS = {"case": "request", "campaign": "brief"}


def comparison_rows(view, scenario_id: str, regions=(), ad_ids=()) -> tuple[tuple[ComparisonRow, ...],
                                                                          tuple[Citation, ...]]:
    """One row per ad and placement, ineligible placements included and labelled. `view` is the store, or a wrapper
    of it whose request() carries the user's changed cutoff or limit."""
    dossier = strip_audit(build_dossier(view, scenario_id))
    request, as_of = dossier["request"], dossier["as_of"]
    scopes = {s["scope_id"]: s for s in dossier["scopes"]}
    formats = {a["ad_id"]: a["media_type"] or "text" for a in dossier["ads"]}
    wanted = {region.casefold() for region in regions}
    rows, extra = [], []
    for candidate in compute(dossier).candidates:
        scope = scopes[candidate.scope_id]
        region = scope["region"] or scope["country"] or scope["scope_id"]
        if (wanted and region.casefold() not in wanted) or (ad_ids and candidate.ad_id not in ad_ids):
            continue
        rows.append(_row(dossier, candidate, region, formats[candidate.ad_id]))
        extra += [t["comparison_id"] for t in dossier["ab_tests"]
                  if {a["delivery_id"] for a in t["arms"]} & set(candidate.result.delivery_ids)]
    sources = [s for row in rows for s in row.sources] + extra
    return tuple(rows), cite(view, sources, as_of, scenario=f"Evidence as of {day(as_of)}, {request['objective']}"
                             .replace("_", " "))


def _row(dossier: dict, candidate, region: str, format: str) -> ComparisonRow:
    request, result = dossier["request"], candidate.result
    deliveries = [d for d in dossier["deliveries"] if d["delivery_id"] in result.delivery_ids]
    cost = result_of(deliveries, {**request, "objective": "cost_per_outcome"}, None).primary.value
    rate, limit = result.secondary, candidate.ad_limit
    caps = [c for c in (candidate.scope_cap_usd, limit["max_spend_usd"] if limit else None) if c is not None]
    status = result.primary.status if result.outcomes is None else "partial" if result.provisional else "confirmed"
    return ComparisonRow(
        key=f"{candidate.ad_id}:{candidate.scope_id}", ad_id=candidate.ad_id,
        ad_label=ad_label(candidate.ad_id, format), format=format, scope_id=candidate.scope_id, region=region,
        spend_cents=cents(result.spend_usd), outcomes=result.outcomes, cost_per_outcome_cents=cents(cost),
        outcome_status=status, rate_pct=rate.value, rate_numerator=rate.numerator, rate_denominator=rate.denominator,
        rate_status=rate.status, rate_name=metric_words(rate.name), limit_pct=rate.limit, operator=rate.operator,
        meets_limit=rate.meets_limit, eligible=candidate.eligible, cap_cents=cents(min(caps)) if caps else None,
        blocked=tuple(_reason(code, candidate) for code in candidate.blocked_reasons),
        sources=tuple(dict.fromkeys([
            *result.delivery_ids, *result.outcome_report_ids, *result.secondary_report_ids, candidate.scope_id,
            *([limit["limit_id"]] if limit else []),
        ])),
    )


def _reason(code: str, candidate) -> str:
    rate = candidate.result.secondary
    name = metric_words(rate.name)
    if code == "secondary_fails":
        side = "above the" if rate.operator == "<=" else "below the"
        word = "ceiling" if rate.operator == "<=" else "floor"
        return f"The {name} is {rate.value:g}%, {side} {rate.limit:g}% {word}."
    if code == "secondary_pending":
        expected = f" It is expected {day(rate.settles_on)}." if rate.settles_on else ""
        return f"The {name} is still pending.{expected}"
    return {
        "ineligible_scope": "This placement is not eligible for booking.",
        "zero_scope_cap": "This placement's spending cap is $0.",
        "zero_ad_limit": "A limit on this ad allows no further spend here.",
        "zero_capacity": "No capacity remains for this ad here.",
        "primary_pending": "The outcome count is still pending.",
        "primary_unavailable": "The primary result cannot be worked out from the records visible at the cutoff.",
        "secondary_unavailable": f"The {name} is not reported at the cutoff.",
    }[code]


def cite(view, source_ids, as_of: str, scenario: str | None = None) -> tuple[Citation, ...]:
    """A citation for each record that existed at `as_of`; anything later or unknown is left out."""
    found = []
    for source_id in dict.fromkeys(source_ids):
        if not view.visible_at(source_id, as_of):
            continue
        prefix = source_id.split("/")[0].rsplit("_", 1)[0]
        record = view.lookup(source_id)
        column = DATE_COLUMNS.get(prefix)
        found.append(Citation(
            id=source_id, kind=KINDS.get(prefix, prefix), scenario=scenario,
            visible_on=record[column] if column else record.get("as_of"), excerpt=_excerpt(prefix, record),
        ))
    return tuple(found)


def _excerpt(prefix: str, r: dict) -> str:
    """Counts, dates and caps of one record in plain words."""
    if prefix == "delivery":
        spend = "spend not recorded" if r["spend_usd"] is None else f"{money(cents(r['spend_usd']))} spent"
        shown = "" if r["impressions"] is None else f", {r['impressions']:,} impressions"
        return f"{r['ad_id']} ran in {r['scope_id']} on {day(r['delivery_date'])}: {spend}{shown}."
    if prefix == "outcome-report":
        counted = "not counted yet" if r["count"] is None else f"{r['count']:,}"
        return (f"{metric_words(r['event']).capitalize()}: {counted} for {r['delivery_id']}, "
                f"reported {day(r['reported_on'])}.{_expected(r, r['count'])}")
    if prefix == "secondary-report":
        if r["numerator"] is None:
            cohort = f" (cohort of {r['denominator']:,})" if r["denominator"] is not None else ""
            counted = f"pending{cohort}"
        else:
            total = "an unstated total" if r["denominator"] is None else f"{r['denominator']:,}"
            counted = f"{r['numerator']:,} of {total}"
        return (f"{metric_words(r['metric']).capitalize()}: {counted} for {r['delivery_id']}, "
                f"reported {day(r['reported_on'])}.{_expected(r, r['numerator'])}")
    if prefix == "ad-limit":
        cap = "no spending cap stated" if r["max_spend_usd"] is None \
            else f"up to {money(cents(r['max_spend_usd']))} of further spend"
        capacity = "" if r["remaining_capacity"] is None else f", capacity for {r['remaining_capacity']:,} more"
        return (f"{r['ad_id']} in {r['scope_id']}: {cap}{capacity}; effective {day(r['effective_on'])}, "
                f"reported {day(r['reported_on'])}.")
    if prefix == "ab-test":
        ran = [a["delivery_id"] for a in r["arms"]] if "arms" in r else r["delivery_ids"]
        return f"A/B test comparing {', '.join(ran)}, reported {day(r['reported_on'])}."
    if prefix == "video-segment":
        return (f"Seconds {r['segment_start_ms'] / 1000:g} to {r['segment_end_ms'] / 1000:g} of {r['delivery_id']}: "
                f"{r['playbacks_at_start']:,} playbacks at the start, {r['playbacks_at_end']:,} at the end, "
                f"{r['cta_clicks']:,} button clicks.")
    if prefix == "scope":
        where = ", ".join(str(r[f]) for f in ("region", "platform", "device", "audience") if r.get(f))
        cap = "" if r["max_spend_usd"] is None else f", placement cap {money(cents(r['max_spend_usd']))}"
        return f"{where}: {'eligible' if r['eligible'] == 1 else 'not eligible'}{cap}."
    if prefix == "ad":
        copy = " ".join((r["ad_copy"] or "").split())
        return f"{r['brand']} ad: {copy[:120]}{'...' if len(copy) > 120 else ''}"
    if prefix == "case":
        side = "at most" if r["secondary_operator"] == "<=" else "at least"
        return (f"Request of {day(r['as_of'])}: budget {money(cents(r['budget_usd']))}, "
                f"{metric_words(r['secondary_metric'])} {side} {r['secondary_limit_pct']:g}%.")
    return r.get("title", "Record in the dataset.")


def _expected(record: dict, value) -> str:
    """A later settlement date from a visible report may be shown; its later result may not."""
    return f" Expected {day(record['settles_on'])}." if value is None and record["settles_on"] else ""


def cited(view, as_of: str, rows, plan, known: tuple) -> tuple:
    """(rows, plan, citations): citations numbered in the order of first use, and nothing pointing past them.
    `known` are the comparison's own citations."""
    used = [i for item in (plan.allocations if plan else ()) for i in item.sources]
    used += [i for row in rows for i in row.sources]
    used = list(dict.fromkeys(used))
    found = {c.id: c for c in known}
    missing = [i for i in used if i not in found]
    if missing:
        found.update({c.id: c for c in cite(view, missing, as_of, known[0].scenario if known else None)})
    citations = tuple(found[i] for i in used if i in found)

    def kept(item):
        return item.model_copy(update={"sources": tuple(i for i in item.sources if i in found)})

    if plan:
        plan = plan.model_copy(update={"allocations": tuple(map(kept, plan.allocations))})
    return tuple(map(kept, rows)), plan, citations
