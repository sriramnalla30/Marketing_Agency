"""Entry point of the campaign agent.

python code/main.py                        plan every scored request and write output.csv at the repository root
python code/main.py --dry-run              the same without a model, written under code/runs/
python code/main.py --cases case_01,...    part of the requests, written under code/runs/<run-id>/

Exit code 0: done. 1: at least one case was withheld after an error or planned with a failed model call; the
output.csv at the repository root is then left as it was (--resume plans those cases again, --accept-partial writes
it anyway). 2: the run could not start, was stopped or crashed.
"""
from __future__ import annotations

import argparse
import math
import os
import re
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from campaign_agent import config  # noqa: E402
from campaign_agent.creative.media import MediaLibrary, tools_missing  # noqa: E402
from campaign_agent.data.store import EvidenceStore, read_csv  # noqa: E402
from campaign_agent.llm.cache import DiskCache  # noqa: E402
from campaign_agent.llm.client import FatalLLMError, LLMClient, OpenAIBackend  # noqa: E402
from campaign_agent.llm.dry import dry_client  # noqa: E402
from campaign_agent.llm.env import ConfigError, load_settings, require_live  # noqa: E402
from campaign_agent.output.writer import write_output  # noqa: E402
from campaign_agent.runner import run  # noqa: E402

CASE_ID = re.compile(r"[A-Za-z0-9_\-]+")  # it names a trace file


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Campaign allocation agent")
    config.add_path_args(parser)
    parser.add_argument("--requests", help="request CSV (default: the scored requests in the dataset)")
    parser.add_argument("--cases", help="only these case IDs, comma separated")
    parser.add_argument("--limit", type=int, help="only the first N of the requests")
    parser.add_argument("--run-id", help="name of the folder under the runs directory")
    parser.add_argument("--resume", action="store_true", help="keep the finished cases of this run, plan the rest")
    parser.add_argument("--no-cache", action="store_true", help="ask the model again instead of reading the cache")
    parser.add_argument("--dry-run", action="store_true", help="no model and no key: the drafted plans only")
    parser.add_argument("--concurrency", type=int, help="cases planned at once")
    parser.add_argument("--accept-partial", action="store_true",
                        help="write the repository output.csv even if some cases were withheld or degraded")
    return parser.parse_args(argv)


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _unplannable(rows: list) -> str | None:
    """Why a request cannot be planned, found before anything is paid for."""
    for number, row in enumerate(rows, 1):
        case_id = row.get("case_id") or ""
        if not CASE_ID.fullmatch(case_id):
            return f"row {number}: case_id {case_id!r} is not a plain identifier"
        try:
            budget = float(row.get("budget_usd") or "")
        except ValueError:
            budget = math.nan
        if not (math.isfinite(budget) and budget >= 0):
            return f"row {number} ({case_id}): budget_usd is not a usable amount"
    return None


def _same(first: Path, second: Path) -> bool:
    return os.path.normcase(first) == os.path.normcase(second)


def deliver(result, run_dir: Path, target: Path, protected: Path, accept_partial: bool) -> str | None:
    """Writes the run's own copy, then the asked-for file. The submission file is never replaced by a run in which
    a case was withheld or a model call got no answer. Returns why it was left alone, or None."""
    own = run_dir / "output.csv"
    write_output(own, result.rows)
    if _same(target, own):
        return None
    withheld, degraded = len(result.summary["errors"]), len(result.summary["degraded"])
    if _same(target, protected) and (withheld or degraded) and not accept_partial:
        return (f"{target.name} was not replaced: {withheld} case(s) withheld after an error, {degraded} planned with "
                f"a failed model call. The rows are in {own}. Run again with --resume, or pass --accept-partial.")
    write_output(target, result.rows)
    return None


def main(argv: list[str] | None = None) -> int:
    config.utf8_console()
    args = _arguments(argv)
    paths = config.resolve_paths(args.dataset_dir, args.output, args.runs_dir)
    try:
        config.require_dataset(paths.dataset_dir)
    except SystemExit as error:
        return _fail(str(error))

    # An empty value (an unset shell variable) must never be read as "everything".
    if args.requests is not None and not args.requests.strip():
        return _fail("--requests was given but names no file")
    wanted = None if args.cases is None else {c.strip() for c in args.cases.split(",") if c.strip()}
    if wanted is not None and not wanted:
        return _fail("--cases was given but names no case")

    requests_file = Path(args.requests).resolve() if args.requests else paths.dataset_dir / "marketing_requests.csv"
    if not requests_file.is_file():
        return _fail(f"requests file not found: {requests_file}")
    try:
        rows = read_csv(requests_file)[1]
        problem = _unplannable(rows)
        if problem:
            return _fail(f"{requests_file.name}: {problem}")
        store = EvidenceStore(paths.dataset_dir, requests_file=requests_file if args.requests else None)
        listed = list(dict.fromkeys(row["case_id"] for row in rows))
    except (KeyError, ValueError) as error:
        return _fail(f"the requests file could not be read ({type(error).__name__}: {error})")

    case_ids = listed
    if wanted is not None:
        unknown = sorted(wanted - set(listed))
        if unknown:
            return _fail(f"not in {requests_file.name}: {', '.join(unknown[:5])}. Pass --requests for another file.")
        case_ids = [c for c in listed if c in wanted]
    if args.limit is not None:
        case_ids = case_ids[:max(args.limit, 0)]
    if not case_ids:
        return _fail("there is nothing to plan")

    part = args.cases is not None or args.limit is not None  # its traces must not overwrite a full run's
    run_id = args.run_id or requests_file.stem + ("-part" if part else "") + ("-dry" if args.dry_run else "")
    if Path(run_id).name != run_id or run_id in (".", ".."):
        return _fail("--run-id must be a plain folder name")
    run_dir = paths.runs_dir / run_id

    # output.csv at the repository root is what gets submitted: only a whole live run may write it.
    final = config.CODE_DIR.parent / "output.csv"
    whole = not (args.dry_run or args.requests or part)
    if args.output or os.environ.get(config.ENV_OUTPUT_PATH):
        output = paths.output
    else:
        output = final if whole else run_dir / "output.csv"
    if not whole and _same(output, final):
        return _fail("output.csv at the repository root is written only by a full live run")

    media = None
    if args.dry_run:
        client, concurrency = dry_client(), args.concurrency or 1
    else:
        try:
            settings = load_settings()
            require_live(settings)
            backend = OpenAIBackend(settings)
        except (ConfigError, ValueError) as error:
            return _fail(str(error))
        missing = tools_missing()
        if missing:  # without them every picture would be "unreadable" and money would be withheld for it
            return _fail(f"install {', '.join(missing)} (pip install -r code/requirements.txt)")
        absent = store.missing_media()
        if absent:
            return _fail(f"{len(absent)} media files that ads name are not in the dataset, e.g. {absent[0]}")
        client = LLMClient(backend, settings, DiskCache(paths.runs_dir / "llm_cache"),
                           read_cache=not args.no_cache)
        media = MediaLibrary(paths.dataset_dir, paths.runs_dir / "media_cache")
        concurrency = args.concurrency or settings.max_concurrency

    try:
        result = run(store, case_ids, client, run_dir=run_dir, media=media, resume=args.resume,
                     concurrency=concurrency)
        kept_back = deliver(result, run_dir, output, final, args.accept_partial)
    except FatalLLMError as error:
        return _fail(f"stopped: {error}. Finished cases are kept; run again with --resume.")
    except Exception:
        traceback.print_exc()
        return _fail("the run crashed. Finished cases are kept; run again with --resume.")

    s = result.summary
    print(f"rows:     {s['rows']} ({s['resumed']} resumed)")
    print(f"stages:   {s['stages']}")
    print(f"calls:    {s['calls']} ({s['cached_calls']} cached, {s['vision_calls']} with pictures)")
    print(f"tokens:   {s['input_tokens']} in, {s['output_tokens']} out")
    unpriced = f" plus {s['unpriced_calls']} unpriced calls" if s["unpriced_calls"] else ""
    print(f"cost:     ${s['cost_usd']:.4f}{unpriced}")
    print(f"unverified creative checks: {s['unverified_checks']}   warnings: {s['warnings']}")
    print(f"output:   {run_dir / 'output.csv' if kept_back else output}")
    print(f"traces:   {run_dir / 'cases'}")
    for label, ids in (("withheld after an error", s["errors"]), ("planned with a failed model call", s["degraded"])):
        if ids:
            print(f"{label} ({len(ids)}): {', '.join(ids[:10])}{' ...' if len(ids) > 10 else ''}", file=sys.stderr)
    if kept_back:
        print(kept_back, file=sys.stderr)
    return 1 if s["errors"] or s["degraded"] else 0


if __name__ == "__main__":
    sys.exit(main())
