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
# The wording code gives a finding: one block per arm, closed by the sentence about assignment.
ARM_HEAD = re.compile(r"(arm_\d+) \(")
ARM_MENTION = re.compile(r"\barm[\s_]", re.IGNORECASE)
ASSIGNMENT = re.compile(r"The arms were randomised\.|Delivery was not recorded as randomised")
PART_HEAD = re.compile(r"(delivery_\d+): (?!ad_)")  # "delivery_622: $211 spent", not "delivery_622: ad_12"
SPENT = re.compile(r"\$([\d,]+(?:\.\d+)?) spent")
OUTCOMES = re.compile(r"(?<![\w.])(\d+) outcomes")
PER_OUTCOME = re.compile(r"\$([\d,]+(?:\.\d+)?) per outcome")
NET_VALUE = re.compile(r"net value (-?)\$([\d,]+(?:\.\d+)?)")
RATE = re.compile(r"(\d+(?:\.\d+)?)%(?: \((\d+) of (\d+)\))?, (meets|misses) the (\d+(?:\.\d+)?)% limit")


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

    findings += _check_comparisons(store, row, request)
    for ad_id, scope_id in sorted(pairs):
        if (ad_id, scope_id) not in seen and scopes[scope_id]["eligible"] == 1:
            findings.append(Finding(row.case_id, "L4b_completeness", WARNING,
                                    f"no metrics reported for {ad_id} in {scope_id}", (ad_id, scope_id)))
    return findings


def _arms_of(store, request: dict, comparison_id) -> dict:
    """{arm_id: its deliveries} of one completed test, as recorded at as_of."""
    test = store.lookup(comparison_id) if isinstance(comparison_id, str) else None
    if not test or "arms" not in test or test["reported_on"] > request["as_of"]:
        return {}
    arms: dict = {}
    for arm in test["arms"]:
        delivery = store.delivery(arm["delivery_id"], request["as_of"])
        if delivery:
            arms.setdefault(arm["arm_id"], []).append(delivery)
    return arms


def _wrong_figures(store, request, text: str, deliveries: list, values: dict):
    """What a stretch of a finding states about these deliveries and the records do not give. `values` are the
    values per outcome the row's metrics rest on, already checked against their sources."""
    ids = [d["delivery_id"] for d in deliveries]
    worth = request["outcome_value_usd"]
    if worth is None:
        found = {values.get((d["ad_id"], d["scope_id"])) for d in deliveries} - {None}
        worth = found.pop() if len(found) == 1 else None
    expected = _expected(request, deliveries, store.outcomes(ids, request["as_of"]),
                         store.secondaries(ids, request["as_of"]), worth)
    primary = expected["primary"]["value"]
    claimed = [(float(n.replace(",", "")), f"${n} per outcome") for n in PER_OUTCOME.findall(text)]
    claimed += [(float(n.replace(",", "")) * (-1 if sign else 1), f"a net value of {sign}${n}")
                for sign, n in NET_VALUE.findall(text)]
    for stated, words in claimed:
        if primary is None or not _same_number(stated, primary):
            yield f"{words}, the records give {primary}"
    for stated in SPENT.findall(text):
        if not _same_number(float(stated.replace(",", "")), expected["spend_usd"]):
            yield f"${stated} spent, the records give {expected['spend_usd']}"
    for stated in OUTCOMES.findall(text):
        if int(stated) != expected["qualifying_outcomes"]:
            yield f"{stated} outcomes, the records give {expected['qualifying_outcomes']}"
    secondary = expected["secondary"]
    for value, numerator, denominator, verdict, limit in RATE.findall(text):
        if secondary["value"] is None or abs(float(value) - secondary["value"]) > TOLERANCE:
            yield f"a rate of {value}%, the records give {secondary['value']}"
        elif (verdict == "meets") is not secondary["meets_limit"]:
            yield f"'{verdict} the limit', which the records do not bear out"
        if float(limit) != request["secondary_limit_pct"]:
            yield f"a {limit}% limit, the request's is {request['secondary_limit_pct']:g}%"
        if numerator:
            latest = [choose(g["history"]).chosen for g in store.secondaries(ids, request["as_of"]).values()
                      if g["latest"]["metric"] == request["secondary_metric"]]
            totals = (sum(r["numerator"] or 0 for r in latest), sum(r["denominator"] or 0 for r in latest))
            if (int(numerator), int(denominator)) != totals:
                yield f"{numerator} of {denominator}, the records give {totals[0]} of {totals[1]}"


def _check_finding(store, request, comparison: dict, values: dict):
    """A finding written arm by arm must report every arm, each with the records' figures. A finding in other
    words is not parsed; its arm list is checked elsewhere."""
    finding = comparison.get("finding")
    arms = _arms_of(store, request, comparison.get("comparison_id"))
    if not isinstance(finding, str) or not arms:
        return
    facts = ASSIGNMENT.split(finding)[0]
    heads = list(ARM_HEAD.finditer(facts))
    if not heads:
        return
    for arm_id in sorted(set(arms) - {h.group(1) for h in heads}):
        yield f"the finding leaves out {arm_id}", arm_id
    for head, following in zip(heads, [*heads[1:], None]):
        arm_id = head.group(1)
        block = facts[head.end():following.start() if following else len(facts)]
        body = block.partition(") - ")[2]
        parts = list(PART_HEAD.finditer(body))
        stretches = [(body[p.end():n.start() if n else len(body)],
                      [d for d in arms.get(arm_id, []) if d["delivery_id"] == p.group(1)])
                     for p, n in zip(parts, [*parts[1:], None])]
        for text, deliveries in stretches or [(body, arms.get(arm_id, []))]:
            if not deliveries:
                yield f"{arm_id}: the finding reports a delivery that is not part of this arm", arm_id
                continue
            for wrong in _wrong_figures(store, request, text, deliveries, values):
                yield f"{arm_id}: the finding states {wrong}", arm_id


def _check_comparisons(store, row: OutputRow, request: dict) -> list[Finding]:
    """What the comparisons claim: the figures of a completed test, the money and the guard rail of a new one."""
    findings = []

    def error(message, *refs):
        findings.append(Finding(row.case_id, "L4_recompute", ERROR, message, refs))

    spent = sum(a["allocation_usd"] for a in row.items("allocations_json") if is_number(a.get("allocation_usd")))
    values = {(m.get("ad_variant_id"), scope_id_of(m)): m["inputs"].get("outcome_value_usd")
              for m in row.items("decision_metrics_json")
              if isinstance(m.get("inputs"), dict) and is_number(m["inputs"].get("outcome_value_usd"))
              and isinstance(m.get("ad_variant_id"), str) and isinstance(scope_id_of(m), str)}
    for item in row.items("comparisons_json"):
        if item.get("status") == "analyzed":
            finding = item.get("finding")
            if isinstance(finding, str) and ARM_MENTION.search(finding) and not ARM_HEAD.search(finding):
                findings.append(Finding(row.case_id, "L4_recompute", WARNING,
                                        f"{item.get('comparison_id')}: no arm figures could be read from the "
                                        "finding, so they were not verified", (item.get("comparison_id"),)))
            for message, arm_id in _check_finding(store, request, item, values):
                error(f"{item.get('comparison_id')}: {message}", item.get("comparison_id"), arm_id)
        elif item.get("status") == "proposed":
            cost, available, fits = (item.get(k) for k in ("estimated_cost_usd", "available_for_test_usd",
                                                          "fits_budget"))
            left = max(request["budget_usd"] - spent, 0)
            if available is not None and not _same_number(available, left):
                error(f"the test is said to have ${available} available, the allocations leave ${left:g}")
            elif is_number(cost) and isinstance(fits, bool) and fits != (cost <= left + 0.005):
                error(f"fits_budget is {fits} for a ${cost:g} test with ${left:g} left")
            limit = request.get("secondary_limit_pct")
            rule = item.get("decision_rule")
            if limit is not None and isinstance(rule, str) \
                    and not re.search(rf"(?<![\d.]){re.escape(f'{limit:g}')}(?:\.0+)?\s*%", rule):
                error(f"the decision rule never states the {limit:g}% limit")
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
