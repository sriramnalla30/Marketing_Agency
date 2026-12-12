"""Show the evidence a case would give the planner.

python code/scripts/inspect_case.py case_01 [--summary] [--save]
python code/scripts/inspect_case.py --all --stats
"""
from __future__ import annotations

import argparse
import math
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from campaign_agent import config  # noqa: E402
from campaign_agent.data.dossier import build_dossier, strip_audit, to_json  # noqa: E402
from campaign_agent.data.store import EvidenceStore  # noqa: E402


def summary_lines(dossier: dict, split: str) -> list[str]:
    deliveries = dossier["deliveries"]
    secondaries = [g for d in deliveries for g in d["secondaries"].values()]
    hidden = dossier["audit"]["hidden_after_cutoff"]
    hidden_text = ", ".join(f"{k} {len(v)}" + (f" [{', '.join(v)}]" if v else "") for k, v in hidden.items())
    return [
        f"case_id: {dossier['case_id']} ({split})",
        f"as_of: {dossier['as_of']}   decision_deadline: {dossier['request']['decision_deadline']}",
        f"budget_usd: {dossier['request']['budget_usd']:g}",
        f"scopes: {len(dossier['scopes'])} (eligible {sum(s['eligible'] == 1 for s in dossier['scopes'])})",
        f"ads: {len(dossier['ads'])}",
        f"deliveries: {len(deliveries)}",
        f"outcome_snapshots: {sum(len(g['history']) for d in deliveries for g in d['outcomes'].values())}",
        f"secondary_snapshots: {sum(len(g['history']) for g in secondaries)} "
        f"(latest pending {sum(g['latest']['value_status'] == 'pending' for g in secondaries)})",
        f"video_segments: {sum(len(d['video_segments']) for d in deliveries)}",
        f"ad_limits: {len(dossier['ad_limits'])}",
        f"upcoming_limits: {len(dossier['upcoming_limits'])}",
        f"ab_tests: {len(dossier['ab_tests'])}",
        f"referenced_ids: deliveries {len(dossier['referenced_ids']['deliveries'])}, "
        f"ads {len(dossier['referenced_ids']['ads'])}",
        f"peer: ads {len(dossier['peer']['ads'])}, deliveries {len(dossier['peer']['deliveries'])}",
        f"hidden_after_cutoff: {hidden_text}",
    ]


def stats_lines(store: EvidenceStore) -> list[str]:
    case_ids = store.case_ids("all")
    started = time.perf_counter()
    dossiers = [build_dossier(store, c) for c in case_ids]
    seconds = time.perf_counter() - started

    lines = [f"cases: {len(dossiers)}", f"build_seconds: {seconds:.2f}",
             f"{'dossier size':<28}{'min':>10}{'median':>10}{'p95':>10}{'max':>10}"]
    for label, sizes in (
        ("without audit", [len(to_json(strip_audit(d))) for d in dossiers]),
        ("with audit", [len(to_json(d)) for d in dossiers]),
    ):
        ordered = sorted(sizes)
        row = [ordered[0], statistics.median(ordered), ordered[math.ceil(0.95 * len(ordered)) - 1], ordered[-1]]
        lines.append(f"{'chars ' + label:<28}" + "".join(f"{v:>10.0f}" for v in row))
        lines.append(f"{'approx tokens ' + label:<28}" + "".join(f"{v / 4:>10.0f}" for v in row))
    return lines


def save(dossier: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(to_json(dossier, indent=2) + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Inspect case dossiers")
    parser.add_argument("case_id", nargs="?")
    parser.add_argument("--all", action="store_true", help="every scored and sample case")
    parser.add_argument("--summary", action="store_true", help="counts only")
    parser.add_argument("--stats", action="store_true", help="timing and size over all cases")
    parser.add_argument("--save", action="store_true", help="write the dossier JSON")
    config.add_path_args(parser)
    args = parser.parse_args(argv)
    if bool(args.case_id) == args.all:
        parser.error("give one case_id or --all")
    if args.stats and not args.all:
        parser.error("--stats needs --all")
    if args.output and (args.all or not args.save):
        parser.error("--output needs one case_id and --save")

    # --output here means "where --save writes". The env default is the run's output.csv, so it is ignored.
    paths = config.resolve_paths(args.dataset_dir, args.output, args.runs_dir)
    store = EvidenceStore(config.require_dataset(paths.dataset_dir))

    if args.all:
        if args.save:
            for case_id in store.case_ids("all"):
                save(build_dossier(store, case_id), paths.runs_dir / "dossiers" / f"{case_id}.json")
            print(f"saved: {paths.runs_dir / 'dossiers'}")
        if args.stats or not args.save:
            print("\n".join(stats_lines(store)))
        return 0

    if args.case_id not in store.case_ids("all"):
        print(f"unknown case_id: {args.case_id}", file=sys.stderr)
        return 2
    dossier = build_dossier(store, args.case_id)
    if args.summary:
        print("\n".join(summary_lines(dossier, store.request(args.case_id)["split"])))
    if args.save:
        target = paths.output if args.output else paths.runs_dir / "dossiers" / f"{args.case_id}.json"
        save(dossier, target)
        print(f"saved: {target}")
    if not args.summary and not args.save:
        print(to_json(dossier, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
