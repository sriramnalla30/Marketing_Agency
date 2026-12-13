"""L4: every decision metric recomputed from the store. Written apart from the metric engine on purpose,
so that one mistake cannot pass both; only the choice between report versions is shared."""
from __future__ import annotations

import re
from datetime import date

from campaign_agent.data.store import EvidenceStore
from campaign_agent.metrics.snapshots import choose

from .contract import TOLERANCE, OutputRow, is_number, scope_id_of
from .findings import ERROR, WARNING, Finding

CHECKS = ("L4_recompute", "L4b_completeness")
# An amount is a value per outcome only when worded as one. Budgets and booking prices are not.
AMOUNT = r"\$\s?(\d[\d,]*(?:\.\d+)?)"
WORTH = re.compile(rf"(?:(?:contribution|value|margin|worth)\s+(?:is\s+|of\s+)?{AMOUNT})|(?:{AMOUNT}(?=\s+per\s+(?!arm\b)))",
                   re.IGNORECASE)
FOR_AD = re.compile(rf"{AMOUNT}[^$]{{0,80}}?\bfor\s+(ad_\d+)\b")
AD_ID = re.compile(r"\bad_\d+\b")


def check_recompute(store: EvidenceStore, rows: list[OutputRow], requests: list[dict]) -> list[Finding]:
    requested = {r["case_id"] for r in requests}
    known = set(store.case_ids("all"))
    findings: list[Finding] = []
    for row in rows:
        if row.case_id in requested and row.case_id in known:
            findings += _check_case(store, row)
    return findings


def stated_values(text: str, ad_id: str) -> set[float]:
    """Amounts the text states as this ad's value per outcome."""
    if len(set(AD_ID.findall(text))) > 1:  # several ads: only "$X ... for ad_N" says whose it is
        found = [amount for amount, ad in FOR_AD.findall(text) if ad == ad_id]
    else:
        found = [first or second for first, second in WORTH.findall(text)]
    return {float(amount.replace(",", "")) for amount in found}


def _history(store: EvidenceStore, case_id: str, request: dict) -> tuple[dict, dict, dict, dict]:
    as_of = request["as_of"]
    scopes = {s["scope_id"]: s for s in store.scopes_for_case(case_id)}
    client = {a["ad_id"] for a in store.ads_for_campaign(request["campaign_id"], "campaign")}
    pairs: dict[tuple, list] = {}
    for delivery in store.deliveries_for_scopes(list(scopes), as_of):
        if delivery["ad_id"] in client:
            pairs.setdefault((delivery["ad_id"], delivery["scope_id"]), []).append(delivery)
    ids = [d["delivery_id"] for group in pairs.values() for d in group]
    return pairs, scopes, store.outcomes(ids, as_of), store.secondaries(ids, as_of)


def _check_case(store: EvidenceStore, row: OutputRow) -> list[Finding]:
    request = store.request(row.case_id)
    pairs, scopes, outcomes, secondaries = _history(store, row.case_id, request)
    findings, seen = [], set()

    def error(message, *refs):
        findings.append(Finding(row.case_id, "L4_recompute", ERROR, message, refs))

    for entry in row.items("decision_metrics_json"):
        ad_id, scope_id = entry.get("ad_variant_id"), scope_id_of(entry)
        if not isinstance(ad_id, str) or scope_id is None or (ad_id, scope_id) not in pairs:
            error(f"metrics for {ad_id!r} in {scope_id!r}: no delivery history for this pair at as_of")
            continue
        seen.add((ad_id, scope_id))
        label = f"{ad_id} in {scope_id}"
        value, problem = _outcome_value(store, request, row.case_id, ad_id, scope_id, entry)
        if problem:
            error(f"{label}: {problem}", ad_id, scope_id)
        expected = _expected(request, pairs[(ad_id, scope_id)], outcomes, secondaries, value)
        for message in _differences(entry, expected):
            error(f"{label}: {message}", ad_id, scope_id)

    for ad_id, scope_id in sorted(pairs):
        if (ad_id, scope_id) not in seen and scopes[scope_id]["eligible"] == 1:
            findings.append(Finding(row.case_id, "L4b_completeness", WARNING,
                                    f"no metrics reported for {ad_id} in {scope_id}", (ad_id, scope_id)))
    return findings


def _outcome_value(store, request, case_id, ad_id, scope_id, entry) -> tuple[float | None, str | None]:
    """The value per outcome to recompute with, and what is wrong with the one the entry claims."""
    stated = request["outcome_value_usd"]
    if "inputs" not in entry:
        return stated, None
    inputs = entry["inputs"] if isinstance(entry["inputs"], dict) else {}
    value, source = inputs.get("outcome_value_usd"), inputs.get("source_id")
    if not is_number(value) or not isinstance(source, str):
        return stated, "inputs need a numeric outcome_value_usd and a source_id"
    if stated is not None and abs(value - stated) > 1e-9:
        return stated, f"the request already states a value of ${stated:g}"
    if source == case_id:
        text = request["question"]
    else:
        group = store.ad_limits([scope_id], request["as_of"]).get((scope_id, ad_id))
        if not group or group["current"]["limit_id"] != source:
            return stated, f"{source} is not a price source for this ad at as_of"
        text = group["current"]["reason"]
    if not any(abs(amount - value) < 1e-9 for amount in stated_values(text, ad_id)):
        return value, f"{source} does not state ${value:g} as the value for {ad_id}"
    return value, None


def _expected(request, deliveries, outcomes, secondaries, value) -> dict:
    spends = [d["spend_usd"] for d in deliveries]
    spend = None if None in spends else sum(spends)

    groups = [outcomes.get((d["delivery_id"], request["success_event"])) for d in deliveries]
    counts = [choose(g["history"]).chosen["count"] if g else None for g in groups]
    count, status = None, "confirmed"
    if not all(groups):
        status = "unavailable"
    elif None in counts:
        status = "pending"
    else:
        count = sum(counts)

    objective = request["objective"]
    primary = None
    if count is not None:
        if objective == "max_confirmed_outcomes":
            primary = count
        elif spend is None or (objective == "cost_per_outcome" and not count) \
                or (objective == "net_value" and value is None):
            status = "unavailable"
        elif objective == "cost_per_outcome":
            primary = round(spend / count, 2)
        else:
            primary = round(count * (value - (request["incentive_cost_usd"] or 0.0)) - spend, 2)
    return {
        "primary": {"name": objective, "value": primary, "status": status,
                    "unit": "count" if objective == "max_confirmed_outcomes" else "USD"},
        "secondary": _expected_secondary(request, deliveries, secondaries),
        "spend_usd": spend,
        "qualifying_outcomes": count,
    }


def _expected_secondary(request, deliveries, secondaries) -> dict:
    metric, sign, limit = request["secondary_metric"], request["secondary_operator"], request["secondary_limit_pct"]
    base = {"name": metric, "unit": "percent", "value": None, "meets_limit": None}
    groups = [secondaries.get((d["delivery_id"], metric)) for d in deliveries]
    if not all(groups):
        return {**base, "status": "unavailable"}
    latest = [choose(g["history"]).chosen for g in groups]
    if any(r["numerator"] is None for r in latest):
        return {**base, "status": "pending"}
    total = sum(r["denominator"] or 0 for r in latest)
    if any(r["denominator"] is None for r in latest) or not total:
        return {**base, "status": "unavailable"}
    value = round(100 * sum(r["numerator"] for r in latest) / total, 2)
    partial = any(_days_between(d["delivery_date"], r["reported_on"]) < (r["window_days"] or 0)
                  for d, r in zip(deliveries, latest))
    meets = value <= limit if sign == "<=" else value >= limit
    return {**base, "value": value, "status": "partial_window" if partial else "confirmed", "meets_limit": meets}


def _days_between(first: str, last: str) -> int:
    return date.fromisoformat(last).toordinal() - date.fromisoformat(first).toordinal()


def _same_number(stated, expected) -> bool:
    if expected is None:
        return stated is None
    return is_number(stated) and abs(stated - expected) <= TOLERANCE + 1e-9


def _differences(entry: dict, expected: dict):
    for block, keys in (("primary", ("name", "unit", "status", "value")),
                        ("secondary", ("name", "unit", "status", "value", "meets_limit"))):
        stated = entry.get(block)
        if not isinstance(stated, dict):
            yield f"{block} is missing"
            continue
        for key in keys:
            want, got = expected[block][key], stated.get(key)
            same = _same_number(got, want) if key == "value" else got == want and type(got) is type(want)
            if not same:
                yield f"{block}.{key} is {got!r}, the records give {want!r}"
    for key in ("spend_usd", "qualifying_outcomes"):
        if key in entry and not _same_number(entry[key], expected[key]):
            yield f"{key} is {entry[key]!r}, the records give {expected[key]!r}"
