"""A broken or degraded run must be visible, must not be reused, and must not replace output.csv. Fake model only."""
import csv
import json
import shutil
from pathlib import Path

import pytest

import main as cli
from campaign_agent.data.store import EvidenceStore, read_csv
from campaign_agent.llm.client import BackendError, FakeBackend, FatalLLMError
from campaign_agent.runner import _scrubber
from tests.test_extract import STITCHED
from tests.test_runner import CASES, PRICED, command, fake, offline, start, trace_of  # noqa: F401 (autouse fixture)

SPEC_PROMPT = "You read one advertising budget request"


def planner_call(messages):
    system = messages[0]["content"]
    return not system.startswith(SPEC_PROMPT) and not system.startswith("You check one advertisement")


class Down:
    """Answers like `inner`, except that the chosen calls of the chosen cases get a 503."""

    def __init__(self, inner, cases, chosen=planner_call):
        self.inner, self.cases, self.chosen = inner, set(cases), chosen

    def complete(self, name, messages, params):
        if json.loads(messages[1]["content"]).get("case_id") in self.cases and self.chosen(messages):
            raise BackendError(503, "unavailable")
        return self.inner.complete(name, messages, params)


def spec_answers(*answers):
    """The request reading gets these answers in turn (the last repeats); every other call is the usual one."""
    remaining, usual = list(answers), fake().replies

    def reply(name, messages, params):
        if messages[0]["content"].startswith(SPEC_PROMPT):
            return remaining.pop(0) if len(remaining) > 1 else remaining[0]
        return usual(name, messages, params)

    return FakeBackend(reply)


def rows_in(path):
    return [r["case_id"] for r in read_csv(path)[1]]


def request_file(dataset_dir, tmp_path, **changes):
    header, rows = read_csv(dataset_dir / "sample_marketing_requests.csv")
    path = tmp_path / "requests.csv"
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerow({**rows[0], **changes})
    return path


# ---- a model call that got no answer ----------------------------------------

def test_a_case_with_a_failed_call_is_marked_degraded(store, tmp_path):
    result, _ = start(store, tmp_path, backend=Down(fake(), {"case_01"}))
    assert trace_of(tmp_path, "case_01")["degraded"] == ["planner"]
    assert trace_of(tmp_path, "case_34")["degraded"] == []
    assert result.summary["degraded"] == ["case_01"] and result.summary["errors"] == []


def test_resume_plans_a_degraded_case_again(store, tmp_path):
    start(store, tmp_path, backend=Down(fake(), {"case_01"}))
    result, second = start(store, tmp_path, resume=True)
    assert {json.loads(m[1]["content"])["case_id"] for _, m, _ in second.calls} == {"case_01"}
    assert result.summary["degraded"] == [] and result.summary["resumed"] == 2


@pytest.mark.parametrize("key", ["code", "dataset"])
def test_resume_does_not_keep_a_trace_made_from_other_code_or_data(store, tmp_path, key):
    start(store, tmp_path)
    trace = trace_of(tmp_path, "case_01")
    assert len(trace[key]) == 64
    (tmp_path / "cases" / "case_01.json").write_text(json.dumps({**trace, key: "older"}), encoding="utf-8")
    result, _ = start(store, tmp_path, resume=True)
    assert result.summary["resumed"] == 2 and trace_of(tmp_path, "case_01")[key] == trace[key]


def test_a_run_that_is_stopped_leaves_nothing_from_the_run_before(store, tmp_path):
    start(store, tmp_path)
    with pytest.raises(FatalLLMError):
        start(store, tmp_path, backend=fake(fail={"case_01": BackendError(402, "no credit")}))
    assert not (tmp_path / "summary.json").exists()
    assert not (tmp_path / "cases" / "case_36.json").exists()  # not reached: an old trace would be resumed as new


def test_resume_withholds_a_case_whose_records_are_broken(store, tmp_path, monkeypatch):
    from campaign_agent import runner
    from campaign_agent.planning import pipeline

    real = runner.build_dossier

    def broken(data, case_id):
        if case_id == "case_01":
            raise KeyError("campaign_999")
        return real(data, case_id)

    start(store, tmp_path)
    monkeypatch.setattr(runner, "build_dossier", broken)
    monkeypatch.setattr(pipeline, "build_dossier", broken)
    result, _ = start(store, tmp_path, resume=True)
    assert result.summary["errors"] == ["case_01"] and len(result.rows) == 3


# ---- booking rules that were never read --------------------------------------

def test_rules_that_were_never_read_withhold_the_case(store, tmp_path):
    result, backend = start(store, tmp_path, ["case_01"], backend=spec_answers({}))
    trace = trace_of(tmp_path, "case_01")
    assert len(backend.calls) == 2 and trace["plan_stage"] == "error"
    assert result.rows[0]["allocations_json"] == "[]" and "never read" in trace["error"]["message"]


def test_a_second_reading_that_fails_is_warned_about(store, tmp_path):
    start(store, tmp_path, ["case_36"], backend=spec_answers({"terms": [STITCHED]}, "not json"))
    warnings = trace_of(tmp_path, "case_36")["warnings"]
    assert any("second attempt failed" in w for w in warnings)


# ---- what gets written -------------------------------------------------------

def degraded_run(store, tmp_path):
    return start(store, tmp_path / "run", backend=Down(fake(), {"case_01"}))[0]


def test_a_degraded_run_does_not_replace_the_protected_output(store, tmp_path):
    protected = tmp_path / "output.csv"
    protected.write_text("keep", encoding="utf-8")
    result = degraded_run(store, tmp_path)
    reason = cli.deliver(result, tmp_path / "run", protected, protected, accept_partial=False)
    assert "1" in reason and protected.read_text(encoding="utf-8") == "keep"
    assert rows_in(tmp_path / "run" / "output.csv") == CASES  # nothing is lost

    assert cli.deliver(result, tmp_path / "run", protected, protected, accept_partial=True) is None
    assert rows_in(protected) == CASES


def test_a_clean_run_writes_the_protected_output(store, tmp_path):
    protected = tmp_path / "output.csv"
    result = start(store, tmp_path / "run")[0]
    assert cli.deliver(result, tmp_path / "run", protected, protected, accept_partial=False) is None
    assert rows_in(protected) == CASES == rows_in(tmp_path / "run" / "output.csv")


def test_an_output_the_user_named_is_written_even_when_degraded(store, tmp_path):
    result = degraded_run(store, tmp_path)
    named = tmp_path / "mine.csv"
    assert cli.deliver(result, tmp_path / "run", named, tmp_path / "output.csv", accept_partial=False) is None
    assert rows_in(named) == CASES


# ---- the command line --------------------------------------------------------

def plain(dataset_dir, tmp_path, *flags):
    return cli.main(["--dry-run", "--dataset-dir", str(dataset_dir), "--runs-dir", str(tmp_path / "runs"), *flags])


def test_part_of_the_requests_gets_its_own_run_folder(dataset_dir, tmp_path):
    assert plain(dataset_dir, tmp_path, "--limit", "1") == 0
    assert (tmp_path / "runs" / "marketing_requests-part-dry" / "output.csv").is_file()
    assert not (tmp_path / "runs" / "marketing_requests-dry").exists()


@pytest.mark.parametrize("flags", [["--cases", ""], ["--cases", " , "], ["--requests", ""]])
def test_an_empty_filter_is_refused_and_not_read_as_everything(dataset_dir, tmp_path, flags):
    assert plain(dataset_dir, tmp_path, *flags) == 2
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize("changes", [{"budget_usd": ""}, {"budget_usd": "lots"}, {"budget_usd": "nan"},
                                     {"budget_usd": "-5"}, {"case_id": "../../escaped"}, {"case_id": "case_01/v2"}])
def test_a_request_that_cannot_be_planned_is_refused_at_the_start(dataset_dir, tmp_path, changes):
    assert plain(dataset_dir, tmp_path, "--requests", str(request_file(dataset_dir, tmp_path, **changes))) == 2
    assert not (tmp_path / "runs").exists() and not (tmp_path.parent / "escaped.json").exists()


def test_a_missing_dataset_is_exit_2(tmp_path):
    assert plain(tmp_path / "none", tmp_path, "--limit", "1") == 2


def test_an_output_that_cannot_be_written_is_exit_2(dataset_dir, tmp_path, monkeypatch, capsys):
    def locked(*args, **kwargs):
        raise PermissionError("the file is open in another program")

    monkeypatch.setattr(cli, "write_output", locked)
    assert command(dataset_dir, tmp_path, "locked", "--limit", "1") == 2
    assert "--resume" in capsys.readouterr().err


def test_a_partial_run_may_not_name_the_root_output(dataset_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(cli.config, "CODE_DIR", tmp_path / "code")
    root = tmp_path / "output.csv"
    assert command(dataset_dir, tmp_path, "part", "--limit", "1", "--output", str(root)) == 2
    assert not root.exists()


def live(monkeypatch, backend):
    monkeypatch.setattr(cli, "load_settings", lambda: PRICED)
    monkeypatch.setattr(cli, "require_live", lambda settings: None)
    monkeypatch.setattr(cli, "OpenAIBackend", lambda settings: backend)
    monkeypatch.setattr(cli, "tools_missing", lambda: [])


def dataset_without_media(dataset_dir, tmp_path):
    copy = tmp_path / "dataset"
    copy.mkdir()
    for path in dataset_dir.iterdir():
        if path.suffix in (".sqlite", ".csv"):
            shutil.copy(path, copy / path.name)
    shutil.copytree(dataset_dir / "campaign_briefs", copy / "campaign_briefs")
    return copy


def test_a_live_run_without_the_media_files_does_not_start(store, dataset_dir, tmp_path, monkeypatch):
    bare = dataset_without_media(dataset_dir, tmp_path)
    assert store.missing_media() == [] and EvidenceStore(bare).missing_media()
    backend = fake()
    live(monkeypatch, backend)
    code = cli.main(["--dataset-dir", str(bare), "--runs-dir", str(tmp_path / "runs"), "--limit", "1"])
    assert code == 2 and backend.calls == []


def test_the_scrubber_leaves_slashes_alone_when_a_base_folder_is_a_filesystem_root(store, monkeypatch):
    from campaign_agent import runner

    anchor = Path.cwd().anchor
    monkeypatch.setattr(runner, "CODE_DIR", Path(anchor) / "code")
    assert _scrubber(store, "")(f"{anchor}notes/a.txt") == "<path>"  # not "<repo>notes/a.txt"


def test_exit_code_is_1_when_a_case_is_degraded(dataset_dir, tmp_path, monkeypatch, capsys):
    open_id = read_csv(dataset_dir / "marketing_requests.csv")[1][0]["case_id"]
    live(monkeypatch, Down(fake(), {open_id}))
    monkeypatch.setattr(cli, "LLMClient", _quick)
    code = cli.main(["--dataset-dir", str(dataset_dir), "--runs-dir", str(tmp_path / "runs"), "--limit", "1"])
    assert code == 1 and "failed model call" in capsys.readouterr().err


def _quick(backend, settings, cache=None, **options):
    """The real client without the waits between retries."""
    from campaign_agent.llm.client import LLMClient

    return LLMClient(backend, settings, cache, sleep=lambda _: None, **options)
