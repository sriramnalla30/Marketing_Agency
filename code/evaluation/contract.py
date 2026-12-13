"""L1: the output file against the published contract. Needs only the request list."""
from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from campaign_agent.data.store import read_csv

from .findings import ERROR, INFO, WARNING, Finding

HEADER = [
    "case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
    "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale",
]
JSON_COLUMNS = tuple(c for c in HEADER if c.endswith("_json"))
METRIC_STATUSES = ("confirmed", "pending", "unavailable", "partial_window", "projected")
TOLERANCE = 0.01
CHECKS = (
    "C1_header", "C2_rows", "C3_line_endings", "C4_json_cells", "C5_budget", "C6_allocations",
    "C7_decision_metrics", "C8_status_value", "C9_comparisons", "C10_feasibility", "C11_creative",
    "C12_evidence", "C13_rationale",
)
BOM = b"\xef\xbb\xbf"
NUMBER = re.compile(r"-?\d+(\.\d+)?([eE][+-]?\d+)?")
JSON_STRING = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"')


@dataclass
class OutputRow:
    case_id: str
    cells: dict
    data: dict = field(default_factory=dict)  # json column -> list of objects, or None if unusable
    problems: dict = field(default_factory=dict)  # json column -> what is wrong with the cell

    def items(self, column: str) -> list[dict]:
        return self.data.get(column) or []


@dataclass
class Output:
    header: list
    raw: bytes
    rows: list
    unreadable: str | None = None


def is_number(value) -> bool:
    """A real, finite number. The bound also rejects NaN, infinity and integers too large for float maths."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and -1e15 < value < 1e15


def is_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def scope_id_of(item: dict) -> str | None:
    scope = item.get("scope")
    if isinstance(scope, dict) and is_text(scope.get("scope_id")):
        return scope["scope_id"]
    return None


def _reject_constant(name: str):
    raise ValueError(f"{name} is not valid JSON")


def parse_cell(text: str) -> tuple[list | None, str | None]:
    """(list of objects or None, problem or None). A badly formatted but valid cell returns both."""
    try:
        value = json.loads(text, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return None, "does not parse as JSON"
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        return None, "is not a list of objects"
    if "\n" in text or "\r" in text:
        return value, "spans several lines"
    if re.search(r"\s", JSON_STRING.sub('""', text)):
        return value, "is not compact JSON"
    return value, None


def load_output(path: Path) -> Output:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
        for _ in csv.reader(io.StringIO(text, newline=""), strict=True):  # read_csv forgives broken quoting
            pass
        header, records = read_csv(path)
    except (UnicodeDecodeError, csv.Error) as error:
        return Output([], raw, [], f"not a readable UTF-8 CSV: {error}")

    rows = []
    for record in records:
        cells = {key: value or "" for key, value in record.items() if key is not None}
        row = OutputRow(cells.get("case_id", ""), cells)
        for column in JSON_COLUMNS:
            if column in cells:
                row.data[column], row.problems[column] = parse_cell(cells[column])
        if None in record or None in record.values():
            row.problems["record"] = "has the wrong number of fields"
        rows.append(row)
    return Output(header, raw, rows)


def check_contract(output: Output, requests: list[dict], profile: str) -> list[Finding]:
    findings: list[Finding] = []

    def add(case_id, check, severity, message):
        findings.append(Finding(case_id, check, severity, message))

    if output.unreadable:
        add(None, "C3_line_endings", ERROR, output.unreadable)
        return findings

    if output.raw.startswith(BOM):
        add(None, "C1_header", ERROR, "file starts with a byte-order mark, so the first column is not exactly case_id")
    elif output.header != HEADER:
        add(None, "C1_header", ERROR, f"header is {','.join(output.header)!r}, expected {','.join(HEADER)!r}")
    if b"\r" in output.raw:
        add(None, "C3_line_endings", ERROR if profile == "submission" else INFO,
            "file has CR or CRLF line endings; a submission needs LF")

    budgets = {r["case_id"]: float(r["budget_usd"]) for r in requests}
    counts = Counter(row.case_id for row in output.rows)
    for case_id in budgets:
        if case_id not in counts:
            add(case_id, "C2_rows", ERROR, "no record for this request")
    for case_id, count in counts.items():
        if case_id not in budgets:
            add(case_id, "C2_rows", ERROR, "record for a case that was not requested")
        elif count > 1:
            add(case_id, "C2_rows", ERROR, f"case appears {count} times")

    for row in output.rows:
        _check_row(row, budgets.get(row.case_id), add)
    return findings


def _check_row(row: OutputRow, budget: float | None, add) -> None:
    def error(check, message):
        add(row.case_id, check, ERROR, message)

    def warn(check, message):
        add(row.case_id, check, WARNING, message)

    for column, problem in row.problems.items():
        if problem:
            error("C2_rows" if column == "record" else "C4_json_cells", f"{column} {problem}")

    _check_allocations(row, error)
    _check_budget(row, budget, error)
    _check_metrics(row, error, warn)
    _check_comparisons(row, error)

    for item in row.items("creative_recommendations_json"):
        ad_id_ok = "ad_variant_id" in item and (item["ad_variant_id"] is None or is_text(item["ad_variant_id"]))
        if not (ad_id_ok and is_text(item.get("element")) and is_text(item.get("proposed_change"))):
            error("C11_creative", "recommendation needs ad_variant_id (or null), element and proposed_change")

    if row.data.get("evidence_refs_json") == []:
        warn("C12_evidence", "no evidence cited")
    for item in row.items("evidence_refs_json"):
        if not (is_text(item.get("source_id")) and is_text(item.get("detail"))):
            error("C12_evidence", "evidence needs a non-empty source_id and detail")

    if "rationale" in row.cells and not row.cells["rationale"].strip():
        error("C13_rationale", "rationale is empty")


def _check_allocations(row: OutputRow, error) -> None:
    seen = set()
    for item in row.items("allocations_json"):
        ad_id, scope_id, amount = item.get("ad_variant_id"), scope_id_of(item), item.get("allocation_usd")
        if not is_text(ad_id):
            error("C6_allocations", "ad_variant_id must be a non-empty string")
        if scope_id is None:
            error("C6_allocations", "scope.scope_id must be a non-empty string")
        if not (is_number(amount) and amount > 0):
            error("C6_allocations", f"allocation_usd must be a number above 0, got {amount!r}")
        if is_text(ad_id) and scope_id:
            if (ad_id, scope_id) in seen:
                error("C6_allocations", f"{ad_id} in {scope_id} is allocated twice")
            seen.add((ad_id, scope_id))


def _check_budget(row: OutputRow, budget: float | None, error) -> None:
    if "unallocated_budget_usd" not in row.cells:
        return
    text = row.cells["unallocated_budget_usd"].strip()
    if not NUMBER.fullmatch(text) or float(text) < 0:
        error("C5_budget", f"unallocated_budget_usd must be a number >= 0, got {text!r}")
        return
    allocations = row.data.get("allocations_json")
    if budget is None or allocations is None:
        return
    amounts = [item.get("allocation_usd") for item in allocations]
    if budget == 0 and amounts:  # no rounding slack on a $0 budget
        error("C5_budget", "the budget is 0, so nothing can be allocated")
    elif all(is_number(a) for a in amounts) and abs(sum(amounts) + float(text) - budget) > TOLERANCE:
        error("C5_budget", f"allocated {sum(amounts):g} + unallocated {float(text):g} != budget {budget:g}")


def _check_metrics(row: OutputRow, error, warn) -> None:
    for item in row.items("decision_metrics_json"):
        problems = []
        if not is_text(item.get("ad_variant_id")):
            problems.append("ad_variant_id")
        if scope_id_of(item) is None:
            problems.append("scope.scope_id")
        for block in ("primary", "secondary"):
            metric = item.get(block)
            if not isinstance(metric, dict):
                problems.append(block)
                continue
            problems += [f"{block}.{key}" for key in ("name", "unit") if not is_text(metric.get(key))]
            if metric.get("status") not in METRIC_STATUSES:
                problems.append(f"{block}.status")
            if "value" not in metric or not (metric["value"] is None or is_number(metric["value"])):
                problems.append(f"{block}.value")
            if metric.get("status") in ("pending", "unavailable") and metric.get("value") is not None:
                warn("C8_status_value", f"{block} is {metric['status']} but has a value")
        secondary = item.get("secondary")
        if isinstance(secondary, dict):
            if not is_text(secondary.get("operator")):
                problems.append("secondary.operator")
            if not is_number(secondary.get("limit")):
                problems.append("secondary.limit")
            verdict = secondary.get("meets_limit")
            if "meets_limit" not in secondary or not (verdict is None or isinstance(verdict, bool)):
                problems.append("secondary.meets_limit")
            if secondary.get("value") is None and verdict is not None:
                warn("C8_status_value", "meets_limit should be null when the secondary value is null")
        if problems:
            error("C7_decision_metrics", "missing or invalid: " + ", ".join(problems))


def _check_comparisons(row: OutputRow, error) -> None:
    for item in row.items("comparisons_json"):
        status = item.get("status")
        if status not in ("analyzed", "proposed"):
            error("C9_comparisons", f"status must be analyzed or proposed, got {status!r}")
        for key in ("arms", "varied", "held_fixed"):
            value = item.get(key)
            if not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
                error("C9_comparisons", f"{key} must be a list of strings")
        if status == "analyzed" and not (is_text(item.get("comparison_id")) and is_text(item.get("finding"))):
            error("C9_comparisons", "an analyzed comparison needs comparison_id and finding")
        if status == "proposed" and not (item.get("comparison_id") is None and is_text(item.get("decision_rule"))):
            error("C9_comparisons", "a proposed comparison needs a null comparison_id and a decision_rule")
        # null stays legal: the field guide uses it for any value that cannot be reported
        for key in ("estimated_cost_usd", "available_for_test_usd"):
            if item.get(key) is not None and not is_number(item[key]):
                error("C10_feasibility", f"{key} must be a number")
        for key in ("fits_budget", "fits_deadline"):
            if item.get(key) is not None and not isinstance(item[key], bool):
                error("C10_feasibility", f"{key} must be true or false")
