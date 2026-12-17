"""Campaign Desk: one self-contained, read-only HTML page of a run's decisions.

python code/scripts/build_ui.py --output output.csv --runs-dir code/runs/<run_id> --eval-json code/runs/eval/results.json
       [--dataset-dir dataset] [--requests FILE] [--samples FILE] [--out code/runs/ui/index.html]

Everything on the page was written by the agent, the evaluator or the dataset. The totals of the overview and the
cost screen are added up here; the browser only lays out what it is given. No network, no model.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from campaign_agent import config  # noqa: E402
from campaign_agent.data.dossier import build_dossier  # noqa: E402
from campaign_agent.data.store import EvidenceStore, read_csv  # noqa: E402
from evaluation.contract import parse_cell, scope_id_of  # noqa: E402
from evaluation.report import load_run, sample_score_of  # noqa: E402
from scripts.package import configured_key, holds_key, local_places  # noqa: E402

UI_DIR = Path(__file__).resolve().parent / "ui"
# In this order: each uses what the ones before it define. ask.js does nothing unless the desk server serves the page.
SCRIPTS = ("common.js", "actions.js", "artifacts.js", "agent.js", "answer.js", "ask.js", "sessions.js", "app.js")
OBJECTIVES = {"cost_per_outcome": "lower cost per outcome", "net_value": "most net value",
              "max_confirmed_outcomes": "most confirmed outcomes"}
BLOCKED = {
    "ineligible_scope": "Scope not eligible", "zero_scope_cap": "Scope cap is $0",
    "zero_ad_limit": "Booking limit is $0", "zero_capacity": "No fulfilment capacity left",
    "secondary_fails": "Misses the guardrail limit", "secondary_pending": "Guardrail not settled",
    "secondary_unavailable": "Guardrail not reported", "primary_pending": "Result not settled",
    "primary_unavailable": "No confirmed result", "creative_failed": "Creative condition not met",
    "creative_unverified": "Creative condition not verified", "below_min_outcomes": "Too few confirmed outcomes",
    "non_positive_net_value": "Would not make money", "booking_does_not_fit": "Booking price does not fit",
    "over_capacity": "Over fulfilment capacity", "rollout_not_allowed": "Rollout not allowed",
    "filtered_out": "Excluded by the request", "rule_unread": "A booking rule could not be read",
}
STAGES = {"draft": "Draft accepted", "repaired": "Repaired", "escalated": "Escalated",
          "fallback": "Kept the draft after rejected plans", "error": "Failed, nothing planned"}
SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


def _items(row: dict, column: str) -> list:
    value, _ = parse_cell(row.get(column) or "[]")
    return value or []


def _decision(row: dict | None) -> list | None:
    """The bookings a row states, or None when there is no row or it cannot be read: never "nothing booked"."""
    items, _ = parse_cell((row or {}).get("allocations_json") or "")
    if items is None:
        return None
    found = []
    for item in items:
        ad, scope, usd = item.get("ad_variant_id"), scope_id_of(item), item.get("allocation_usd")
        if not (isinstance(ad, str) and scope and type(usd) in (int, float) and math.isfinite(usd) and usd >= 0):
            return None
        if usd > 0:
            found.append({"ad_id": ad, "scope_id": scope, "usd": float(usd), "allocation_usd": usd})
    return found


def _number(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _money(value) -> str:
    number = _number(value)
    return f"${number:,.0f}" if number == int(number) else f"${number:,.2f}"


def _words(name) -> str:
    return str(name or "").replace("_", " ")


def _joined(parts: list) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _scope_name(scope: dict) -> str:
    return str(scope.get("region") or scope.get("country") or scope.get("scope_id"))


def _timeline(store: EvidenceStore, dossier: dict, request: dict) -> dict:
    """Dated records of the case: seen at the cutoff, pending then, known for later, or hidden."""
    events: dict[str, dict] = {}

    def add(lane, date, source_id, kind):
        if date and source_id not in events:
            events[source_id] = {"lane": lane, "date": date, "id": source_id, "kind": kind}

    for delivery in dossier["deliveries"]:
        add("Deliveries", delivery.get("delivery_date"), delivery["delivery_id"], "seen")
        groups = [*delivery.get("outcomes", {}).values(), *delivery.get("secondary", {}).values()]
        for group in groups:
            for report in group.get("history", []):
                pending = report.get("value_status") == "pending" or (
                    "numerator" in report and report.get("numerator") is None)
                add("Reports", report.get("reported_on"), report["report_id"], "pending" if pending else "seen")
    for test in dossier["ab_tests"]:
        add("Tests and limits", test["reported_on"], test["comparison_id"], "seen")
    for limit in dossier["ad_limits"]:
        for entry in limit.get("history", []):
            add("Tests and limits", entry.get("reported_on"), entry["limit_id"], "seen")
    for limit in dossier["upcoming_limits"]:
        add("Tests and limits", limit.get("effective_on"), limit["limit_id"], "later")
    for ids in dossier["audit"]["hidden_after_cutoff"].values():
        for source_id in ids:
            record = store.lookup(source_id) or {}
            lane = "Tests and limits" if source_id.startswith("ad-limit") else "Reports"
            add(lane, record.get("reported_on"), source_id, "hidden")
    deadline = request.get("decision_deadline")
    dates = [e["date"] for e in events.values()] + [d for d in (request["as_of"], deadline) if d]
    return {"start": min(dates), "end": max(dates), "as_of": request["as_of"], "deadline": deadline,
            "events": sorted(events.values(), key=lambda e: (e["date"], e["id"]))}


def _candidates(trace: dict, funded: dict, media: dict) -> list:
    found = []
    for place in trace.get("placements") or []:
        key = (place.get("ad_id"), place.get("scope_id"))
        limit = place.get("booking_limit") or {}
        amount = funded.get(key)
        binding = []
        if amount is not None:
            if limit.get("max_spend_usd") == amount:
                binding.append(f"the {limit.get('limit_id')} limit of {_money(amount)}")
            elif place.get("booking_price") == amount:
                binding.append(f"its booking price of {_money(amount)}")
            elif place.get("cap_usd") == amount:
                binding.append(f"its cap of {_money(amount)}")
        reasons = [BLOCKED.get(code, _words(code)) for code in place.get("blocked") or []]
        found.append({**{k: place.get(k) for k in ("ad_id", "scope_id", "spend_usd", "outcomes", "primary",
                                                    "secondary", "deliveries", "cap_usd", "booking_price",
                                                    "projected_outcomes", "projected_net_usd")},
                      "media": media.get(place.get("ad_id"), ""), "allocation": amount, "reasons": reasons,
                      "binding": binding})
    return found


def _headline(budget: float, total: float) -> str:
    held = round(budget - total, 2)
    if held < 0:
        return f"Books {_money(total)} against a budget of {_money(budget)}."
    if total <= 0:
        return f"Allocate nothing: the {_money(budget)} stays unallocated."
    if held <= 0:
        return f"Fund all of the {_money(budget)}."
    return f"Fund {_money(total)} of {_money(budget)}. {_money(held)} stays unallocated."


def _booking(allocations: list, media: dict, scopes: dict) -> str:
    if not allocations:
        return "No placement is booked."
    parts = [f"{a['ad_id']} ({media.get(a['ad_id']) or 'ad'}) in {_scope_name(scopes.get(a['scope_id'], {}))} at "
             f"{_money(a['usd'])}" for a in allocations]
    return f"Book {_joined(parts)}."


def _steps(request: dict, dossier: dict, trace: dict, candidates: list, evidence: list) -> list:
    """The six stages of a plan, each with what it produced in this case."""
    hidden = sum(len(ids) for ids in dossier["audit"]["hidden_after_cutoff"].values())
    failed = sum(any("Misses" in r for r in c["reasons"]) for c in candidates)
    pending = sum(any("not settled" in r for r in c["reasons"]) for c in candidates)
    wanted = ", ".join(_words(d) for d in (trace.get("spec") or {}).get("deliverables", []))
    draft = _joined([f"{_money(a.get('allocation_usd'))} {a.get('ad_variant_id')} {(a.get('scope') or {}).get('scope_id')}"
                     for a in trace.get("draft") or []] or ["nothing"])
    violations = trace.get("violations") or []
    return [
        {"who": "code", "title": f"Evidence at {request['as_of']}",
         "text": f"{len(dossier['scopes'])} scopes, {len(dossier['deliveries'])} deliveries, {hidden} records hidden "
                 "after the cutoff."},
        {"who": "code", "title": "Metrics", "text": f"{len(candidates)} candidates; {failed} miss the guardrail, "
                                                    f"{pending} still pending."},
        {"who": "model", "title": "Read the request",
         "text": f"Wants {wanted or 'an allocation'}; {len(trace.get('terms') or [])} booking terms accepted."},
        {"who": "code", "title": "Drafted plan", "text": f"Draft: {draft}."},
        {"who": "model", "title": "Review and write",
         "text": f"{STAGES.get(trace.get('plan_stage'), 'No model review')}."},
        {"who": "code", "title": "Guards and assembly",
         "text": f"{len(violations)} guard findings during review; {len(evidence)} records cited."},
    ]


def case_record(store: EvidenceStore, case_id: str, row: dict | None, trace: dict | None, findings: list,
                broken_file: bool = False) -> dict:
    dossier = build_dossier(store, case_id)
    request, traced = dossier["request"], bool(trace)
    trace = trace or {}
    ads = {a["ad_id"]: a for a in [*dossier["peer"]["ads"], *dossier["referenced"]["ads"], *dossier["ads"]]}
    media = {i: a.get("media_type") or "text" for i, a in ads.items()}
    scopes = {s["scope_id"]: s for s in dossier["scopes"]}
    decision = _decision(row)
    readable, allocations = decision is not None, decision or []
    funded: dict = {}
    for a in allocations:
        funded[a["ad_id"], a["scope_id"]] = round(funded.get((a["ad_id"], a["scope_id"]), 0) + a["usd"], 2)
    budget = _number(request["budget_usd"])
    total = round(sum(a["usd"] for a in allocations), 2) if readable else None
    headline = (_headline(budget, total) if readable else
                "No readable decision for this request." if row else "No row in the output.")
    failed, error = trace.get("plan_stage") == "error", trace.get("error") or {}
    row = row or {}
    candidates = _candidates(trace, funded, media)
    evidence = [{"id": e.get("source_id"), "detail": e.get("detail")} for e in _items(row, "evidence_refs_json")]
    severities = {f["severity"] for f in findings}
    calls = [{k: c.get(k) for k in ("purpose", "model", "input_tokens", "output_tokens", "cost_usd", "cached",
                                    "attempt")} for c in trace.get("llm_calls") or []]
    primaries = [abs(_number((c["primary"] or {}).get("value"))) for c in candidates]
    rates = [_number((c["secondary"] or {}).get("value")) for c in candidates]
    brands = [a.get("brand") for a in dossier["ads"] if a.get("brand")]
    return {
        "id": case_id, "campaign": request.get("campaign_id"), "brand": brands[0] if brands else "",
        "objective": request.get("objective"), "objective_label": OBJECTIVES.get(request.get("objective"), ""),
        "budget": budget, "funded": total, "held": round(budget - total, 2) if readable else None,
        "as_of": request["as_of"],
        "deadline": request.get("decision_deadline"), "outcome": _words(request.get("success_event")),
        "guardrail": {"name": _words(request.get("secondary_metric")), "operator": request.get("secondary_operator"),
                      "limit": request.get("secondary_limit_pct")},
        "question": request.get("question"),
        "headline": headline,
        "booking": _booking(allocations, media, scopes) if readable else "Nothing is shown as booked or held for it.",
        "rationale": row.get("rationale", ""),
        "scopes": [{"id": i, "name": _scope_name(s), "eligible": bool(s.get("eligible")),
                    "cap": s.get("max_spend_usd")} for i, s in scopes.items()],
        "allocations": allocations, "candidates": candidates,
        "cost_scale": max(primaries, default=0) or 1,
        "rate_scale": max([1.5 * _number(request.get("secondary_limit_pct")), *rates]) or 100,
        "arms": [{k: a.get(k) for k in ("comparison_id", "arm_id", "delivery_ids", "result", "parts")}
                 for a in trace.get("arms") or []],
        "comparisons": _items(row, "comparisons_json"),
        "creative": _items(row, "creative_recommendations_json"),
        "segments": [{k: s.get(k) for k in ("delivery_id", "ad_id", "start_ms", "end_ms", "starts", "cta_clicks",
                                            "cta_per_100_starts", "timestamp")} for s in trace.get("segments") or []],
        "evidence": evidence, "timeline": _timeline(store, dossier, request),
        "stage": trace.get("plan_stage"), "stage_label": STAGES.get(trace.get("plan_stage"), "Not traced"),
        "steps": _steps(request, dossier, trace, candidates, evidence) if traced and not failed else [],
        "failure": f"{error.get('type')} at {error.get('where')}" if failed else "",
        "violations": [{"code": v.get("code"), "message": v.get("message")} for v in trace.get("violations") or []],
        "calls": calls, "cost": sum(_number(c["cost_usd"]) for c in calls) if traced else None,
        "verdict": ("FAIL" if broken_file or not row or "error" in severities
                    else "WARN" if "warning" in severities else "PASS"),
        "findings": [{k: f[k] for k in ("severity", "check", "message")} for f in findings],
    }


def _overview(cases: list) -> dict:
    read = [c for c in cases if c["funded"] is not None]  # an unread decision is neither booked nor held
    return {
        "cases": len(cases), "unread": len(cases) - len(read), "budget": round(sum(c["budget"] for c in read), 2),
        "funded": round(sum(c["funded"] for c in read), 2), "held": round(sum(c["held"] for c in read), 2),
        "funded_cases": sum(c["funded"] > 0 for c in read),
        "stages": dict(Counter(c["stage_label"] for c in cases)),
        "verdicts": dict(Counter(c["verdict"] for c in cases)),
        "objectives": dict(Counter(c["objective_label"] for c in cases)),
        "cost": sum(c["cost"] or 0 for c in cases),
    }


def _costs(cases: list, summary: dict) -> dict:
    calls = [call for case in cases for call in case["calls"]]

    def grouped(key):
        rows = []
        for name in dict.fromkeys(c.get(key) for c in calls):
            own = [c for c in calls if c.get(key) == name]
            rows.append({"name": name, "calls": len(own),
                         "input_tokens": sum(_number(c["input_tokens"]) for c in own),
                         "output_tokens": sum(_number(c["output_tokens"]) for c in own),
                         "cost": sum(_number(c["cost_usd"]) for c in own)})
        return sorted(rows, key=lambda r: -r["cost"])

    per_case = sorted(c["cost"] for c in cases if c["cost"] is not None)

    def at(share):
        return per_case[max(math.ceil(share * len(per_case)) - 1, 0)] if per_case else 0.0

    top = per_case[-1] if per_case and per_case[-1] else 1.0
    bins = [0] * 20
    for value in per_case:
        bins[min(int(value / top * len(bins)), len(bins) - 1)] += 1
    return {"calls": len(calls), "cached": sum(bool(c["cached"]) for c in calls),
            "untraced": len(cases) - len(per_case), "unpriced": sum(c["cost_usd"] is None for c in calls),
            "total": sum(per_case), "billed": sum(_number(c["cost_usd"]) for c in calls if not c["cached"]),
            "input_tokens": sum(_number(c["input_tokens"]) for c in calls),
            "output_tokens": sum(_number(c["output_tokens"]) for c in calls),
            "by_purpose": grouped("purpose"), "by_model": grouped("model"), "bins": bins, "bin_top": top,
            "p50": at(0.5), "p95": at(0.95), "wall_seconds": _wall_seconds(cases, summary)}


def _wall_seconds(cases: list, summary: dict):
    """The run's time, only when one invocation planned every case shown: a resumed run records its last one."""
    whole = summary.get("cases") == len(cases) and not summary.get("resumed")
    return summary.get("wall_seconds") if whole else None


def _evaluator(cases: list, results: dict, sample: dict | None) -> dict:
    summary = results.get("summary") or {}

    def weight(case):
        return tuple(-sum(f["severity"] == s for f in case["findings"]) for s in ("error", "warning"))

    worst = sorted((c for c in cases if c["verdict"] != "PASS"), key=weight)[:15]
    return {"totals": summary.get("totals", {}), "checks": summary.get("checks", {}),
            "not_run": summary.get("not_run", []), "profile": results.get("profile"),
            "file_findings": [{k: f[k] for k in ("severity", "check", "message")}
                              for f in results.get("findings", []) if f.get("case_id") is None],
            "worst": [{"id": c["id"], "verdict": c["verdict"],
                       "message": c["findings"][0]["message"] if c["findings"] else "Fails with the file as a whole.",
                       "count": len(c["findings"])} for c in worst],
            "sample": None if sample is None else {k: v for k, v in sample.items() if k != "disagreements"}
            | {"differences": len(sample["disagreements"])}}


def collect(store: EvidenceStore, requests: list[dict], rows: dict, traces: dict, summary: dict, results: dict,
            sample: dict | None) -> dict:
    by_case: dict = {}
    for finding in results.get("findings", []):
        by_case.setdefault(finding.get("case_id"), []).append(finding)
    broken_file = any(f["severity"] == "error" for f in by_case.get(None, []))
    cases = [case_record(store, r["case_id"], rows.get(r["case_id"]), traces.get(r["case_id"]),
                         sorted(by_case.get(r["case_id"], []), key=lambda f: SEVERITY_ORDER.get(f["severity"], 3)),
                         broken_file)
             for r in requests]
    return {"run_id": summary.get("run_id"), "cases": cases, "overview": _overview(cases),
            "cost": _costs(cases, summary), "evaluator": _evaluator(cases, results, sample)}


def page(data: dict) -> str:
    """The whole file. `<` is written as an escape inside the data, so that no text can end its block."""
    embedded = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    template = (UI_DIR / "page.html").read_text(encoding="utf-8")
    parts = {"/*STYLE*/": (UI_DIR / "app.css").read_text(encoding="utf-8"),
             "/*SCRIPT*/": "\n".join((UI_DIR / name).read_text(encoding="utf-8") for name in SCRIPTS)}
    for marker, text in parts.items():
        template = template.replace(marker, text)
    head, _, tail = template.partition("/*DATA*/")  # last, so that data is never searched for a marker
    return head + embedded + tail


def _leaks(text: str, folders: list) -> str | None:
    """What must not leave this computer, if the page holds it."""
    if holds_key(text.encode("utf-8", "backslashreplace"), configured_key()):
        return "something that looks like an API key"
    lowered = text.lower()
    if any(place in lowered for place in local_places(*folders)):
        return "a path of this computer"
    return None


def _mismatch(results, output: Path, requests: list, rows: dict, traces: dict) -> str | None:
    """Why these inputs do not belong together: one run's figures under another's verdicts is worse than no page."""
    if not isinstance(results, dict) or not isinstance(results.get("summary"), dict):
        return "the results file is not one the evaluator wrote"
    if results.get("profile") != "release":
        return "the results are not a release-profile evaluation: run evaluation/main.py on this output"
    if results.get("output_sha256") != hashlib.sha256(output.read_bytes()).hexdigest():
        return "the evaluator did not judge this output: run evaluation/main.py on it again"
    if results["summary"].get("cases") != len(requests) or "totals" not in results["summary"]:
        return "the evaluator judged other requests: run evaluation/main.py with the same --requests"
    broken = [case_id for case_id, trace in traces.items() if not isinstance(trace, dict)]
    if broken:
        return f"{broken[0]}.json is not a trace"
    wanted = [r["case_id"] for r in requests]
    if not any(case_id in traces for case_id in wanted):
        return "the run folder holds no trace of these requests"
    other = [c for c in wanted if c in traces and c in rows and traces[c].get("final_row") != rows[c]]
    if other:
        return f"the run folder did not write {len(other)} of these rows: {', '.join(other[:5])}"
    return None


def _unsafe_target(target: Path, inputs: list, folders: list) -> str | None:
    if target.suffix.lower() != ".html":
        return "--out must name an .html file"
    if target in inputs or any(target.is_relative_to(folder) for folder in folders):
        return "--out points at an input: the desk never writes over the output, the traces or the dataset"
    return None


def _refuse(why: str) -> int:
    print(f"not written: {why}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    config.utf8_console()
    root = config.CODE_DIR.parent
    parser = argparse.ArgumentParser(description="Build the read-only Campaign Desk page")
    parser.add_argument("--output", default=str(root / "output.csv"), help="the CSV the run wrote")
    parser.add_argument("--runs-dir", default=str(config.CODE_DIR / "runs" / "marketing_requests"),
                        help="the run folder that wrote it")
    parser.add_argument("--eval-json", default=str(config.CODE_DIR / "runs" / "eval" / "results.json"),
                        help="results of evaluation/main.py --json")
    parser.add_argument("--dataset-dir", default=str(root / "dataset"))
    parser.add_argument("--requests", help="request CSV (default: the open requests in the dataset)")
    parser.add_argument("--samples", help="your output for the sample requests, for the sample score")
    parser.add_argument("--out", default=str(config.CODE_DIR / "runs" / "ui" / "index.html"))
    args = parser.parse_args(argv)

    dataset = config.require_dataset(Path(args.dataset_dir).resolve())
    requests_path = Path(args.requests).resolve() if args.requests else dataset / "marketing_requests.csv"
    output, run_dir, evaluated = (Path(p).resolve() for p in (args.output, args.runs_dir, args.eval_json))
    samples = Path(args.samples).resolve() if args.samples else None
    needed = {"output": output, "requests": requests_path, "run folder": run_dir / "cases", "results": evaluated,
              **({"samples": samples} if samples else {})}
    for label, path in needed.items():
        if not path.exists():
            return _refuse(f"{label} not found: {path}")
    target = Path(args.out).resolve()
    unsafe = _unsafe_target(target, [output, requests_path, evaluated, samples], [run_dir, dataset])
    if unsafe:
        return _refuse(unsafe)

    try:
        traces, summary = load_run(run_dir)
        results = json.loads(evaluated.read_text(encoding="utf-8"))
        requests = read_csv(requests_path)[1]
        rows = {r["case_id"]: r for r in read_csv(output)[1]}
        why = _mismatch(results, output, requests, rows, traces)
        if why:
            return _refuse(why)
        store = EvidenceStore(dataset, requests_path if args.requests else None)
        sample = None
        if samples:
            paths = config.resolve_paths(str(dataset), str(output), str(run_dir.parent))
            sample = sample_score_of(store, paths, str(samples), requests_path)
        text = page(collect(store, requests, rows, traces, summary, results, sample))
    except (OSError, ValueError, KeyError, csv.Error) as error:
        return _refuse(f"an input cannot be read ({type(error).__name__}: {error})")
    found = _leaks(text, [dataset, run_dir, output.parent])
    if found:
        return _refuse(f"the page would hold {found}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", errors="backslashreplace", newline="\n")
    print(f"{target}: {len(requests)} cases, {target.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
