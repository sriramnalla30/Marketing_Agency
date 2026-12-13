"""Path resolution (Amendment 5): flag, then environment variable, then repository layout."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from campaign_agent import config
from campaign_agent.llm import env
from campaign_agent.llm.client import OpenAIBackend

CODE_DIR = Path(__file__).resolve().parents[1]
# Secrets and generated files. A test that copied .env would leave the API key in the temp folder.
NEVER_COPIED = ("__pycache__", "runs", ".pytest_cache", ".cache", ".env", ".env.local")


def copy_code(source, destination):
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns(*NEVER_COPIED))


def clean_env():
    env = dict(os.environ)
    for name in ("DATASET_DIR", "OUTPUT_PATH", "RUNS_DIR"):
        env.pop(name, None)
    return env


def test_copies_of_code_leave_secrets_behind(tmp_path):
    source = tmp_path / "code"
    source.mkdir()
    for name in (".env", ".env.example", "main.py"):
        (source / name).write_text("placeholder", encoding="utf-8")
    copy_code(source, tmp_path / "copy")
    assert sorted(p.name for p in (tmp_path / "copy").iterdir()) == [".env.example", "main.py"]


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
    copy_code(CODE_DIR, copy)

    def run(*args):
        return subprocess.run(
            [sys.executable, "main.py", *args], cwd=copy, env=clean_env(), capture_output=True, text=True
        )

    ok = run("--dataset-dir", str(dataset_dir), "--dry-run", "--limit", "1")
    assert ok.returncode == 0, ok.stderr
    assert (copy / "runs" / "marketing_requests-part-dry" / "output.csv").is_file()

    live = run("--dataset-dir", str(dataset_dir))  # the copy holds no .env and the suite is offline
    assert live.returncode == 2 and not (copy.parent / "output.csv").exists()

    missing = run()
    assert missing.returncode != 0
    assert "--dataset-dir" in missing.stderr


@pytest.mark.parametrize("command", [
    ["evaluation/main.py", "--self-test"],
    ["scripts/inspect_case.py", "case_01", "--summary"],
])
def test_other_entry_points_run_from_a_copy_of_code(tmp_path, dataset_dir, command):
    copy = tmp_path / "unzipped"
    copy_code(CODE_DIR, copy)
    result = subprocess.run([sys.executable, *command, "--dataset-dir", str(dataset_dir)],
                            cwd=copy, env=clean_env(), capture_output=True, text=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr


def test_an_incomplete_dataset_is_explained_at_start(tmp_path, dataset_dir):
    for path in dataset_dir.glob("*.*"):
        if path.is_file():
            shutil.copy(path, tmp_path / path.name)  # everything except the briefs folder
    with pytest.raises(SystemExit) as excinfo:
        config.require_dataset(tmp_path)
    assert "campaign_briefs" in str(excinfo.value)


def test_entry_point_prints_non_ascii_paths_to_a_legacy_console(tmp_path, dataset_dir):
    env = {**clean_env(), "PYTHONIOENCODING": "cp1252"}
    result = subprocess.run(
        [sys.executable, "main.py", "--dataset-dir", str(dataset_dir), "--output", str(tmp_path / "план.csv"),
         "--runs-dir", str(tmp_path / "runs"), "--dry-run", "--limit", "1"],
        cwd=CODE_DIR, env=env, capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert "план.csv" in result.stdout.decode("utf-8")


def test_no_test_can_reach_a_paid_model():
    """The suite runs offline: the live client cannot be built, here or in a process a test starts."""
    assert os.environ.get("CAMPAIGN_AGENT_OFFLINE") == "1"
    with pytest.raises(env.ConfigError):
        OpenAIBackend(env.load_settings(None, {"OPENAI_API_KEY": "k", "OPENAI_BASE_URL": "http://localhost:1"}))
