"""Evaluator command line.

python code/evaluation/main.py --output FILE --requests FILE [--profile reference] [--json FILE]
python code/evaluation/main.py --output FILE --report --traces RUN_DIR [--samples FILE]
python code/evaluation/main.py --self-test
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from campaign_agent import config  # noqa: E402
from campaign_agent.data.store import EvidenceStore, id_number, read_csv  # noqa: E402
from evaluation import contract, grounding, invariants, recompute, report, terms_audit  # noqa: E402
from evaluation.findings import ERROR, SEVERITIES, Finding  # noqa: E402
from evaluation.mutations import MUTATIONS, build_mutation  # noqa: E402

CHECKS = contract.CHECKS + invariants.CHECKS + recompute.CHECKS + grounding.CHECKS + terms_audit.CHECKS


def _ordered(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (SEVERITIES.index(f.severity), id_number(f.case_id or ""),
                                           CHECKS.index(f.check)))


def evaluate(store: EvidenceStore, output_path, requests: list[dict], profile: str = "submission") -> list[Finding]:
    """The contract, the invariants and the recomputes."""
    output = contract.load_output(Path(output_path))
    findings = contract.check_contract(output, requests, profile)
    findings += invariants.check_invariants(store, output.rows, requests)
    findings += recompute.check_recompute(store, output.rows, requests)
    return _ordered(findings)


def review(store: EvidenceStore, output_path, requests: list[dict], profile: str = "submission",
           traces: dict | None = None) -> list[Finding]:
    """Every level. Our own output is also read for its words (L3) and, with its traces, audited against the booking
    terms the run accepted (T1)."""
    findings = evaluate(store, output_path, requests, profile)
    if profile == "submission":
        rows = contract.load_output(Path(output_path)).rows
        findings += grounding.check_grounding(store, rows, requests, traces)
        if traces is not None:
            findings += terms_audit.check_terms(rows, requests, traces)
    return _ordered(findings)


def summarise(findings: list[Finding], requests: list[dict], not_run: tuple = ()) -> dict:
    checks = {name: dict.fromkeys(SEVERITIES, 0) for name in CHECKS}
    for finding in findings:
        checks[finding.check][finding.severity] += 1
    failing = {f.case_id for f in findings if f.severity == ERROR}
    case_ids = [r["case_id"] for r in requests]
    if None in failing:  # a file that cannot be read has no case that passes
        failing.update(case_ids)
    return {
        "cases": len(case_ids),
        "cases_passing": sum(c not in failing for c in case_ids),
        "file_errors": sum(f.severity == ERROR and f.case_id is None for f in findings),
        "totals": {s: sum(c[s] for c in checks.values()) for s in SEVERITIES},
        "checks": checks,
        "not_run": list(not_run),
    }


def report_lines(summary: dict, findings: list[Finding]) -> list[str]:
    lines = [f"{'check':<22}{'error':>7}{'warning':>9}{'info':>6}"]
    lines += [f"{name:<22}  not run" if name in summary["not_run"] else
              f"{name:<22}{c['error']:>7}{c['warning']:>9}{c['info']:>6}" for name, c in summary["checks"].items()]
    totals = summary["totals"]
    lines.append(f"cases passing: {summary['cases_passing']}/{summary['cases']}   "
                 f"file-level errors: {summary['file_errors']}")
    lines.append(f"errors: {totals['error']}   warnings: {totals['warning']}   info: {totals['info']}")
    lines.append("top findings:" if findings else "top findings: none")
    lines += [f"  {f.severity:<8}{f.case_id or 'file':<10}{f.check}: {f.message}" for f in findings[:10]]
    return lines


def self_test(store: EvidenceStore, dataset_dir: Path) -> int:
    sample_output = dataset_dir / "sample_output.csv"
    requests = read_csv(dataset_dir / "sample_marketing_requests.csv")[1]
    caught = 0
    with tempfile.TemporaryDirectory() as temp:
        baseline = evaluate(store, build_mutation(None, sample_output, store, temp), requests, "submission")
        baseline_errors = sum(f.severity == ERROR for f in baseline)
        print(f"baseline (unchanged LF rewrite of the samples): {baseline_errors} errors")
        for mutation in MUTATIONS:
            path = build_mutation(mutation, sample_output, store, temp)
            findings = evaluate(store, path, requests, mutation.profile)
            hit = any(f.severity == ERROR and f.check.split("_")[0] == mutation.expected for f in findings)
            caught += hit
            print(f"  {'caught' if hit else 'MISSED':<8}{mutation.expected:<4}{mutation.name}")
    print(f"{caught}/{len(MUTATIONS)} mutations caught")
    return 0 if caught == len(MUTATIONS) and not baseline_errors else 1


def main(argv: list[str] | None = None) -> int:
    config.utf8_console()

    parser = argparse.ArgumentParser(description="Evaluate an output.csv")
    config.add_path_args(parser)  # --output is the file being evaluated
    parser.add_argument("--requests", help="request CSV (default: the scored requests in the dataset)")
    parser.add_argument("--profile", choices=("submission", "reference"), default="submission")
    parser.add_argument("--json", help="results file (default: <runs-dir>/eval/results.json)")
    parser.add_argument("--self-test", action="store_true", help="check that broken copies of the samples are caught")
    parser.add_argument("--traces", help="run folder that wrote the output: adds the audit of the booking terms")
    parser.add_argument("--report", action="store_true", help="write evaluation.md and usage_report.md")
    parser.add_argument("--report-dir", help="where the reports go (default: code/evaluation)")
    parser.add_argument("--samples", help="your output for the sample requests, scored against the reference")
    args = parser.parse_args(argv)

    paths = config.resolve_paths(args.dataset_dir, args.output, args.runs_dir)
    if args.samples and not Path(args.samples).is_file():
        print(f"samples file not found: {args.samples}", file=sys.stderr)
        return 2
    given = Path(args.requests).resolve() if args.requests else None
    store = EvidenceStore(config.require_dataset(paths.dataset_dir), given if given and given.is_file() else None)
    if args.self_test:
        return self_test(store, paths.dataset_dir)

    requests_path = Path(args.requests).resolve() if args.requests else paths.dataset_dir / "marketing_requests.csv"
    for label, path in (("output", paths.output), ("requests", requests_path)):
        if not path.is_file():
            print(f"{label} file not found: {path}", file=sys.stderr)
            return 2

    requests = read_csv(requests_path)[1]
    run_dir = Path(args.traces).resolve() if args.traces else None
    if args.report and not (run_dir and (run_dir / "cases").is_dir()):
        print("--report needs --traces: the folder of the run that wrote the output", file=sys.stderr)
        return 2
    try:
        traces, summary_of_run = report.load_run(run_dir) if run_dir else (None, {})
    except ValueError as error:
        print(f"the run folder cannot be read: {error}", file=sys.stderr)
        return 2
    findings = review(store, paths.output, requests, args.profile, traces)
    not_run = ()
    if args.profile != "submission":
        not_run = grounding.CHECKS + terms_audit.CHECKS
    elif traces is None:
        not_run = terms_audit.CHECKS
    summary = summarise(findings, requests, not_run)
    print(f"profile:  {args.profile}\noutput:   {paths.output}\nrequests: {requests_path}")
    print("\n".join(report_lines(summary, findings)))

    results = Path(args.json).resolve() if args.json else paths.runs_dir / "eval" / "results.json"
    results.parent.mkdir(parents=True, exist_ok=True)
    document = {"profile": args.profile, "output": str(paths.output), "requests": str(requests_path),
                "output_sha256": hashlib.sha256(paths.output.read_bytes()).hexdigest(),
                "summary": summary, "findings": [f.to_dict() for f in findings]}
    results.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", errors="backslashreplace",
                      newline="\n")
    print(f"results:  {results}")
    if args.report:
        target = Path(args.report_dir).resolve() if args.report_dir else config.CODE_DIR / "evaluation"
        score = report.sample_score_of(store, paths, args.samples, requests_path)
        written = report.write_reports(target, paths.output, requests, findings, summary, traces, summary_of_run, score)
        print("reports:  " + ", ".join(str(p) for p in written))
    return 1 if summary["totals"][ERROR] else 0


if __name__ == "__main__":
    sys.exit(main())
