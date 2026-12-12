"""Where things live. Flag first, then environment variable, then the repository layout."""
from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

# code/ in the repository, or the folder code.zip was extracted into.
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
    parser.add_argument("--dataset-dir", help=f"challenge dataset folder (env {ENV_DATASET_DIR})")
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
    if not (dataset_dir / "case_scopes.sqlite").is_file():
        raise SystemExit(f"dataset not found at {dataset_dir}. Pass --dataset-dir or set {ENV_DATASET_DIR}.")
    return dataset_dir
