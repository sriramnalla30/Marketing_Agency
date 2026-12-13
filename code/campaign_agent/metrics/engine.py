"""Turns a dossier into the numbers a plan can rest on. No model is involved and nothing is decided here."""
from __future__ import annotations

from dataclasses import asdict
from datetime import date, timedelta

from ..data.store import id_number
from . import limits, projection, snapshots
from .types import Arm, Candidate, MetricBundle, Overrides, Primary, Result, Secondary, Segment

OBJECTIVES = ("cost_per_outcome", "net_value", "max_confirmed_outcomes")
OPERATORS = ("<=", ">=")
SCOPE_LABEL_FIELDS = ("country", "region", "audience", "platform", "channel", "device", "os", "language", "age_band")


def compute(dossier: dict, overrides: Overrides | None = None) -> MetricBundle:
    values = dict((overrides or Overrides()).outcome_value_usd)
    request = dossier["request"]
    for field, allowed in (("objective", OBJECTIVES), ("secondary_operator", OPERATORS)):
        if request[field] not in allowed:
            raise ValueError(f"unknown {field}: {request[field]!r}")
    client_ads = {a["ad_id"] for a in dossier["ads"]
                  if a["ad_source"] == "campaign" and a["campaign_id"] == request["campaign_id"]}
    scopes = {s["scope_id"]: s for s in dossier["scopes"]}
    rows = limits.limit_rows(dossier)
    return MetricBundle(
        case_id=dossier["case_id"],
        as_of=dossier["as_of"],
        candidates=_candidates(dossier, scopes, client_ads, values),
        arms=_arms(dossier, values),
        segments=_segments(dossier),
        peers=_peers(dossier),
        limit_rows=rows,
        objective=request["objective"],
    )


# ---- one group of deliveries ------------------------------------------------

def _value_for(ad_id: str | None, request: dict, values: dict) -> float | None:
    return values.get(ad_id, request["outcome_value_usd"])


def result_of(deliveries: list[dict], request: dict, value_usd: float | None) -> Result:
    spends = [d["spend_usd"] for d in deliveries]
    spend = None if None in spends else round(sum(spends), 2)
    outcomes, status, outcome_ids, conflict, provisional = _outcomes(deliveries, request["success_event"])
    secondary, secondary_ids = _secondary(deliveries, request)
    return Result(
        delivery_ids=tuple(d["delivery_id"] for d in deliveries),
        spend_usd=spend,
        outcomes=outcomes,
        primary=_primary(request, spend, outcomes, status, value_usd),
        secondary=secondary,
        outcome_report_ids=outcome_ids,
        secondary_report_ids=secondary_ids,
        snapshot_conflict=conflict,
        provisional=provisional,
        value_usd=value_usd,
    )


def _outcomes(deliveries: list[dict], event: str):
    """(sum or None, status, chosen report IDs, conflict, provisional)."""
    picks = []
    for delivery in deliveries:
        group = delivery["outcomes"].get(event)
        picks.append(snapshots.choose(group["history"]) if group else None)
    found = [p for p in picks if p]
    ids = tuple(p.chosen["report_id"] for p in found)
    conflict = any(p.conflict for p in found)
    provisional = any(p.tier == "C" and p.chosen["count"] is not None for p in found)
    if len(found) < len(picks):
        return None, "unavailable", ids, conflict, provisional
    counts = [p.chosen["count"] for p in found]
    if None in counts:
        return None, "pending", ids, conflict, provisional
    return sum(counts), "confirmed", ids, conflict, provisional


def _primary(request: dict, spend, outcomes, status: str, value_usd) -> Primary:
    name = request["objective"]
    unit = "count" if name == "max_confirmed_outcomes" else "USD"
    value = None
    if status == "confirmed":
        if name == "max_confirmed_outcomes":
            value = outcomes
        elif spend is None or (name == "cost_per_outcome" and outcomes == 0) \
                or (name == "net_value" and value_usd is None):
            status = "unavailable"
        elif name == "cost_per_outcome":
            value = round(spend / outcomes, 2)
        else:
            value = projection.projected_net_usd(outcomes, value_usd, request["incentive_cost_usd"] or 0.0, spend)
    return Primary(name, value, unit, status)


def _secondary(deliveries: list[dict], request: dict):
    metric, sign, limit = request["secondary_metric"], request["secondary_operator"], request["secondary_limit_pct"]
    picks, window_open = [], False
    for delivery in deliveries:
        group = delivery["secondaries"].get(metric)
        if not group:
            picks.append(None)
            continue
        row = snapshots.choose(group["history"]).chosen
        picks.append(row)
        window_open |= _ends_after(row["reported_on"], delivery["delivery_date"], row["window_days"])
    found = [r for r in picks if r]
    ids = tuple(r["report_id"] for r in found)

    def answer(status, value=None, numerator=None, denominator=None, settles_on=None):
        meets = None
        if value is not None:
            meets = value <= limit if sign == "<=" else value >= limit
        return Secondary(metric, value, status, sign, limit, meets, numerator, denominator, settles_on), ids

    if len(found) < len(picks):
        return answer("unavailable")
    waiting = [r for r in found if r["numerator"] is None]
    if waiting:
        dates = [r["settles_on"] for r in waiting if r["settles_on"]]
        return answer("pending", settles_on=max(dates) if dates else None)
    if any(r["denominator"] is None for r in found) or not sum(r["denominator"] for r in found):
        return answer("unavailable")
    numerator = sum(r["numerator"] for r in found)
    denominator = sum(r["denominator"] for r in found)
    status = "partial_window" if window_open else "confirmed"
    return answer(status, round(100 * numerator / denominator, 2), numerator, denominator)


def _ends_after(reported_on: str, delivery_date: str, window_days) -> bool:
    """True when the report was written before the measurement window had closed."""
    if window_days is None:
        return False
    closes = date.fromisoformat(delivery_date) + timedelta(days=int(window_days))
    return date.fromisoformat(reported_on) < closes


# ---- candidates --------------------------------------------------------------

def _candidates(dossier: dict, scopes: dict, client_ads: set, values: dict) -> tuple:
    groups: dict[tuple, list] = {}
    for delivery in dossier["deliveries"]:
        if delivery["ad_id"] in client_ads and delivery["scope_id"] in scopes:
            groups.setdefault((delivery["ad_id"], delivery["scope_id"]), []).append(delivery)
    in_force = {(g["scope_id"], g["ad_id"]): g["current"] for g in dossier["ad_limits"]}
    order = sorted(groups, key=lambda k: (id_number(k[1]), id_number(k[0])))
    return tuple(_candidate(ad, scope, groups[(ad, scope)], scopes[scope], in_force.get((scope, ad)),
                            dossier["request"], values) for ad, scope in order)


def _candidate(ad_id, scope_id, deliveries, scope, limit, request, values) -> Candidate:
    result = result_of(deliveries, request, _value_for(ad_id, request, values))
    eligible = scope["eligible"] == 1
    cap = scope["max_spend_usd"]
    ad_cap = limit["max_spend_usd"] if limit else None
    fundable = min(c for c in (request["budget_usd"], cap, ad_cap) if c is not None) if eligible else 0
    capacity = limit["remaining_capacity"] if limit else None

    reasons = []
    if not eligible:
        reasons.append("ineligible_scope")
    if cap == 0:
        reasons.append("zero_scope_cap")
    if ad_cap == 0:
        reasons.append("zero_ad_limit")
    if capacity == 0:
        reasons.append("zero_capacity")
    for block, metric in (("primary", result.primary), ("secondary", result.secondary)):
        if metric.status in ("pending", "unavailable"):
            reasons.append(f"{block}_{metric.status}")
    if result.secondary.meets_limit is False:
        reasons.append("secondary_fails")

    return Candidate(
        ad_id=ad_id, scope_id=scope_id,
        scope_label=" / ".join(str(scope[f]) for f in SCOPE_LABEL_FIELDS if scope.get(f)),
        eligible=eligible, result=result, scope_cap_usd=cap,
        ad_limit=dict(limit) if limit else None,
        max_fundable_usd=fundable,
        capacity_spend_cap_usd=projection.capacity_spend_cap_usd(capacity, result.spend_usd, result.outcomes),
        blocked_reasons=tuple(reasons),
        per_dollar=_per_dollar(result, request),
    )


def _per_dollar(result: Result, request: dict) -> dict:
    ratios = {"outcomes_per_usd": None, "net_value_per_usd": None}
    if result.outcomes is None or not result.spend_usd:
        return ratios
    ratios["outcomes_per_usd"] = round(result.outcomes / result.spend_usd, 4)
    if result.value_usd is not None:
        net = projection.projected_net_usd(result.outcomes, result.value_usd,
                                           request["incentive_cost_usd"] or 0.0, result.spend_usd)
        ratios["net_value_per_usd"] = round(net / result.spend_usd, 4)
    return ratios


# ---- comparisons, segments, peers --------------------------------------------

def _all_deliveries(dossier: dict) -> dict:
    groups = (dossier["deliveries"], dossier["referenced"]["deliveries"], dossier["peer"]["deliveries"])
    found = {}
    for group in groups:
        for delivery in group:
            found.setdefault(delivery["delivery_id"], delivery)  # a named delivery can also be a peer one
    return found


def _arms(dossier: dict, values: dict) -> tuple:
    deliveries, request = _all_deliveries(dossier), dossier["request"]
    arms = []
    for test in dossier["ab_tests"]:
        by_arm: dict[str, list] = {}
        for row in test["arms"]:
            by_arm.setdefault(row["arm_id"], []).append(row)
        for arm_id in sorted(by_arm, key=id_number):
            arms.append(_arm(test["comparison_id"], arm_id, by_arm[arm_id], deliveries, request, values))
    return tuple(arms)


def _arm(comparison_id, arm_id, rows, deliveries, request, values) -> Arm:
    ids = tuple(dict.fromkeys(r["delivery_id"] for r in rows))
    found = [deliveries[i] for i in ids if i in deliveries]
    ads = {d["ad_id"] for d in found}
    value = _value_for(ads.pop() if len(ads) == 1 else None, request, values)
    parts = tuple(result_of([d], request, value) for d in found)

    event = request["success_event"]
    tiers = {snapshots.choose(d["outcomes"][event]["history"]).tier for d in found if event in d["outcomes"]}
    reason = None
    if len(found) < len(ids):
        reason = "missing_delivery"
    elif len({d["scope_id"] for d in found}) > 1:
        reason = "different_scopes"
    elif len(tiers) > 1:
        reason = "different_snapshot_tiers"
    return Arm(
        comparison_id=comparison_id, arm_id=arm_id, arm_ref=f"{comparison_id}/{arm_id}", delivery_ids=ids,
        pooled=reason is None and len(found) > 1, pooling_blocked_reason=reason,
        result=None if reason else result_of(found, request, value), parts=parts,
        changed_element=_distinct(rows, "changed_element"), held_fixed=_distinct(rows, "held_fixed"),
        assignment_method=_distinct(rows, "assignment_method"),
    )


def _distinct(rows: list[dict], column: str) -> str | None:
    """Every different wording among an arm's rows; a later row can carry the caveat."""
    values = dict.fromkeys(r[column] for r in rows if r[column])
    return "; ".join(values) or None


def _timestamp(milliseconds: int) -> str:
    minutes, rest = divmod(milliseconds, 60_000)
    seconds = rest / 1000
    return f"{minutes:02d}:{int(seconds):02d}" if rest % 1000 == 0 else f"{minutes:02d}:{seconds:04.1f}"


def _segments(dossier: dict) -> tuple:
    segments = []
    for delivery in [*dossier["deliveries"], *dossier["referenced"]["deliveries"]]:
        for row in delivery["video_segments"]:
            starts, ends, clicks = row["playbacks_at_start"], row["playbacks_at_end"], row["cta_clicks"]
            segments.append(Segment(
                segment_report_id=row["segment_report_id"], delivery_id=delivery["delivery_id"],
                ad_id=delivery["ad_id"], scope_id=delivery["scope_id"],
                start_ms=row["segment_start_ms"], end_ms=row["segment_end_ms"],
                starts=starts, ends=ends, cta_clicks=clicks,
                cta_per_100_starts=round(100 * clicks / starts, 2) if starts else None,
                retention=round(ends / starts, 4) if starts else None,
                timestamp=f"{_timestamp(row['segment_start_ms'])}–{_timestamp(row['segment_end_ms'])}",
            ))
    return tuple(segments)


def _peers(dossier: dict) -> tuple:
    """Other brands' history, for context only. They can never be funded."""
    request = dossier["request"]
    rows = []
    for delivery in dossier["peer"]["deliveries"]:
        result = asdict(result_of([delivery], request, None))
        rows.append({"ad_id": delivery["ad_id"], "delivery_id": delivery["delivery_id"],
                     "scope_id": delivery["scope_id"], "spend_usd": result["spend_usd"],
                     "outcomes": result["outcomes"], "primary": result["primary"], "secondary": result["secondary"]})
    return tuple(rows)
