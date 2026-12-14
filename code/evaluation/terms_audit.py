"""T1: the final allocation against the booking terms the run accepted, read from its trace. The rules are
restated here rather than imported from the planner, so that a planner bug cannot pass its own audit."""
from __future__ import annotations

from .contract import OutputRow, is_number, scope_id_of
from .findings import ERROR, WARNING, Finding

CHECKS = ("T1_terms",)
TOLERANCE = 0.01


def _applies(term: dict, ad_id: str, scope_id: str) -> bool:
    return term.get("ad_id") in (ad_id, None) and term.get("scope_id") in (scope_id, None)


def _plan_wide(term: dict) -> bool:
    return term.get("ad_id") is None and term.get("scope_id") is None


def _conditions(terms: list, ad_id: str, scope_id: str) -> list:
    """Only a booking note can withhold a pair. A pair with no condition of its own takes its scope's."""
    rules = [t for t in terms if t.get("kind") == "creative_condition" and str(t.get("source_id")).startswith("ad-limit_")]
    return [t for t in rules if _applies(t, ad_id, scope_id)] or [t for t in rules if t.get("scope_id") == scope_id]


def _check_case(case_id: str, funded: list, trace: dict, outcomes: dict) -> list[Finding]:
    terms = [t for t in trace.get("terms") or [] if isinstance(t, dict)]
    passed = {(c.get("ad_id"), c.get("scope_id")) for c in trace.get("media_checks") or [] if c.get("meets") is True}
    findings = []

    def error(message, *refs):
        findings.append(Finding(case_id, "T1_terms", ERROR, message, refs))

    for ad_id, scope_id, amount in funded:
        label = f"{ad_id} in {scope_id}"
        prices = [t for t in terms if t.get("kind") == "booking_price" and _applies(t, ad_id, scope_id)]
        if prices:  # the price stated most narrowly is the one that binds
            price = max(prices, key=lambda t: (t.get("ad_id") is not None, t.get("scope_id") is not None))
            if is_number(price.get("value")) and abs(amount - price["value"]) > TOLERANCE:
                error(f"{label} is funded ${amount:g} but its booking price is ${price['value']:g}",
                      price.get("source_id"))
        for term in terms:
            closed = term.get("kind") == "no_rollout" or (term.get("kind") == "max_bookings" and term.get("count") == 0)
            if closed and not _plan_wide(term) and _applies(term, ad_id, scope_id):
                error(f"{label} is funded although a term closes this booking", term.get("source_id"))
        if _conditions(terms, ad_id, scope_id) and (ad_id, scope_id) not in passed:
            error(f"{label} is funded without a passed media check of its creative condition", ad_id, scope_id)
        for term in terms:
            least = term.get("count")
            if term.get("kind") != "min_confirmed_outcomes" or type(least) is not int \
                    or not _applies(term, ad_id, scope_id):
                continue
            have = outcomes.get((ad_id, scope_id))
            if not is_number(have):
                findings.append(Finding(case_id, "T1_terms", WARNING,
                                        f"{label}: no outcome count to compare with the minimum of {least}", ()))
            elif have < least:
                error(f"{label} is funded with {have:g} confirmed outcomes where at least {least} are asked for",
                      term.get("source_id"))

    for term in terms:
        kind, source = term.get("kind"), term.get("source_id")
        if kind == "shared_cap" and is_number(term.get("value")):
            total = sum(amount for ad_id, _, amount in funded if ad_id in (term.get("ad_ids") or []))
            if total > term["value"] + TOLERANCE:
                error(f"ads sharing a ${term['value']:g} cap are funded ${total:g}", source)
        elif kind == "max_bookings" and _plan_wide(term) and type(term.get("count")) is int:
            if len(funded) > term["count"]:
                error(f"{len(funded)} bookings are funded where at most {term['count']} may be", source)
        elif kind == "no_rollout" and _plan_wide(term) and funded:
            error("money is allocated although the terms allow no rollout", source)
    return findings


def check_terms(rows: list[OutputRow], requests: list[dict], traces: dict) -> list[Finding]:
    """`traces` is {case_id: trace as written by the run}."""
    requested = {r["case_id"] for r in requests}
    findings: list[Finding] = []
    for row in rows:
        if row.case_id not in requested:
            continue
        trace = traces.get(row.case_id)
        if not trace:
            findings.append(Finding(row.case_id, "T1_terms", WARNING, "no trace, so the terms could not be audited", ()))
            continue
        if trace.get("error"):
            findings.append(Finding(row.case_id, "T1_terms", WARNING,
                                    "the case failed, so its terms could not be audited", ()))
            continue
        if isinstance(trace.get("final_row"), dict) and trace["final_row"] != row.cells:
            findings.append(Finding(row.case_id, "T1_terms", ERROR, "the trace does not hold this row: another run "
                                    "wrote it, or the row was changed", ()))
        funded = [(a.get("ad_variant_id"), scope_id_of(a), a.get("allocation_usd"))
                  for a in row.items("allocations_json")]
        funded = [(ad, scope, amount) for ad, scope, amount in funded  # malformed entries are the contract's to report
                  if is_number(amount) and amount > 0 and isinstance(ad, str) and isinstance(scope, str)]
        outcomes = {(m.get("ad_variant_id"), scope_id_of(m)): m.get("qualifying_outcomes")
                    for m in row.items("decision_metrics_json")
                    if isinstance(m.get("ad_variant_id"), str) and isinstance(scope_id_of(m), str)}
        findings += _check_case(row.case_id, funded, trace, outcomes)
    return findings
