"""Packaging: what goes into code.zip, what must never, and the clean-folder run. No model."""
import json
import zipfile
from pathlib import Path

import pytest

from scripts.package import make_zip, problems_in, stage, unfinished, verify

FAKE_KEY = "sk-" + "air-v1-" + "0123456789abcdef"  # joined here so that no file holds a key-like string


def write(path, text="x = 1\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def project(tmp_path):
    code, run_dir = tmp_path / "code", tmp_path / "run"
    for name in ("README.md", "main.py", "requirements.txt", ".env.example", "pytest.ini",
                 "campaign_agent/runner.py", "evaluation/main.py", "evaluation/evaluation.md",
                 "evaluation/usage_report.md", "prompts/planner.v2.txt", "scripts/package.py", "tests/test_x.py"):
        write(code / name)
    for name in (".env", "runs/llm_cache/a.json", "campaign_agent/__pycache__/runner.cpython-312.pyc",
                 ".pytest_cache/x", "notes.zip", "traces/old_case.json"):
        write(code / name, FAKE_KEY)
    for case_id in ("case_101", "case_102"):
        write(run_dir / "cases" / f"{case_id}.json", json.dumps({"case_id": case_id}))
    return code, run_dir


def test_only_the_solution_and_the_scored_traces_are_staged(tmp_path):
    code, run_dir = project(tmp_path)
    staged = stage(code, run_dir, tmp_path / "stage")
    assert {"README.md", "main.py", ".env.example", "traces/case_101.json", "traces/case_102.json",
            "evaluation/usage_report.md"} <= set(staged)
    assert not [n for n in staged if n == ".env" or "__pycache__" in n or n.startswith(("runs/", ".pytest_cache"))
                or n.endswith(".zip") or n == "traces/old_case.json"]
    assert problems_in(tmp_path / "stage") == []


def test_a_run_without_traces_is_not_packaged(tmp_path):
    code, run_dir = project(tmp_path)
    with pytest.raises(SystemExit):
        stage(code, tmp_path / "nothing", tmp_path / "stage")


def test_an_earlier_stage_is_cleared_first(tmp_path):
    code, run_dir = project(tmp_path)
    stage(code, run_dir, tmp_path / "stage")
    write(tmp_path / "stage" / "leftover.txt")
    stage(code, run_dir, tmp_path / "stage")
    assert not (tmp_path / "stage" / "leftover.txt").exists()


def test_a_folder_that_is_not_a_stage_is_never_cleared(tmp_path):
    code, run_dir = project(tmp_path)
    with pytest.raises(SystemExit):
        stage(code, run_dir, code)
    assert (code / "main.py").is_file()


def test_a_key_or_a_home_folder_path_in_a_staged_file_is_reported(tmp_path):
    code, run_dir = project(tmp_path)
    write(run_dir / "cases" / "case_101.json", json.dumps({"case_id": "case_101", "note": FAKE_KEY}))
    write(code / "README.md", f"run from {tmp_path.home()}")
    stage(code, run_dir, tmp_path / "stage")
    found = " ".join(problems_in(tmp_path / "stage"))
    assert "traces/case_101.json" in found and "README.md" in found and FAKE_KEY not in found


def test_the_zip_holds_the_files_at_its_root(tmp_path):
    code, run_dir = project(tmp_path)
    staged = stage(code, run_dir, tmp_path / "stage")
    make_zip(tmp_path / "stage", tmp_path / "code.zip")
    with zipfile.ZipFile(tmp_path / "code.zip") as archive:
        assert sorted(archive.namelist()) == sorted(staged)


def test_the_extracted_solution_reproduces_a_dry_run(dataset_dir, tmp_path):
    """The real code folder, zipped and run from a clean folder, exactly as a grader would."""
    from campaign_agent.config import CODE_DIR

    run_dir = tmp_path / "run"
    write(run_dir / "cases" / "case_101.json", json.dumps({"case_id": "case_101"}))
    stage(CODE_DIR, run_dir, tmp_path / "stage")
    make_zip(tmp_path / "stage", tmp_path / "code.zip")
    assert problems_in(tmp_path / "stage") == []
    assert verify(tmp_path / "code.zip", dataset_dir) == 500


def finished_run(tmp_path, *case_ids):
    """(code, run, dataset, output) of a run that may be packaged."""
    code, run_dir = project(tmp_path)
    dataset = tmp_path / "dataset"
    write(dataset / "marketing_requests.csv", "case_id\n" + "".join(f"{c}\n" for c in case_ids))
    output = tmp_path / "output.csv"
    write(output, "case_id,rationale\n" + "".join(f"{c},fine\n" for c in case_ids))
    for case_id in case_ids:
        write(run_dir / "cases" / f"{case_id}.json",
              json.dumps({"case_id": case_id, "final_row": {"case_id": case_id, "rationale": "fine"}}))
    for name in ("evaluation.md", "usage_report.md"):
        write(code / "evaluation" / name, "# report\n")
    return code, run_dir, dataset, output


def test_a_finished_run_has_nothing_against_it(tmp_path):
    code, run_dir, dataset, output = finished_run(tmp_path, "case_101", "case_102")
    assert unfinished(code, run_dir, dataset, output) == []


@pytest.mark.parametrize("break_it, said", [
    (lambda code, run, output: (run / "cases" / "case_102.json").unlink(), "case_102"),
    (lambda code, run, output: output.unlink(), "output.csv"),
    (lambda code, run, output: write(output, "case_id,rationale\ncase_101,fine\ncase_102,edited\n"), "case_102"),
    (lambda code, run, output: write(code / "evaluation" / "usage_report.md", ""), "usage_report.md"),
    (lambda code, run, output: write(run / "cases" / "case_101.json",
                                     json.dumps({"case_id": "case_101", "degraded": ["planner failed"],
                                                 "final_row": {"case_id": "case_101", "rationale": "fine"}})),
     "case_101"),
], ids=["missing-trace", "no-output", "row-differs", "empty-report", "degraded"])
def test_an_unfinished_run_is_named(tmp_path, break_it, said):
    code, run_dir, dataset, output = finished_run(tmp_path, "case_101", "case_102")
    break_it(code, run_dir, output)
    assert said in " ".join(unfinished(code, run_dir, dataset, output))


def test_secrets_logs_and_databases_are_never_staged(tmp_path):
    code, run_dir = project(tmp_path)
    for name in ("tests/.env", "tests/.env.local", "scripts/log.txt", "scripts/build.log", "tests/copy.sqlite",
                 "evaluation/cache.db"):
        write(code / name, "secret")
    staged = stage(code, run_dir, tmp_path / "stage")
    assert ".env.example" in staged
    assert not [n for n in staged if Path(n).name in (".env", ".env.local", "log.txt", "build.log", "copy.sqlite",
                                                      "cache.db")]


def test_another_providers_key_is_reported_too(tmp_path):
    code, run_dir = project(tmp_path)
    write(code / "README.md", "sk-" + "ant-api03-" + "A1b2C3d4E5f6G7h8")
    stage(code, run_dir, tmp_path / "stage")
    assert "README.md" in " ".join(problems_in(tmp_path / "stage"))


def test_a_missing_readme_is_named(tmp_path):
    code, run_dir, dataset, output = finished_run(tmp_path, "case_101")
    (code / "README.md").unlink()
    assert "README.md" in " ".join(unfinished(code, run_dir, dataset, output))


def test_a_refused_run_leaves_no_older_archive_behind(tmp_path, capsys):
    from scripts.package import main

    code, run_dir, dataset, output = finished_run(tmp_path, "case_101")
    archive = tmp_path / "code.zip"
    archive.write_bytes(b"old")
    done = main(["--run-dir", str(run_dir), "--dataset-dir", str(dataset), "--output", str(tmp_path / "none.csv"),
                 "--stage", str(tmp_path / "submission-stage"), "--zip", str(archive)])
    assert done == 1 and not archive.exists() and "none.csv" in capsys.readouterr().err
