"""Builds campaign-desk.zip and proves it runs from a clean folder.

python code/scripts/package.py --run-dir code/runs/marketing_requests

Stages only the application and the traces of a finished batch run into release-stage/, refuses anything that looks
like a key or a local path, zips the stage, then extracts it elsewhere and does a dry run there. No model.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from campaign_agent import config  # noqa: E402
from campaign_agent.data.store import read_csv  # noqa: E402
from campaign_agent.llm.env import load_settings  # noqa: E402

TOP_FILES = ("README.md", "main.py", "requirements.txt", ".env.example", "pytest.ini")
FOLDERS = ("campaign_agent", "evaluation", "prompts", "scripts", "tests", "demo")
SKIPPED = {"__pycache__", ".pytest_cache"}
# What a folder of the application is made of. Anything else found there is left behind.
ALLOWED = {"campaign_agent": {".py"}, "evaluation": {".py", ".md"}, "prompts": {".txt", ".md"},
           "scripts": {".py", ".html", ".js", ".css"}, "tests": {".py", ".json"}, "demo": {".json"}}
REPORTS = {"evaluation.md", "usage_report.md"}
NEVER = {".log", ".sqlite", ".db", ".zip", ".pem", ".key"}  # suffixes that are not part of the application
MARKER = ".staged-by-package"  # only a folder holding this is ever cleared
# A real key has a long unbroken tail; "sk-test-never-written" in the tests does not.
KEYS = re.compile("sk-" + r"(?:(?:air|ant|proj|svcacct|or-v1)-[A-Za-z0-9_\-]{8,}|[A-Za-z0-9]{24,})")


def _private(path: Path) -> bool:
    """An environment file, a log or a database: never staged, wherever it lies."""
    name = path.name.lower()
    return ((name.startswith(".env") and name != ".env.example") or name == "log.txt" or path.suffix.lower() in NEVER)


def configured_key() -> str:
    """The key the agent would use, so that a file holding it is refused whatever its shape. Never printed."""
    return load_settings().api_key


def holds_key(data: bytes, key: str) -> bool:
    if KEYS.search(data.decode("utf-8", "replace")):
        return True
    return len(key) >= 8 and any(key.encode(encoding) in data for encoding in ("utf-8", "utf-16-le", "utf-16-be"))


def local_places(*more: Path) -> set[str]:
    """How a file may spell this computer's home folder, this repository or the folders given, lower-cased.
    The drive is left off, so that D:/..., /d/... and /mnt/d/... are all found."""
    forms: set[str] = set()
    for place in (Path.home(), config.CODE_DIR.parent, *more):
        if len(Path(place).parts) < 3:  # a root, or a folder right under it, names nobody
            continue
        tail = Path(place).as_posix().removeprefix(Path(place).drive)
        forms |= {tail, tail.replace("/", "\\"), tail.replace("/", "\\\\")}
    return {form.lower() for form in forms}


def _belongs(path: Path, relative: Path) -> bool:
    folder, suffix = relative.parts[0], path.suffix.lower()
    if _private(path) or any(part in SKIPPED or part.startswith(".") for part in relative.parts):
        return False
    if suffix not in ALLOWED[folder]:
        return False
    if folder == "evaluation" and suffix == ".md":
        return path.name in REPORTS
    return not (folder == "tests" and suffix == ".json" and relative.parts[1] != "fixtures")


def stage(code_dir: Path, run_dir: Path, stage_dir: Path) -> list[str]:
    """Copies what the bundle holds into stage_dir and returns the staged paths."""
    code_dir, run_dir, stage_dir = Path(code_dir), Path(run_dir), Path(stage_dir)
    traces = sorted((run_dir / "cases").glob("*.json"))
    if not traces:
        raise SystemExit(f"no traces under {run_dir / 'cases'}: run the agent first")
    if stage_dir.exists():
        if any(stage_dir.iterdir()) and not (stage_dir / MARKER).is_file() and stage_dir.name != "release-stage":
            raise SystemExit(f"{stage_dir} is not a staging folder; it is left as it is")
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True)

    wanted = [code_dir / name for name in TOP_FILES]
    for folder in FOLDERS:
        wanted += [path for path in (code_dir / folder).rglob("*")
                   if path.is_file() and _belongs(path, path.relative_to(code_dir))]
    staged = []
    for source in wanted:
        if not source.is_file():
            continue
        name = source.relative_to(code_dir).as_posix()
        target = stage_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        staged.append(name)
    (stage_dir / "traces").mkdir(exist_ok=True)
    for trace in traces:
        shutil.copyfile(trace, stage_dir / "traces" / trace.name)
        staged.append(f"traces/{trace.name}")
    (stage_dir / MARKER).write_text("", encoding="utf-8")
    return sorted(staged)


def unfinished(code_dir: Path, run_dir: Path, dataset_dir: Path, output: Path) -> list[str]:
    """Why this run must not be released yet: a case without a sound trace, a row the traces did not write, or a
    report that is missing or older than the output."""
    wanted = [r["case_id"] for r in read_csv(Path(dataset_dir) / "marketing_requests.csv")[1]]
    found = [f"{name}: missing from code/" for name in TOP_FILES if not (Path(code_dir) / name).is_file()]
    found += [] if output.is_file() else [f"{output.name}: not written; finish the run first"]
    rows = {r["case_id"]: r for r in read_csv(output)[1]} if output.is_file() else {}
    missing, unsound, changed = [], [], []
    for case_id in wanted:
        path = Path(run_dir) / "cases" / f"{case_id}.json"
        if not path.is_file():
            missing.append(case_id)
            continue
        try:
            trace = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            trace = {"error": "unreadable"}
        if trace.get("error") or trace.get("degraded"):
            unsound.append(case_id)
        elif rows and trace.get("final_row") != rows.get(case_id):
            changed.append(case_id)
    for what, cases in (("have no trace", missing), ("were planned with an error or without a model answer", unsound),
                        ("have a row that their trace did not write", changed)):
        if cases:
            found.append(f"{len(cases)} cases {what}: {', '.join(cases[:5])}")
    for name in ("evaluation.md", "usage_report.md"):
        report = Path(code_dir) / "evaluation" / name
        if not report.is_file() or not report.stat().st_size:
            found.append(f"evaluation/{name}: empty; run the evaluator with --report")
        elif output.is_file() and report.stat().st_mtime < output.stat().st_mtime:
            found.append(f"evaluation/{name}: older than {output.name}; run the evaluator with --report again")
    return found


def _staged_files(stage_dir: Path) -> list[Path]:
    return sorted(p for p in Path(stage_dir).rglob("*") if p.is_file() and p.name != MARKER)


def problems_in(stage_dir: Path, key: str = "") -> list[str]:
    """Files that must not be shared as they are. The message never repeats what was found."""
    places = local_places()
    found = []
    for path in _staged_files(stage_dir):
        name = path.relative_to(stage_dir).as_posix()
        data = path.read_bytes()
        if holds_key(data, key):
            found.append(f"{name}: holds something that looks like an API key")
        text = data.decode("utf-8", "replace").lower()
        if any(place in text for place in places):
            found.append(f"{name}: holds a path of this computer")
    return found


def make_zip(stage_dir: Path, zip_path: Path) -> None:
    Path(zip_path).unlink(missing_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in _staged_files(stage_dir):
            archive.write(path, path.relative_to(stage_dir).as_posix())


def verify(zip_path: Path, dataset_dir: Path) -> int:
    """Extracts the zip into a clean folder, does the README's run without a model, and returns the row count."""
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary) / "code"
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(folder)
        environment = {k: v for k, v in os.environ.items() if k not in ("DATASET_DIR", "OUTPUT_PATH", "RUNS_DIR")}
        environment["CAMPAIGN_AGENT_OFFLINE"] = "1"
        done = subprocess.run([sys.executable, "-B", "main.py", "--dry-run", "--dataset-dir", str(dataset_dir)],
                              cwd=folder, env=environment, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=900, check=False)
        if done.returncode != 0:
            raise SystemExit(f"the extracted application did not run:\n{done.stderr[-1500:]}")
        output = folder / "runs" / "marketing_requests-dry" / "output.csv"
        with open(output, newline="", encoding="utf-8") as stream:
            return sum(1 for _ in csv.DictReader(stream))


def main(argv: list[str] | None = None) -> int:
    config.utf8_console()
    root = config.CODE_DIR.parent
    parser = argparse.ArgumentParser(description="Build and check campaign-desk.zip")
    parser.add_argument("--run-dir", default=str(config.CODE_DIR / "runs" / "marketing_requests"),
                        help="the finished batch run to bundle")
    parser.add_argument("--stage", default=str(root / "release-stage"))
    parser.add_argument("--zip", default=str(root / "campaign-desk.zip"))
    parser.add_argument("--dataset-dir", default=str(root / "dataset"))
    parser.add_argument("--output", default=str(root / "output.csv"), help="the plan CSV the traces wrote")
    args = parser.parse_args(argv)

    Path(args.zip).unlink(missing_ok=True)  # an older archive must not survive a refusal and be shared
    waiting = unfinished(config.CODE_DIR, Path(args.run_dir), Path(args.dataset_dir), Path(args.output))
    if waiting:
        print("not packaged:\n  " + "\n  ".join(waiting), file=sys.stderr)
        return 1

    staged = stage(config.CODE_DIR, Path(args.run_dir), Path(args.stage))
    problems = problems_in(Path(args.stage), configured_key())
    if problems:
        shutil.rmtree(args.stage)  # a refused stage must not be left where it could be zipped by hand
        print("not packaged:\n  " + "\n  ".join(problems[:20]), file=sys.stderr)
        return 1
    make_zip(Path(args.stage), Path(args.zip))
    try:
        rows = verify(Path(args.zip), Path(args.dataset_dir).resolve())
    except BaseException:
        Path(args.zip).unlink(missing_ok=True)  # an archive that does not run must not be left to share
        raise
    size = Path(args.zip).stat().st_size / 1e6
    print(f"{args.zip}: {len(staged)} files, {size:.1f} MB")
    print(f"clean-folder dry run: {rows} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
