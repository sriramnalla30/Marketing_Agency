"""Where things live. Flag first, then environment variable, then the repository layout."""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from .data.store import REQUEST_FILES, TABLES

# code/ in the repository, or the folder a release bundle was extracted into.
CODE_DIR = Path(__file__).resolve().parents[1]

ENV_DATASET_DIR = "DATASET_DIR"
ENV_OUTPUT_PATH = "OUTPUT_PATH"
ENV_RUNS_DIR = "RUNS_DIR"


@dataclass(frozen=True)
class Paths:
    dataset_dir: Path
    output: Path
    runs_dir: Path


def add_path_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dataset-dir", help=f"campaign dataset folder (env {ENV_DATASET_DIR})")
    parser.add_argument("--output", help=f"output CSV path (env {ENV_OUTPUT_PATH})")
    parser.add_argument("--runs-dir", help=f"folder for run artefacts (env {ENV_RUNS_DIR})")


def resolve_paths(
    dataset_dir: str | None = None,
    output: str | None = None,
    runs_dir: str | None = None,
    env: Mapping[str, str] | None = None,
) -> Paths:
    env = os.environ if env is None else env

    def pick(flag: str | None, name: str, default: Path) -> Path:
        value = flag or env.get(name)
        return Path(value).resolve() if value else default

    return Paths(
        dataset_dir=pick(dataset_dir, ENV_DATASET_DIR, CODE_DIR.parent / "dataset"),
        output=pick(output, ENV_OUTPUT_PATH, CODE_DIR.parent / "output.csv"),
        runs_dir=pick(runs_dir, ENV_RUNS_DIR, CODE_DIR / "runs"),
    )


def require_dataset(dataset_dir: Path) -> Path:
    needed = [f"{table}.sqlite" for table in TABLES] + [filename for _, filename in REQUEST_FILES]
    missing = [name for name in needed if not (dataset_dir / name).is_file()]
    if not any((dataset_dir / "campaign_briefs").glob("*.md")):
        missing.append("campaign_briefs/*.md")
    if missing:
        raise SystemExit(f"dataset not found or incomplete at {dataset_dir} (missing {', '.join(missing[:3])}). "
                         f"Pass --dataset-dir or set {ENV_DATASET_DIR}.")
    return dataset_dir


def utf8_console() -> None:
    """Make printing safe on a legacy Windows console and with half-formed characters in model text."""
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
