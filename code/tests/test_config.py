"""Path resolution (Amendment 5): flag, then environment variable, then repository layout."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from campaign_agent import config

CODE_DIR = Path(__file__).resolve().parents[1]


def clean_env():
    env = dict(os.environ)
    for name in ("DATASET_DIR", "OUTPUT_PATH", "RUNS_DIR"):
        env.pop(name, None)
    return env


def test_flag_beats_env_beats_default(tmp_path):
    env = {"DATASET_DIR": str(tmp_path / "from_env"), "OUTPUT_PATH": str(tmp_path / "env.csv")}
    paths = config.resolve_paths(dataset_dir=str(tmp_path / "from_flag"), env=env)
    assert paths.dataset_dir == (tmp_path / "from_flag").resolve()
    assert paths.output == (tmp_path / "env.csv").resolve()
    assert paths.runs_dir == CODE_DIR / "runs"


def test_defaults_use_repository_layout():
    paths = config.resolve_paths(env={})
    assert paths.dataset_dir == CODE_DIR.parent / "dataset"
    assert paths.output == CODE_DIR.parent / "output.csv"


def test_missing_dataset_message_names_the_flag(tmp_path):
    with pytest.raises(SystemExit) as excinfo:
        config.require_dataset(tmp_path)
    assert "--dataset-dir" in str(excinfo.value)
    assert "DATASET_DIR" in str(excinfo.value)


def test_runs_from_a_copy_of_code_without_repository_layout(tmp_path, dataset_dir):
    copy = tmp_path / "unzipped"
    shutil.copytree(CODE_DIR, copy, ignore=shutil.ignore_patterns("__pycache__", "runs", ".pytest_cache"))

    def run(*args):
        return subprocess.run(
            [sys.executable, "main.py", *args], cwd=copy, env=clean_env(), capture_output=True, text=True
        )

    ok = run("--dataset-dir", str(dataset_dir))
    assert ok.returncode == 0, ok.stderr
    assert "not implemented yet" in ok.stdout

    missing = run()
    assert missing.returncode != 0
    assert "--dataset-dir" in missing.stderr


@pytest.mark.parametrize("command", [
    ["evaluation/main.py", "--self-test"],
    ["scripts/inspect_case.py", "case_01", "--summary"],
])
def test_other_entry_points_run_from_a_copy_of_code(tmp_path, dataset_dir, command):
    copy = tmp_path / "unzipped"
    shutil.copytree(CODE_DIR, copy, ignore=shutil.ignore_patterns("__pycache__", "runs", ".pytest_cache"))
    result = subprocess.run([sys.executable, *command, "--dataset-dir", str(dataset_dir)],
                            cwd=copy, env=clean_env(), capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
