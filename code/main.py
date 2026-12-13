"""Entry point of the campaign agent.

python code/main.py                        plan every scored request and write output.csv at the repository root
python code/main.py --dry-run              the same without a model, written under code/runs/
python code/main.py --cases case_01,...    part of the requests, written under code/runs/<run-id>/

Exit code 0: done. 1: at least one case was withheld after an error. 2: the run could not start or was stopped.
"""
from __future__ import annotations

import argparse
import os
import sys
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
    return parser.parse_args(argv)


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    config.utf8_console()
    args = _arguments(argv)
    paths = config.resolve_paths(args.dataset_dir, args.output, args.runs_dir)
    config.require_dataset(paths.dataset_dir)

    requests_file = Path(args.requests).resolve() if args.requests else paths.dataset_dir / "marketing_requests.csv"
    if not requests_file.is_file():
        return _fail(f"requests file not found: {requests_file}")
    try:
        store = EvidenceStore(paths.dataset_dir, requests_file=requests_file if args.requests else None)
        listed = list(dict.fromkeys(row["case_id"] for row in read_csv(requests_file)[1]))
    except (KeyError, ValueError) as error:
        return _fail(f"the requests file could not be read ({type(error).__name__}: {error})")

    case_ids = listed
    if args.cases:
        wanted = {c.strip() for c in args.cases.split(",") if c.strip()}
        unknown = sorted(wanted - set(listed))
        if unknown:
            return _fail(f"not in {requests_file.name}: {', '.join(unknown[:5])}. Pass --requests for another file.")
        case_ids = [c for c in listed if c in wanted]
    if args.limit is not None:
        case_ids = case_ids[:max(args.limit, 0)]
    if not case_ids:
        return _fail("there is nothing to plan")

    run_id = args.run_id or requests_file.stem + ("-dry" if args.dry_run else "")
    if Path(run_id).name != run_id or run_id in (".", ".."):
        return _fail("--run-id must be a plain folder name")
    run_dir = paths.runs_dir / run_id

    # output.csv at the repository root is what gets submitted: only a whole live run may write it.
    final = config.CODE_DIR.parent / "output.csv"
    whole = not (args.dry_run or args.requests or args.cases or args.limit is not None)
    if args.output or os.environ.get(config.ENV_OUTPUT_PATH):
        output = paths.output
    else:
        output = final if whole else run_dir / "output.csv"
    if not whole and os.path.normcase(output) == os.path.normcase(final):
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
        client = LLMClient(backend, settings, DiskCache(paths.runs_dir / "llm_cache"),
                           read_cache=not args.no_cache)
        media = MediaLibrary(paths.dataset_dir, paths.runs_dir / "media_cache")
        concurrency = args.concurrency or settings.max_concurrency

    try:
        result = run(store, case_ids, client, run_dir=run_dir, media=media, resume=args.resume,
                     concurrency=concurrency)
    except FatalLLMError as error:
        return _fail(f"stopped: {error}. Finished cases are kept; run again with --resume.")
    write_output(output, result.rows)

    s = result.summary
    print(f"rows:     {s['rows']} ({s['resumed']} resumed)")
    print(f"stages:   {s['stages']}")
    print(f"calls:    {s['calls']} ({s['cached_calls']} cached, {s['vision_calls']} with pictures)")
    print(f"tokens:   {s['input_tokens']} in, {s['output_tokens']} out")
    unpriced = f" plus {s['unpriced_calls']} unpriced calls" if s["unpriced_calls"] else ""
    print(f"cost:     ${s['cost_usd']:.4f}{unpriced}")
    print(f"unverified creative checks: {s['unverified_checks']}   warnings: {s['warnings']}")
    print(f"output:   {output}")
    print(f"traces:   {run_dir / 'cases'}")
    if s["errors"]:
        print(f"withheld after an error: {', '.join(s['errors'][:10])}", file=sys.stderr)
    return 1 if s["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
