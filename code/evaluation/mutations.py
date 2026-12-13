"""Broken copies of the worked samples. The evaluator has to catch every one before it is trusted."""
from __future__ import annotations

import copy
import csv
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from campaign_agent.data.store import EvidenceStore, read_csv

CASE = "case_01"


@dataclass(frozen=True)
class Mutation:
    name: str
    expected: str  # check prefix that must report an error
    profile: str
    build: Callable[[list, list, EvidenceStore], bytes]


def serialise(header: list[str], rows: list[dict]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows([row[column] for column in header] for row in rows)
    return buffer.getvalue().encode("utf-8")


def _dumps(value) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _row(rows: list[dict], case_id: str) -> dict:
    return next(r for r in rows if r["case_id"] == case_id)


def _edit(row: dict, column: str, change: Callable) -> None:
    data = json.loads(row[column])
    change(data)
    row[column] = _dumps(data)


def _header_order(header, rows, store):
    swapped = [header[0], header[2], header[1], *header[3:]]
    return serialise(swapped, rows)


def _deleted_row(header, rows, store):
    return serialise(header, rows[:-1])


def _one_crlf_record(header, rows, store):
    return serialise(header, rows)[:-1] + b"\r\n"


def _multi_line_json(header, rows, store):
    row = _row(rows, CASE)
    row["evidence_refs_json"] = json.dumps(json.loads(row["evidence_refs_json"]), indent=2, ensure_ascii=False)
    return serialise(header, rows)


def _budget_mismatch(header, rows, store):
    _row(rows, CASE)["unallocated_budget_usd"] = "20"
    return serialise(header, rows)


def _over_ad_limit(header, rows, store):
    def raise_text_ad(allocations):
        next(a for a in allocations if a["ad_variant_id"] == "ad_12")["allocation_usd"] = 60

    _edit(_row(rows, CASE), "allocations_json", raise_text_ad)
    _row(rows, CASE)["unallocated_budget_usd"] = "10"  # still reconciles, so only the limit is broken
    return serialise(header, rows)


def _ineligible_scope(header, rows, store):
    for row in rows:
        closed = [s["scope_id"] for s in store.scopes_for_case(row["case_id"]) if s["eligible"] == 0]
        if closed and json.loads(row["allocations_json"]):
            _edit(row, "allocations_json", lambda a: a[0]["scope"].update(scope_id=closed[0]))
            return serialise(header, rows)
    raise LookupError("no funded sample case has an ineligible scope")


def _peer_ad(header, rows, store):
    for row in rows:
        campaign_id = store.request(row["case_id"])["campaign_id"]
        peers = store.ads_for_campaign(campaign_id, "peer")
        if peers and json.loads(row["allocations_json"]):
            _edit(row, "allocations_json", lambda a: a[0].update(ad_variant_id=peers[0]["ad_id"]))
            return serialise(header, rows)
    raise LookupError("no funded sample case has a peer ad")


def _leaked_evidence(header, rows, store):
    _edit(_row(rows, CASE), "evidence_refs_json",
          lambda refs: refs.append({"source_id": "secondary-report_05", "detail": "published after as_of"}))
    return serialise(header, rows)


def _wrong_limit(header, rows, store):
    _edit(_row(rows, CASE), "decision_metrics_json", lambda m: m[0]["secondary"].update(limit=50))
    return serialise(header, rows)


def _flipped_verdict(header, rows, store):
    def flip(metrics):
        secondary = next(m["secondary"] for m in metrics if isinstance(m["secondary"]["meets_limit"], bool))
        secondary["meets_limit"] = not secondary["meets_limit"]

    _edit(_row(rows, CASE), "decision_metrics_json", flip)
    return serialise(header, rows)


def _first_metric(rows, wanted):
    """(row, index) of the first decision metric that `wanted` accepts."""
    for row in rows:
        for index, entry in enumerate(json.loads(row["decision_metrics_json"])):
            if wanted(entry):
                return row, index
    raise LookupError("no sample metric of the wanted kind")


def _wrong_primary_value(header, rows, store):
    row, index = _first_metric(rows, lambda m: isinstance(m["primary"]["value"], (int, float)))
    _edit(row, "decision_metrics_json", lambda m: m[index]["primary"].update(value=m[index]["primary"]["value"] + 1))
    return serialise(header, rows)


def _wrong_primary_status(header, rows, store):
    row, index = _first_metric(rows, lambda m: m["primary"]["status"] == "confirmed")
    _edit(row, "decision_metrics_json", lambda m: m[index]["primary"].update(status="pending"))
    return serialise(header, rows)


def _passed_while_pending(header, rows, store):
    row, index = _first_metric(rows, lambda m: m["secondary"]["status"] == "pending"
                               and m["secondary"]["value"] is None)
    _edit(row, "decision_metrics_json", lambda m: m[index]["secondary"].update(meets_limit=True))
    return serialise(header, rows)


def _arm_left_out(header, rows, store):
    for row in rows:
        items = json.loads(row["comparisons_json"])
        for index, item in enumerate(items):
            if item["status"] == "analyzed" and len(item["arms"]) > 1:
                _edit(row, "comparisons_json", lambda c: c[index]["arms"].pop())
                return serialise(header, rows)
    raise LookupError("no sample analyses a comparison")


MUTATIONS = (
    Mutation("header column order changed", "C1", "reference", _header_order),
    Mutation("one row deleted", "C2", "reference", _deleted_row),
    Mutation("one record ends in CRLF", "C3", "submission", _one_crlf_record),
    Mutation("multi-line JSON cell", "C4", "reference", _multi_line_json),
    Mutation("unallocated does not reconcile", "C5", "reference", _budget_mismatch),
    Mutation("ad_12 raised above its limit", "I3", "reference", _over_ad_limit),
    Mutation("ineligible scope funded", "I1", "reference", _ineligible_scope),
    Mutation("peer ad funded", "I4", "reference", _peer_ad),
    Mutation("evidence published after as_of", "I6", "reference", _leaked_evidence),
    Mutation("wrong secondary limit", "I7", "reference", _wrong_limit),
    Mutation("meets_limit flipped", "I8", "reference", _flipped_verdict),
    Mutation("wrong primary value", "L4", "reference", _wrong_primary_value),
    Mutation("wrong primary status", "L4", "reference", _wrong_primary_status),
    Mutation("pending limit marked as met", "L4", "reference", _passed_while_pending),
    Mutation("comparison arm left out", "I9", "reference", _arm_left_out),
)


def build_mutation(mutation: Mutation | None, sample_output: Path, store: EvidenceStore, out_dir: Path) -> Path:
    """Write one broken copy of the samples. `None` writes an unmodified LF rewrite."""
    header, rows = read_csv(sample_output)
    rows = copy.deepcopy(rows)
    data = serialise(header, rows) if mutation is None else mutation.build(header, rows, store)
    name = "baseline" if mutation is None else f"{mutation.expected}_{mutation.build.__name__.strip('_')}"
    path = Path(out_dir) / f"output_{name}.csv"
    path.write_bytes(data)
    return path
