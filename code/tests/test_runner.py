"""Phase 6: many cases into traces, rows and a summary, and the command line. Fake model only."""
import csv
import json
import os
import re
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from campaign_agent.config import CODE_DIR
from campaign_agent.data.store import EvidenceStore, read_csv
from campaign_agent.llm import env
from campaign_agent.llm.cache import DiskCache
from campaign_agent.llm.client import BackendError, FakeBackend, FatalLLMError, LLMClient, OpenAIBackend
from campaign_agent.output.writer import write_output
from campaign_agent.planning import pipeline
from campaign_agent.runner import run
from evaluation.main import evaluate
from main import main
from tests.test_pipeline import BLOCKED, SETTINGS, accept, model

KEY = "sk-test-never-written"
PRICED = replace(SETTINGS, api_key=KEY, model_vision="test/eyes", price_input=1.0, price_output=2.0)
CASES = ["case_34", "case_01", "case_36"]
ROOT_OUTPUT = CODE_DIR.parent / "output.csv"
DRIVE_PATH = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No live model, no code/.env, no settings from the shell, and the real output.csv cannot be replaced."""
    def refuse(*args, **kwargs):
        raise AssertionError("a test built a live model client")

    real_replace = os.replace

    def guarded(source, target, *args, **kwargs):
        assert Path(target).resolve() != ROOT_OUTPUT, "a test run tried to overwrite the real output.csv"
        return real_replace(source, target, *args, **kwargs)

    monkeypatch.setattr(OpenAIBackend, "__init__", refuse)
    monkeypatch.setattr(env, "_read_env_file", lambda path: {})
    monkeypatch.setattr(os, "replace", guarded)
    for name in (*env.NAMES, "OUTPUT_PATH", "RUNS_DIR"):
        monkeypatch.delenv(name, raising=False)


def case_of(messages):
    return json.loads(messages[1]["content"])["case_id"]


def fake(fail=None, plans=None):
    """test_pipeline's model, told apart by case. `fail` maps a case ID to an exception to raise or a
    BackendError to answer with; `plans` maps a case ID to its review answers in turn."""
    usual = model({"terms": []}).replies
    scripted = {case_id: model({"terms": []}, *answers).replies for case_id, answers in (plans or {}).items()}

    def reply(name, messages, params):
        case_id = case_of(messages)
        problem = (fail or {}).get(case_id)
        if isinstance(problem, BackendError):
            return problem
        if problem:
            raise problem
        return scripted.get(case_id, usual)(name, messages, params)

    return FakeBackend(reply)


def start(store, run_dir, case_ids=CASES, backend=None, cache=None, **options):
    backend = backend or fake()
    client = LLMClient(backend, PRICED, cache=cache, sleep=lambda _: None)
    return run(store, list(case_ids), client, run_dir=run_dir, **options), backend


def asked(backend):
    return {case_of(messages) for _, messages, _ in backend.calls}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def trace_of(run_dir, case_id):
    return read_json(run_dir / "cases" / f"{case_id}.json")


def failures(store, path, requests):
    return [f for f in evaluate(store, path, requests, "release") if f.severity == "error"]


def requests_for(dataset_dir, case_ids):
    rows = {r["case_id"]: r for name in ("sample_marketing_requests.csv", "marketing_requests.csv")
            for r in read_csv(dataset_dir / name)[1]}
    return [rows[case_id] for case_id in case_ids]


def edited_requests(dataset_dir, tmp_path):
    """A requests file that shrinks case_01's budget and adds a case the dataset has never seen."""
    header, rows = read_csv(dataset_dir / "sample_marketing_requests.csv")
    original = next(r for r in rows if r["case_id"] == "case_01")
    path = tmp_path / "requests.csv"
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerow({**original, "budget_usd": "100"})
        writer.writerow({**original, "case_id": "case_9001", "budget_usd": "75"})
    return path


def command(dataset_dir, tmp_path, run_id, *flags):
    """main() as a dry run that keeps its runs under tmp_path."""
    return main(["--dry-run", "--dataset-dir", str(dataset_dir), "--runs-dir", str(tmp_path / "runs"),
                 "--run-id", run_id, *flags])


def ids_in(path):
    return [r["case_id"] for r in read_csv(path)[1]]


def real_output():
    return ROOT_OUTPUT.read_bytes() if ROOT_OUTPUT.is_file() else None


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def test_rows_follow_the_given_order_however_the_cases_finish(store, tmp_path):
    inner, others_finished_first = fake(), []

    def others_written():
        return all((tmp_path / "cases" / f"{c}.json").is_file() for c in CASES[1:])

    class HoldsTheFirstCase:
        def complete(self, name, messages, params):
            if case_of(messages) == CASES[0] and not others_finished_first:
                give_up = time.monotonic() + 10
                while not others_written() and time.monotonic() < give_up:
                    time.sleep(0.01)
                others_finished_first.append(others_written())
            return inner.complete(name, messages, params)

    result, _ = start(store, tmp_path, backend=HoldsTheFirstCase(), concurrency=3)
    assert others_finished_first == [True]  # their traces were on disk while the first case was still waiting
    assert [r["case_id"] for r in result.rows] == CASES
    assert [r["unallocated_budget_usd"] for r in result.rows] == ["0", "15", "125"]


def test_each_case_leaves_a_whole_trace_put_in_place_by_rename(store, tmp_path, monkeypatch):
    renamed = []
    for name in ("replace", "rename"):
        def record(source, target, *args, _real=getattr(os, name), **kwargs):
            renamed.append((Path(source), Path(target)))
            return _real(source, target, *args, **kwargs)

        monkeypatch.setattr(os, name, record)

    run_dir = tmp_path / "run_a"
    result, _ = start(store, run_dir)
    for row in result.rows:
        path = run_dir / "cases" / f"{row['case_id']}.json"
        trace = trace_of(run_dir, row["case_id"])
        assert any(target == path and source != path for source, target in renamed)
        assert {"case_id", "request", "spec", "placements", "draft", "plan", "plan_stage", "violations", "warnings",
                "llm_calls", "final_row"} <= set(trace)
        assert (trace["case_id"], trace["run_id"], trace["final_row"]) == (row["case_id"], "run_a", row)
        assert trace["models"] == {"text": "test/text", "vision": "test/eyes", "escalate": "test/big"}
        assert trace["timings_ms"]["total"] >= 0
        assert re.fullmatch(r"[0-9a-f]{64}", trace["candidate_table_digest"])
    assert sorted(p.name for p in (run_dir / "cases").iterdir()) == sorted(f"{c}.json" for c in CASES)
    assert not (run_dir / "output.csv").exists()  # writing the CSV is the command line's job

    start(store, tmp_path / "run_b")
    first, second = ([trace_of(d, c)["candidate_table_digest"] for c in CASES] for d in (run_dir, tmp_path / "run_b"))
    assert first == second and len(set(first)) == len(CASES)


def test_the_summary_adds_up_what_the_traces_record(store, tmp_path):
    cache, plans = DiskCache(tmp_path / "cache"), {"case_01": (BLOCKED, accept)}
    result, backend = start(store, tmp_path / "first", backend=fake(plans=plans), cache=cache)
    summary = result.summary
    assert read_json(tmp_path / "first" / "summary.json") == summary
    traces = [trace_of(tmp_path / "first", c) for c in CASES]
    calls = [call for trace in traces for call in trace["llm_calls"]]

    assert (summary["cases"], summary["rows"], summary["errors"], summary["resumed"]) == (3, 3, [], 0)
    assert summary["stages"]["repaired"] == 1 and sum(summary["stages"].values()) == 3
    assert summary["calls"] == len(calls) == len(backend.calls)
    assert summary["calls_by_purpose"] == Counter(c["purpose"] for c in calls)
    assert summary["calls_by_purpose"]["repair"] == 1
    assert summary["calls_by_model"] == Counter(c["model"] for c in calls)
    assert summary["input_tokens"] == sum(c["input_tokens"] for c in calls) > 0
    assert summary["output_tokens"] == sum(c["output_tokens"] for c in calls) > 0
    assert summary["cost_usd"] == pytest.approx(sum(c["cost_usd"] for c in calls)) and summary["cost_usd"] > 0
    assert summary["violations"] == Counter(v["code"] for trace in traces for v in trace["violations"])
    assert summary["violations"]["G6"] >= 1
    assert (summary["cached_calls"], summary["vision_calls"]) == (0, 0) and summary["wall_seconds"] >= 0

    again, silent = start(store, tmp_path / "second", backend=fake(plans=plans), cache=cache)
    assert silent.calls == [] and again.summary["cached_calls"] == again.summary["calls"] == len(calls)


def test_a_case_that_crashes_is_withheld_and_the_others_still_run(store, dataset_dir, tmp_path):
    clean, _ = start(store, tmp_path / "clean")
    result, _ = start(store, tmp_path / "run", backend=fake(fail={"case_01": RuntimeError("boom")}))

    assert [r["case_id"] for r in result.rows] == CASES
    row = result.rows[1]
    assert row["allocations_json"] == "[]" and float(row["unallocated_budget_usd"]) == 180
    assert row["rationale"].startswith("Withheld: processing error RuntimeError")
    assert row["decision_metrics_json"] == clean.rows[1]["decision_metrics_json"] != "[]"  # code still computes them
    trace = trace_of(tmp_path / "run", "case_01")
    assert trace["plan_stage"] == "error" and trace["final_row"] == row
    assert trace["error"]["type"] == "RuntimeError" and "boom" in trace["error"]["message"] and trace["error"]["where"]
    assert [result.rows[0], result.rows[2]] == [clean.rows[0], clean.rows[2]]
    assert result.summary["errors"] == ["case_01"] and result.summary["rows"] == 3
    assert result.summary["stages"]["error"] == 1
    write_output(tmp_path / "output.csv", result.rows)
    assert failures(store, tmp_path / "output.csv", requests_for(dataset_dir, CASES)) == []


def test_no_trace_holds_an_absolute_path_or_the_key(store, dataset_dir, tmp_path):
    message = f"cannot open {dataset_dir / 'ads.sqlite'} or {CODE_DIR.as_posix()}/.env with key {KEY}"
    start(store, tmp_path / "run", backend=fake(fail={"case_01": OSError(message)}))
    written = list((tmp_path / "run").rglob("*.json"))
    assert len(written) == len(CASES) + 1  # the traces and the summary
    places = [dataset_dir, CODE_DIR.parent, tmp_path, Path.home()]
    for path in written:
        text = "\n".join(strings(read_json(path)))
        assert KEY not in text, path.name
        assert not [p for p in places if str(p) in text or p.as_posix() in text], path.name
        assert not DRIVE_PATH.search(text), path.name


def test_a_fatal_model_error_stops_the_run_and_resume_finishes_it(store, tmp_path):
    ids, broke = [*CASES, "case_02"], {"case_36": BackendError(402, "no credit")}
    backend = fake(fail=broke)
    with pytest.raises(FatalLLMError):
        start(store, tmp_path / "run", ids, backend=backend)
    assert "case_02" not in asked(backend)  # nothing else is started once the credit is gone
    assert [trace_of(tmp_path / "run", c)["final_row"]["case_id"] for c in ids[:2]] == ids[:2]
    with pytest.raises(FatalLLMError):
        start(store, tmp_path / "pool", ids, backend=fake(fail=broke), concurrency=3)

    result, second = start(store, tmp_path / "run", ids, resume=True)
    assert asked(second) == {"case_36", "case_02"}
    assert [r["case_id"] for r in result.rows] == ids and result.summary["resumed"] == 2


def test_resume_repeats_only_errored_missing_or_damaged_cases(store, tmp_path):
    ids = [*CASES, "case_02", "case_03", "case_04"]
    first, _ = start(store, tmp_path, ids, backend=fake(fail={"case_01": RuntimeError("boom")}))
    cases = tmp_path / "cases"
    (cases / "case_36.json").write_text('{"case_id": "case_36", "final_row": ', encoding="utf-8")  # cut off
    without_row = trace_of(tmp_path, "case_02")
    del without_row["final_row"]
    (cases / "case_02.json").write_text(json.dumps(without_row), encoding="utf-8")
    (cases / "case_03.json").write_bytes((cases / "case_34.json").read_bytes())  # another case's row
    (cases / "case_04.json").unlink()
    paid_for = trace_of(tmp_path, "case_34")["llm_calls"]

    result, backend = start(store, tmp_path, ids, resume=True)
    assert asked(backend) == set(ids[1:])
    assert result.summary["resumed"] == 1 and result.summary["errors"] == []
    assert [r["case_id"] for r in result.rows] == ids and result.rows[0] == first.rows[0]
    assert trace_of(tmp_path, "case_34")["llm_calls"] == paid_for
    for case_id, row in zip(ids, result.rows):
        trace = trace_of(tmp_path, case_id)
        assert trace["plan_stage"] != "error" and trace["final_row"] == row

    _, fresh = start(store, tmp_path, ids)  # without resume, everything runs again
    assert asked(fresh) == set(ids)


def test_a_requests_file_replaces_a_request_and_adds_new_ones(store, dataset_dir, tmp_path):
    path = edited_requests(dataset_dir, tmp_path)
    edited = EvidenceStore(dataset_dir, requests_file=path)
    assert edited.request("case_01")["budget_usd"] == 100
    assert edited.request("case_9001")["budget_usd"] == 75 and edited.scopes_for_case("case_9001") == []
    assert edited.request("case_02") == store.request("case_02")
    assert store.request("case_01")["budget_usd"] == 180

    result, _ = start(edited, tmp_path / "run", ["case_01", "case_9001"])
    shrunk, new = result.rows
    spent = sum(a["allocation_usd"] for a in json.loads(shrunk["allocations_json"]))
    assert spent + float(shrunk["unallocated_budget_usd"]) == 100
    assert new["allocations_json"] == "[]" and float(new["unallocated_budget_usd"]) == 75
    assert result.summary["errors"] == []
    write_output(tmp_path / "output.csv", result.rows)
    assert failures(edited, tmp_path / "output.csv", read_csv(path)[1]) == []


def test_a_dry_run_of_the_samples_passes_the_evaluator_and_leaves_output_csv_alone(store, dataset_dir, tmp_path):
    before, sample = real_output(), dataset_dir / "sample_marketing_requests.csv"
    assert command(dataset_dir, tmp_path, "dry", "--requests", str(sample), "--concurrency", "4", "--no-cache") == 0
    run_dir, requests = tmp_path / "runs" / "dry", read_csv(sample)[1]
    wanted = [r["case_id"] for r in requests]
    assert len(wanted) == 37 and ids_in(run_dir / "output.csv") == wanted
    assert failures(store, run_dir / "output.csv", requests) == []
    summary = read_json(run_dir / "summary.json")
    assert (summary["rows"], summary["errors"], summary["cost_usd"]) == (37, [], 0)
    assert {p.stem for p in (run_dir / "cases").glob("*.json")} == set(wanted)
    assert real_output() == before


def test_a_dry_run_of_the_default_requests_never_writes_the_real_output_csv(store, dataset_dir, tmp_path):
    before, requests = real_output(), read_csv(dataset_dir / "marketing_requests.csv")[1]
    assert command(dataset_dir, tmp_path, "full") == 0
    written = tmp_path / "runs" / "full" / "output.csv"
    assert ids_in(written) == [r["case_id"] for r in requests]
    assert failures(store, written, requests) == []
    assert real_output() == before


def test_a_subset_run_keeps_request_order_and_stays_out_of_the_real_output_csv(dataset_dir, tmp_path):
    before, runs = real_output(), tmp_path / "runs"
    open_ids = ids_in(dataset_dir / "marketing_requests.csv")
    assert command(dataset_dir, tmp_path, "few", "--limit", "2") == 0
    assert ids_in(runs / "few" / "output.csv") == open_ids[:2]
    assert command(dataset_dir, tmp_path, "few", "--limit", "2", "--resume") == 0
    assert read_json(runs / "few" / "summary.json")["resumed"] == 2

    assert command(dataset_dir, tmp_path, "picked", "--cases", f"{open_ids[2]},{open_ids[0]}") == 0
    assert ids_in(runs / "picked" / "output.csv") == [open_ids[0], open_ids[2]]

    chosen = tmp_path / "chosen.csv"
    assert command(dataset_dir, tmp_path, "named", "--limit", "1", "--output", str(chosen)) == 0
    assert ids_in(chosen) == open_ids[:1]
    assert real_output() == before


def test_the_command_line_runs_an_edited_requests_file(dataset_dir, tmp_path):
    before, path = real_output(), edited_requests(dataset_dir, tmp_path)
    assert command(dataset_dir, tmp_path, "edited", "--requests", str(path)) == 0
    written = tmp_path / "runs" / "edited" / "output.csv"
    assert ids_in(written) == ["case_01", "case_9001"]
    new = read_csv(written)[1][1]
    assert new["allocations_json"] == "[]" and float(new["unallocated_budget_usd"]) == 75
    assert failures(EvidenceStore(dataset_dir, requests_file=path), written, read_csv(path)[1]) == []
    assert real_output() == before


def test_the_command_line_exits_1_when_a_case_fell_back(dataset_dir, tmp_path, monkeypatch):
    read_request = pipeline.extract

    def explode(dossier, *args, **kwargs):
        if dossier["case_id"] == "case_02":
            raise KeyError("case_02 is broken")
        return read_request(dossier, *args, **kwargs)

    monkeypatch.setattr(pipeline, "extract", explode)
    sample = dataset_dir / "sample_marketing_requests.csv"
    assert command(dataset_dir, tmp_path, "broken", "--requests", str(sample), "--limit", "3") == 1
    rows = read_csv(tmp_path / "runs" / "broken" / "output.csv")[1]
    assert [r["case_id"] for r in rows] == ["case_01", "case_02", "case_03"]
    assert [r["rationale"].startswith("Withheld: processing error KeyError") for r in rows] == [False, True, False]
