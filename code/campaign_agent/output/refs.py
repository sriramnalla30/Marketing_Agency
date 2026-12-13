"""Evidence references, written by code from the records the numbers came from."""
from __future__ import annotations

import re

from ..metrics.types import MetricBundle, Result
from .rationale import dollars


def evidence_refs(dossier: dict, bundle: MetricBundle, terms, comparisons: list, cited: list, extra: list,
                  shown: str) -> list[dict]:
    """`cited` are source IDs other outputs rely on; `extra` are the planner's refs; `shown` is what it read."""
    request, found = dossier["request"], {}

    def add(source_id, detail):
        if source_id and detail:
            found.setdefault(source_id, detail)

    add(dossier["case_id"],
        f"Budget {dollars(request['budget_usd'])}, objective {request['objective']}, "
        f"{request['secondary_metric']} {request['secondary_operator']} {request['secondary_limit_pct']:g}%.")
    records = _records(dossier)

    for scope in dossier["scopes"]:
        if scope["eligible"] == 1:
            cap = scope["max_spend_usd"]
            limit = f"Spend cap {dollars(cap)}." if cap is not None else "No spend cap recorded."
            label = " / ".join(str(scope[k]) for k in ("region", "platform", "channel") if scope.get(k))
            add(scope["scope_id"], f"Eligible placement ({label}). {limit}")

    for candidate in bundle.reportable():
        pair = f"{candidate.ad_id} in {candidate.scope_id}"
        _cite_result(add, records, pair, candidate.result)
        if candidate.ad_limit:
            limit = candidate.ad_limit
            cap = limit["max_spend_usd"]
            capped = f"up to {dollars(cap)}" if cap is not None else "no spend ceiling"
            add(limit["limit_id"], f"{pair}: {capped}. {limit['reason'] or ''}".strip())

    notes = {g["current"]["limit_id"]: g["current"]["reason"] for g in dossier["ad_limits"]}
    for term in terms:
        if term.source_id in notes:
            add(term.source_id, f"Booking note: {notes[term.source_id]}")
    for item in comparisons:
        if not item.get("comparison_id"):
            continue
        add(item["comparison_id"], f"Completed comparison of {', '.join(item['arms'])}.")
        for arm in bundle.arms:
            if arm.comparison_id == item["comparison_id"]:
                for result in [arm.result] if arm.result else arm.parts:
                    _cite_result(add, records, arm.arm_ref, result)

    ads = {a["ad_id"]: a for a in [*dossier["peer"]["ads"], *dossier["referenced"]["ads"], *dossier["ads"]]}
    segments = {s.segment_report_id: s for s in bundle.segments}
    tests = {t["comparison_id"] for t in dossier["ab_tests"]}
    for source_id in cited:
        if source_id in ads:
            copy = ads[source_id]["ad_copy"]
            add(source_id, f"Ad copy: {copy}" if copy else "Ad creative with no copy recorded.")
        elif source_id in segments:
            s = segments[source_id]
            add(source_id, f"{s.timestamp} in {s.delivery_id}: {s.starts} starts, {s.cta_clicks} CTA clicks.")
            _cite_delivery(add, records, s.delivery_id)
        elif source_id in records and source_id.startswith("delivery_"):
            _cite_delivery(add, records, source_id)
        elif source_id in notes:
            add(source_id, f"Booking note: {notes[source_id]}")
        elif source_id in records:  # an outcome or secondary report
            row = records[source_id]
            ran = records[row["delivery_id"]]
            label = f"{ran['ad_id']} in {ran['scope_id']}"
            add(source_id, _outcome(label, row) if "event" in row else _secondary(label, row))
        elif source_id in tests:
            add(source_id, "Completed comparison.")

    # The planner's own references: a record it was shown, never a field name or an invented ID.
    known = {dossier["case_id"], *records, *ads, *segments, *notes,
             *(s["scope_id"] for s in dossier["scopes"]), *(t["comparison_id"] for t in dossier["ab_tests"])}
    for item in extra:
        source_id = item["source_id"]
        if source_id in known and re.search(rf"(?<![\w-]){re.escape(source_id)}(?![\w-])", shown):
            add(source_id, item["detail"])
    return [{"source_id": source_id, "detail": detail} for source_id, detail in found.items()]


def _cite_delivery(add, records: dict, delivery_id: str) -> None:
    delivery = records[delivery_id]
    spend = delivery["spend_usd"]
    spent = f"; {dollars(spend)} spent" if spend is not None else ""
    add(delivery_id, f"{delivery['ad_id']} ran in {delivery['scope_id']} on {delivery['delivery_date']}{spent}.")


def _cite_result(add, records: dict, label: str, result: Result) -> None:
    """The reports and deliveries one computed result rests on."""
    for report_id in result.outcome_report_ids:
        add(report_id, _outcome(label, records[report_id]))
    for report_id in result.secondary_report_ids:
        add(report_id, _secondary(label, records[report_id]))
    for delivery_id in result.delivery_ids:
        _cite_delivery(add, records, delivery_id)


def _records(dossier: dict) -> dict:
    """Every delivery and report row of the case, by ID."""
    records = {}
    for delivery in (*dossier["peer"]["deliveries"], *dossier["referenced"]["deliveries"], *dossier["deliveries"]):
        records[delivery["delivery_id"]] = delivery
        for group in (*delivery["outcomes"].values(), *delivery["secondaries"].values()):
            records.update({row["report_id"]: row for row in group["history"]})
    return records


def _outcome(pair: str, row: dict) -> str:
    if row["count"] is None:
        due = f", expected to settle {row['settles_on']}" if row["settles_on"] else ""
        return f"{pair}: {row['event']} count not yet available{due}."
    return f"{pair}: {row['count']} {row['event']} reported {row['reported_on']}."


def _secondary(pair: str, row: dict) -> str:
    if row["numerator"] is None:
        due = f", expected to settle {row['settles_on']}" if row["settles_on"] else ""
        return f"{pair}: {row['metric']} not yet available{due}."
    return f"{pair}: {row['metric']} {row['numerator']} of {row['denominator']}."
