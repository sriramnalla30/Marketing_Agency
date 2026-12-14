"""The two reports of a submission, built from the run folder and the evaluator's findings. Nothing is typed by
hand: every figure comes from the traces, the summary, the output file or the checks."""
from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path

from .contract import load_output, scope_id_of
from .findings import ERROR, WARNING
from .sample_score import score

SAMPLE_REQUESTS = "sample_marketing_requests.csv"
# The three things the challenge asks to be reviewed, and the checks that answer each.
AREAS = (
    ("Evidence: the right records, visible at the cutoff, and cited",
     ("C12_evidence", "I5_citation", "I6_leakage", "I11_foreign_ref", "L3_evidence")),
    ("Reasoning: metrics and comparisons support what is claimed",
     ("C7_decision_metrics", "C8_status_value", "C9_comparisons", "C10_feasibility", "C11_creative",
      "I7_secondary_rule", "I8_meets_limit", "I9_comparison_ref", "L3_grounding", "L3_claim", "L4_recompute",
      "L4b_completeness")),
    ("Decision: inside the client's budget, limits and booking terms",
     ("C5_budget", "C6_allocations", "I1_eligibility", "I2_scope_cap", "I3_ad_limit", "I4_campaign_ad",
      "I10_failing_funded", "T1_terms")),
)
LIMITATIONS = (
    "The checks prove that figures, references and limits are consistent with the records. They cannot prove that "
    "the chosen creative change or test is the best one the evidence allows.",
    "Creative conditions are judged by a model from the ad copy, images and sampled video frames. There is no "
    "reference verdict, so a wrong judgement is not detected here.",
    "T1 audits the allocation against the booking terms the run accepted. A term the model never read cannot be "
    "audited.",
    "The interpretation a model adds after the computed facts of a comparison is checked for numbers and record "
    "IDs, not for every causal wording.",
    "L3 does not check calendar dates written in text, and accepts a timestamp that falls inside any played "
    "stretch of video of the case, or inside the file of a video a recommendation is about.",
    "Projected orders against remaining fulfilment capacity are only noted (I12, info), not enforced, where no "
    "booking price is stated.",
    "Sample scores measure agreement with 37 worked answers, which are one reasonable plan each.",
)


def load_run(run_dir: Path) -> tuple[dict, dict]:
    """({case_id: trace}, summary) of a run folder."""
    traces = {}
    for path in sorted((run_dir / "cases").glob("*.json")):
        traces[path.stem] = _read_json(path)
    summary = run_dir / "summary.json"
    return traces, _read_json(summary) if summary.is_file() else {}


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(f"{path.name}: not valid JSON ({error})") from error


def sample_score_of(store, paths, given: str | None, requests_path: Path) -> dict | None:
    """The score of our plans for the worked samples, or None when there is no run of them to score."""
    if given:
        ours = Path(given).resolve()
    elif requests_path.name == SAMPLE_REQUESTS:
        ours = paths.output
    else:
        ours = paths.runs_dir / Path(SAMPLE_REQUESTS).stem / "output.csv"
    reference = paths.dataset_dir / "sample_output.csv"
    if not (ours.is_file() and reference.is_file()):
        return None
    return {**score(store, ours, reference), "scored": f"{ours.parent.name}/{ours.name}"}


def _cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|") or "-"


def _table(header: tuple, rows: list) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return lines + ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]


def _decision(row) -> str:
    funded = [f"{a.get('ad_variant_id')} {scope_id_of(a)} ${a.get('allocation_usd'):g}"
              for a in row.items("allocations_json") if isinstance(a.get("allocation_usd"), (int, float))]
    left = row.cells.get("unallocated_budget_usd")
    comparisons = len(row.items("comparisons_json"))
    text = f"funds {', '.join(funded)}" if funded else "funds nothing"
    return f"{text}; ${left} unallocated; {comparisons} comparison(s)"


def _steps(trace: dict | None) -> str:
    if not trace:
        return "no trace"
    calls = Counter(c.get("purpose") for c in trace.get("llm_calls", []))
    made = ", ".join(f"{purpose} {count}" for purpose, count in calls.items()) or "no model call"
    text = (f"{len(trace.get('placements', []))} placements and {len(trace.get('arms', []))} test arms computed; "
            f"calls: {made}; plan {trace.get('plan_stage')}")
    repaired = Counter(v.get("code") for v in trace.get("violations", []))
    if repaired:
        text += f"; guards raised {', '.join(sorted(repaired))}"
    return text


def _verdicts(rows: list, requests: list, findings: list, traces: dict) -> list[tuple]:
    broken_file = any(f.case_id is None and f.severity == ERROR for f in findings)
    by_case: dict = {}
    for finding in findings:
        if finding.severity in (ERROR, WARNING):
            by_case.setdefault(finding.case_id, []).append(finding)
    written = {r.case_id: r for r in rows}
    table = []
    for request in requests:
        case_id = request["case_id"]
        own = by_case.get(case_id, [])
        row = written.get(case_id)
        wrong = broken_file or row is None or any(f.severity == ERROR for f in own)
        verdict = "FAIL" if wrong else "WARN" if own else "PASS"
        failed = ", ".join(dict.fromkeys(f.check for f in own))
        decision = _decision(row) if row else "no row in the output"
        note = decision
        if own:
            first = own[0].message if len(own[0].message) <= 160 else own[0].message[:157] + "..."
            more = f" (+{len(own) - 1} more)" if len(own) > 1 else ""
            note = f"{first}{more}. Plan: {decision}"
        table.append((case_id, verdict, failed, note, _steps(traces.get(case_id))))
    return table


def _audited(requests: list, traces: dict) -> str:
    """How much the terms audit had to work with: a trace without terms audits nothing."""
    held = [len((traces.get(r["case_id"]) or {}).get("terms") or []) for r in requests]
    return f"Booking terms audited (T1): {sum(held)} terms in {sum(map(bool, held))} of {len(requests)} cases."


def _evaluation(output_path: Path, rows: list, requests: list, findings: list, summary: dict, traces: dict,
                sample: dict | None) -> str:
    table = _verdicts(rows, requests, findings, traces)
    counts = Counter(row[1] for row in table)
    lines = ["# Evaluation", "",
             f"Output checked: {output_path.name}, {len(rows)} rows for {len(requests)} requests.", "",
             *_table(("verdict", "cases"), [(v, counts[v]) for v in ("PASS", "WARN", "FAIL")]), "",
             "PASS: no check raised anything. WARN: something to look at or that could not be checked; no error was "
             "found. FAIL: a figure, a reference or a limit is wrong.", "",
             _audited(requests, traces), ""]
    if summary["file_errors"]:
        lines += [f"File-level errors: {summary['file_errors']}.", ""]

    flagged = {area: {f.case_id for f in findings if f.check in checks and f.severity in (ERROR, WARNING)}
               for area, checks in AREAS}
    wrong = {area: {f.case_id for f in findings if f.check in checks and f.severity == ERROR}
             for area, checks in AREAS}
    lines += ["## What is reviewed", "",
              *_table(("area", "checks", "cases with an error", "cases flagged"),
                      [(area, ", ".join(checks), len(wrong[area]), len(flagged[area])) for area, checks in AREAS]),
              "", "## Findings by check", "",
              *_table(("check", "error", "warning", "info"),
                      [(name, c["error"], c["warning"], c["info"]) for name, c in summary["checks"].items()]), ""]

    lines += ["## Worked samples (L5)", ""]
    if sample:
        rates = [(name.replace("_", " "), "n/a" if value is None else f"{value:.0%}")
                 for name, value in sample.items() if value is None or isinstance(value, float)]
        lines += [f"Our plans for the {sample['cases']} sample requests ({sample.get('scored', 'this run')}) against "
                  "the reference plans.", "",
                  *_table(("measure", "agreement"), rates), ""]
        if sample["disagreements"]:
            lines += [f"Differences: {len(sample['disagreements'])}.", "",
                      *_table(("case_id", "what", "ours", "reference"),
                              [(d["case_id"], d["what"], json.dumps(d["ours"]), json.dumps(d["reference"]))
                               for d in sample["disagreements"]]), ""]
    else:
        lines += ["No run of the sample requests was given.", ""]

    lines += ["## Known limitations", "", *(f"- {text}" for text in LIMITATIONS), "",
              "## Verdict per case", "", *_table(("case_id", "verdict", "checks failed", "note", "steps"), table), ""]
    return "\n".join(lines)


def _money(value: float) -> str:
    return f"${value:,.4f}"


def _usage(traces: dict, requests: list, run_summary: dict) -> str:
    wanted = [traces[r["case_id"]] for r in requests if r["case_id"] in traces]
    calls = [c for trace in wanted for c in trace.get("llm_calls", [])]
    per_case = sorted(sum(c.get("cost_usd") or 0 for c in t.get("llm_calls", [])) for t in wanted)
    total = sum(per_case)
    count = len(requests)
    p95 = per_case[math.ceil(0.95 * len(per_case)) - 1] if per_case else 0.0
    tokens_in, tokens_out = (sum(c.get(k, 0) for c in calls) for k in ("input_tokens", "output_tokens"))

    def grouped(key: str) -> list[tuple]:
        names = dict.fromkeys(c.get(key) for c in calls)
        rows = []
        for name in names:
            own = [c for c in calls if c.get(key) == name]
            rows.append((name, len(own), sum(c.get("input_tokens", 0) for c in own),
                         sum(c.get("output_tokens", 0) for c in own),
                         _money(sum(c.get("cost_usd") or 0 for c in own))))
        return rows

    models = [(name.partition("/")[0] if "/" in name else "-", name, *rest) for name, *rest in grouped("model")]
    vision = sum(str(c.get("purpose")).startswith("media") for c in calls)
    cached = sum(bool(c.get("cached")) for c in calls)
    unpriced = sum(c.get("cost_usd") is None for c in calls)
    header = ("calls", "input tokens", "output tokens", "cost (USD)")
    fresh = sum(c.get("cost_usd") or 0 for c in calls if not c.get("cached"))
    reuse = (f"{cached} of the {len(calls)} calls were answered from the response cache, because the same request had "
             "been sent before. Their tokens and cost are those of the original call." if cached
             else "No call was answered from the cache.")
    wall = f"{run_summary['wall_seconds']} s" if "wall_seconds" in run_summary else "not recorded"
    if run_summary.get("resumed"):
        wall += f" (the last invocation only: {run_summary['resumed']} cases were kept from earlier ones)"
    lines = [
        "# Token usage and cost", "",
        f"Run `{run_summary.get('run_id', '-')}`: {count} requests, {len(wanted)} traced. Built from the run's traces "
        "and summary; the models are called through an OpenAI-compatible endpoint (AIRouter).", "",
        "## Models", "", *_table(("provider", "model", *header), models), "",
        "## Calls by purpose", "", *_table(("purpose", *header), grouped("purpose")), "",
        "## Totals", "",
        f"- model calls: {len(calls)}",
        f"- calls with pictures (vision): {vision}",
        f"- answered from the response cache (cache hits): {cached}",
        f"- input tokens: {tokens_in:,}",
        f"- output tokens: {tokens_out:,}",
        f"- total tokens: {tokens_in + tokens_out:,}",
        f"- average tokens per request: {(tokens_in + tokens_out) / count if count else 0:,.0f}",
        f"- estimated total cost (every call at its original price): {_money(total)}",
        f"- billed by this run: {_money(fresh)}",
        f"- estimated cost per request: mean {_money(total / count if count else 0)}, p95 {_money(p95)}",
        f"- wall time: {wall}",
    ]
    if unpriced:
        lines.append(f"- calls with no known price (not in the cost): {unpriced}")
    lines += [
        "", "Cost is the endpoint's reported `total_cost` where it sends one, else tokens at the configured price "
        "per million.", "",
        "## Why these models and how cost stays low", "",
        "- Code computes every number; a model only reads booking rules, chooses and orders pairs, judges creative "
        "conditions and writes prose. A small model is enough for that.",
        "- One call reads the request and one reviews the drafted plan; a repair or escalation runs only when a "
        "guard rejects the plan.",
        "- Pictures are looked at only where a booking condition or a creative question needs them, downscaled and "
        "at low detail.",
        f"- Identical calls are answered from a disk cache. {reuse}", "",
    ]
    return "\n".join(lines)


def write_reports(target: Path, output_path: Path, requests: list, findings: list, summary: dict, traces: dict,
                  run_summary: dict, sample: dict | None) -> list[Path]:
    target.mkdir(parents=True, exist_ok=True)
    rows = load_output(Path(output_path)).rows
    documents = {
        "evaluation.md": _evaluation(Path(output_path), rows, requests, findings, summary, traces, sample),
        "usage_report.md": _usage(traces, requests, run_summary),
    }
    for name, text in documents.items():
        (target / name).write_text(text, encoding="utf-8", errors="backslashreplace", newline="\n")
    return [target / name for name in documents]
