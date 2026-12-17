"""Campaign Desk: one self-contained, read-only HTML file built from an output, its traces and the evaluator."""
from __future__ import annotations

import hashlib
import importlib
import json
import re
import shutil
from html.parser import HTMLParser
from pathlib import Path

import pytest

from campaign_agent import config
from campaign_agent.data.store import read_csv
from campaign_agent.llm import env
from campaign_agent.llm.client import OpenAIBackend

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
UI_DIR = config.CODE_DIR / "scripts" / "ui"


def build_ui():
    return importlib.import_module("scripts.build_ui")


def refuse_live_client(*args, **kwargs):
    raise AssertionError("a test built a live model client")


def quietly(patch):
    patch.setenv("CAMPAIGN_AGENT_OFFLINE", "1")
    for name in ("OUTPUT_PATH", "RUNS_DIR", "DATASET_DIR"):
        patch.delenv(name, raising=False)
    patch.setattr(env, "_read_env_file", lambda path: {})
    patch.setattr(OpenAIBackend, "__init__", refuse_live_client)


def planned(dataset_dir, root, requests):
    """(run folder, evaluator results) of a dry run of the requests."""
    from evaluation.main import main as evaluator
    from main import main as agent

    with pytest.MonkeyPatch.context() as patch:
        quietly(patch)
        assert agent(["--dry-run", "--dataset-dir", str(dataset_dir), "--runs-dir", str(root), "--run-id", "run",
                      "--requests", str(requests)]) == 0
        run = root / "run"
        results = root / "results.json"
        evaluator(["--dataset-dir", str(dataset_dir), "--runs-dir", str(root), "--output", str(run / "output.csv"),
                   "--requests", str(requests), "--traces", str(run), "--json", str(results)])
    return run, results


def built(dataset_dir, run, results, requests, out, output=None):
    with pytest.MonkeyPatch.context() as patch:
        quietly(patch)
        return build_ui().main(["--dataset-dir", str(dataset_dir), "--output", str(output or run / "output.csv"),
                                "--runs-dir", str(run), "--eval-json", str(results), "--requests", str(requests),
                                "--out", str(out)])


class Page(HTMLParser):
    """Collects the embedded data and checks that the tags nest."""

    def __init__(self):
        super().__init__()
        self.open, self.data, self.unbalanced, self._inside = [], "", [], False

    def handle_starttag(self, tag, attrs):
        if tag not in VOID:
            self.open.append(tag)
        if tag == "script" and dict(attrs).get("id") == "data":
            assert dict(attrs).get("type") == "application/json"
            self._inside = True

    def handle_endtag(self, tag):
        if not self.open or self.open[-1] != tag:
            self.unbalanced.append(tag)
        else:
            self.open.pop()
        if tag == "script":
            self._inside = False

    def handle_data(self, text):
        if self._inside:
            self.data += text


def parsed(path):
    page = Page()
    page.feed(path.read_text(encoding="utf-8"))
    page.close()
    assert page.open == [] and page.unbalanced == [], (page.open, page.unbalanced)
    return json.loads(page.data)


@pytest.fixture(scope="module")
def samples(dataset_dir, tmp_path_factory):
    requests = dataset_dir / "sample_marketing_requests.csv"
    root = tmp_path_factory.mktemp("ui")
    run, results = planned(dataset_dir, root, requests)
    out = root / "index.html"
    before = {p: p.read_bytes() for p in [run / "output.csv", results, *(run / "cases").glob("*.json")]}
    assert built(dataset_dir, run, results, requests, out) == 0
    assert {p: p.read_bytes() for p in before} == before, "the build changed an input"
    return {"requests": requests, "run": run, "results": results, "out": out, "data": parsed(out)}


def by_id(data):
    return {case["id"]: case for case in data["cases"]}


class Copy:
    """A private copy of the sample run whose output, traces and results can be changed one at a time."""

    def __init__(self, samples, tmp_path):
        from evaluation.mutations import serialise

        self.serialise, self.requests = serialise, samples["requests"]
        self.run, self.results = tmp_path / "run", tmp_path / "results.json"
        shutil.copytree(samples["run"], self.run)
        shutil.copyfile(samples["results"], self.results)
        self.output, self.out = self.run / "output.csv", tmp_path / "index.html"

    def trace(self, case_id, change):
        path = self.run / "cases" / f"{case_id}.json"
        trace = json.loads(path.read_text(encoding="utf-8"))
        change(trace)
        path.write_text(json.dumps(trace), encoding="utf-8")

    def row(self, case_id, change, traced=True):
        header, rows = read_csv(self.output)
        row = next(r for r in rows if r["case_id"] == case_id)
        change(row)
        self.output.write_bytes(self.serialise(header, rows))
        if traced:
            self.trace(case_id, lambda t: t.update(final_row=row))
        self.evaluated()

    def evaluated(self, **changes):
        """The results as the evaluator would mark them for the output as it now is."""
        document = json.loads(self.results.read_text(encoding="utf-8"))
        document["output_sha256"] = hashlib.sha256(self.output.read_bytes()).hexdigest()
        document.update(changes)
        self.results.write_text(json.dumps(document), encoding="utf-8")

    def build(self, dataset_dir, *more, out=None):
        with pytest.MonkeyPatch.context() as patch:
            quietly(patch)
            return build_ui().main(["--dataset-dir", str(dataset_dir), "--output", str(self.output), "--runs-dir",
                                    str(self.run), "--eval-json", str(self.results), "--requests", str(self.requests),
                                    "--out", str(out or self.out), *more])

    def data(self, dataset_dir):
        assert self.build(dataset_dir) == 0
        return parsed(self.out)


@pytest.fixture
def copy(samples, tmp_path):
    return Copy(samples, tmp_path)


def test_every_request_has_a_case_in_order(samples):
    assert [c["id"] for c in samples["data"]["cases"]] == [r["case_id"] for r in read_csv(samples["requests"])[1]]


def test_the_page_carries_no_key_and_no_local_path(samples, dataset_dir):
    text = samples["out"].read_text(encoding="utf-8")
    assert "sk-air" not in text
    for place in (str(Path.home()), Path.home().as_posix(), str(dataset_dir), dataset_dir.as_posix()):
        assert place.lower() not in text.lower()
        assert place.replace("\\", "\\\\").lower() not in text.lower()
    assert not re.search(r"https?://(?!www\.w3\.org)", UI_DIR.joinpath("app.js").read_text(encoding="utf-8"))


def test_a_case_shows_the_figures_of_its_trace_and_row(samples):
    case = by_id(samples["data"])["case_01"]
    trace = json.loads((samples["run"] / "cases" / "case_01.json").read_text(encoding="utf-8"))
    shown = {(c["ad_id"], c["scope_id"]): c for c in case["candidates"]}
    assert shown.keys() == {(p["ad_id"], p["scope_id"]) for p in trace["placements"]}
    assert shown["ad_13", "scope_29"]["secondary"]["value"] == 3.33
    assert shown["ad_12", "scope_29"]["secondary"]["status"] == "pending"
    row = trace["final_row"]
    assert case["rationale"] == row["rationale"]
    assert [a["allocation_usd"] for a in case["allocations"]] == \
        [a["allocation_usd"] for a in json.loads(row["allocations_json"])]
    assert case["stage"] == trace["plan_stage"]


def test_the_timeline_marks_what_was_published_after_the_cutoff_as_hidden(samples):
    case = by_id(samples["data"])["case_01"]
    events = {e["id"]: e for e in case["timeline"]["events"]}
    assert events["secondary-report_05"]["kind"] == "hidden"
    assert events["secondary-report_05"]["date"] > case["as_of"]
    assert all(e["date"] <= case["as_of"] for e in events.values() if e["kind"] == "seen")
    assert case["timeline"]["start"] <= min(e["date"] for e in events.values())
    assert case["timeline"]["end"] >= max(e["date"] for e in events.values())


def test_the_verdict_and_findings_are_the_evaluators(samples):
    results = json.loads(samples["results"].read_text(encoding="utf-8"))
    for case in samples["data"]["cases"]:
        found = [f for f in results["findings"] if f["case_id"] == case["id"]]
        assert [f["message"] for f in case["findings"]] == [f["message"] for f in found]
        worst = {f["severity"] for f in found}
        assert case["verdict"] == ("FAIL" if "error" in worst else "WARN" if "warning" in worst else "PASS")
    assert samples["data"]["evaluator"]["totals"] == results["summary"]["totals"]


def test_the_overview_adds_up_the_cases(samples):
    data = samples["data"]
    overview = data["overview"]
    assert overview["cases"] == len(data["cases"]) == 37
    assert overview["budget"] == pytest.approx(sum(c["budget"] for c in data["cases"]))
    assert overview["funded"] + overview["held"] == pytest.approx(overview["budget"])
    assert sum(overview["stages"].values()) == 37 and sum(overview["verdicts"].values()) == 37


@pytest.mark.parametrize(("summary", "shown"), [
    ({"cases": 37, "resumed": 0, "wall_seconds": 41.5}, 41.5),
    ({"cases": 1, "resumed": 0, "wall_seconds": 0.06}, None),
    ({"cases": 37, "resumed": 36, "wall_seconds": 2.0}, None),
])
def test_wall_time_is_shown_only_when_one_invocation_planned_every_case(samples, dataset_dir, tmp_path, summary, shown):
    run = tmp_path / "run"
    shutil.copytree(samples["run"], run)
    (run / "summary.json").write_text(json.dumps({"run_id": "run", **summary}), encoding="utf-8")
    out = tmp_path / "index.html"
    assert built(dataset_dir, run, samples["results"], samples["requests"], out) == 0
    assert parsed(out)["cost"]["wall_seconds"] == shown


def test_text_from_a_row_cannot_close_the_data_block(copy, dataset_dir):
    hostile = '</script><img src=x onerror=alert(1)><!-- "quoted"'
    copy.row("case_01", lambda r: r.update(rationale=hostile))
    assert by_id(copy.data(dataset_dir))["case_01"]["rationale"] == hostile
    assert "<img src=x" not in copy.out.read_text(encoding="utf-8")


def test_the_evaluator_page_lists_chat_sessions_and_no_longer_the_checks():
    script = "".join(UI_DIR.joinpath(name).read_text(encoding="utf-8") for name in build_ui().SCRIPTS)
    assert "Session ID" in script
    for gone in ("By check", "Requests to look at first", "Agreement with the worked samples"):
        assert gone not in script


def test_ask_has_no_mode_switch_or_footer_note_and_the_box_has_a_moving_border():
    script = "".join(UI_DIR.joinpath(name).read_text(encoding="utf-8") for name in build_ui().SCRIPTS)
    for gone in ("desk-mode", "A live question may cost money", "This page talks only to the desk"):
        assert gone not in script
    style = UI_DIR.joinpath("app.css").read_text(encoding="utf-8")
    assert "@keyframes flow" in style and "prefers-reduced-motion:no-preference" in style
    assert "--dot:" in style and "radial-gradient(var(--dot)" in style


def test_a_conversation_does_not_repeat_its_first_question_as_a_title():
    script = "".join(UI_DIR.joinpath(name).read_text(encoding="utf-8") for name in build_ui().SCRIPTS)
    style = UI_DIR.joinpath("app.css").read_text(encoding="utf-8")
    assert "talk-title" not in script + style
    assert re.search(r"\.talk-head\{[^}]*justify-content:flex-end", style)  # the one button stays at the right


def test_an_open_artifact_reaches_the_right_edge_and_the_side_column_shows_no_scrollbar():
    style = UI_DIR.joinpath("app.css").read_text(encoding="utf-8")
    assert ".shell.wide{max-width:none}" in style
    assert re.search(r"\.side\{[^}]*scrollbar-width:none", style)


def test_the_script_never_builds_markup_from_data():
    script = "".join(UI_DIR.joinpath(name).read_text(encoding="utf-8") for name in build_ui().SCRIPTS)
    for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert unsafe not in script


def test_no_text_is_smaller_than_twelve_pixels():
    style = UI_DIR.joinpath("app.css").read_text(encoding="utf-8")
    sizes = [float(n) for n in re.findall(r"font(?:-size)?\s*:[^;}]*?(\d+(?:\.\d+)?)px", style)]
    assert sizes and min(sizes) >= 12


def test_a_missing_input_is_reported_and_nothing_is_written(dataset_dir, samples, tmp_path, capsys):
    out = tmp_path / "index.html"
    code = built(dataset_dir, samples["run"], tmp_path / "no-results.json", samples["requests"], out)
    assert code == 2 and not out.exists()
    assert "no-results.json" in capsys.readouterr().err


def test_all_scored_cases_fit_in_one_small_file(dataset_dir, tmp_path_factory):
    requests = dataset_dir / "marketing_requests.csv"
    root = tmp_path_factory.mktemp("ui500")
    run, results = planned(dataset_dir, root, requests)
    out = root / "index.html"
    assert built(dataset_dir, run, results, requests, out) == 0
    assert out.stat().st_size < 15_000_000
    ids = [c["id"] for c in parsed(out)["cases"]]
    assert len(ids) == len(set(ids)) == 500


def test_the_page_is_refused_when_it_would_hold_the_configured_key(copy, dataset_dir, monkeypatch):
    key = "odd-provider-token-" + "Zz9"
    copy.row("case_01", lambda r: r.update(rationale=f"token {key}"))
    monkeypatch.setenv("CAMPAIGN_AGENT_OFFLINE", "1")
    monkeypatch.setattr(env, "_read_env_file", lambda path: {"OPENAI_API_KEY": key})
    code = build_ui().main(["--dataset-dir", str(dataset_dir), "--output", str(copy.output), "--runs-dir",
                            str(copy.run), "--eval-json", str(copy.results), "--requests", str(copy.requests),
                            "--out", str(copy.out)])
    assert code == 2 and not copy.out.exists()


def test_the_evaluator_marks_which_output_it_judged(samples):
    results = json.loads(samples["results"].read_text(encoding="utf-8"))
    assert results["output_sha256"] == hashlib.sha256((samples["run"] / "output.csv").read_bytes()).hexdigest()


@pytest.mark.parametrize("changes", [{"output_sha256": "0" * 64}, {"output_sha256": None}, {"profile": "reference"},
                                     {"summary": {}}], ids=["other-output", "unmarked", "reference", "empty"])
def test_results_that_did_not_judge_this_output_are_refused(copy, dataset_dir, changes, capsys):
    copy.evaluated(**changes)
    assert copy.build(dataset_dir) == 2 and not copy.out.exists()
    assert "evaluat" in capsys.readouterr().err


def test_a_run_folder_that_did_not_write_the_rows_is_refused(copy, dataset_dir, capsys):
    copy.row("case_01", lambda r: r.update(rationale="edited"), traced=False)
    assert copy.build(dataset_dir) == 2 and not copy.out.exists()
    assert "case_01" in capsys.readouterr().err


def test_a_run_folder_with_no_trace_of_these_requests_is_refused(copy, dataset_dir):
    for path in (copy.run / "cases").glob("*.json"):
        path.unlink()
    assert copy.build(dataset_dir) == 2 and not copy.out.exists()


@pytest.mark.parametrize("cell", ['[{"ad_variant_id":"ad_13"', '"all of it"',
                                  '[{"ad_variant_id":["ad_13"],"scope":{"scope_id":"scope_29"},"allocation_usd":5}]',
                                  '[{"ad_variant_id":"ad_13","scope":{"scope_id":"scope_29"},"allocation_usd":"all"}]',
                                  '[{"allocation_usd":NaN}]'], ids=["cut", "not-a-list", "list-id", "words", "nan"])
def test_an_unreadable_decision_is_said_and_never_counted_as_nothing_booked(copy, samples, dataset_dir, cell):
    copy.row("case_01", lambda r: r.update(allocations_json=cell))
    data = copy.data(dataset_dir)
    case = by_id(data)["case_01"]
    assert case["funded"] is None and case["held"] is None and "read" in case["headline"].lower()
    before = samples["data"]["overview"]
    assert data["overview"]["unread"] == 1
    assert data["overview"]["budget"] == pytest.approx(before["budget"] - case["budget"])


def test_a_request_without_a_row_is_shown_as_failed_and_not_as_held_money(copy, dataset_dir):
    header, rows = read_csv(copy.output)
    copy.output.write_bytes(copy.serialise(header, [r for r in rows if r["case_id"] != "case_01"]))
    copy.evaluated()
    case = by_id(copy.data(dataset_dir))["case_01"]
    assert case["funded"] is None and case["held"] is None and case["verdict"] == "FAIL"
    assert "No row" in case["headline"]


def test_booking_more_than_the_budget_is_said(copy, dataset_dir):
    cell = '[{"ad_variant_id":"ad_13","scope":{"scope_id":"scope_29"},"allocation_usd":500}]'
    copy.row("case_01", lambda r: r.update(allocations_json=cell))
    case = by_id(copy.data(dataset_dir))["case_01"]
    assert case["funded"] == 500 and "against" in case["headline"]


def test_a_file_that_fails_as_a_whole_fails_every_case(copy, dataset_dir):
    document = json.loads(copy.results.read_text(encoding="utf-8"))
    broken = {"case_id": None, "severity": "error", "check": "C3_line_endings", "message": "CRLF"}
    copy.evaluated(findings=[*document["findings"], broken])
    assert {c["verdict"] for c in copy.data(dataset_dir)["cases"]} == {"FAIL"}


def test_a_failed_case_shows_the_failure_and_no_pipeline(copy, dataset_dir):
    failure = {"type": "KeyError", "message": "scope_29", "where": "engine.py:12"}
    copy.trace("case_01", lambda t: t.update(plan_stage="error", error=failure, spec=None, placements=[], draft=[],
                                             llm_calls=[]))
    case = by_id(copy.data(dataset_dir))["case_01"]
    assert case["steps"] == [] and case["stage_label"] != "Not traced"
    assert "KeyError" in case["failure"] and "engine.py:12" in case["failure"]


def test_an_untraced_case_has_no_cost_rather_than_a_cost_of_nothing(copy, dataset_dir):
    (copy.run / "cases" / "case_01.json").unlink()
    data = copy.data(dataset_dir)
    assert by_id(data)["case_01"]["cost"] is None and data["cost"]["untraced"] == 1
    assert sum(data["cost"]["bins"]) == len(data["cases"]) - 1


@pytest.mark.parametrize("target", ["output", "results", "trace", "elsewhere"])
def test_the_page_is_never_written_over_an_input(copy, dataset_dir, tmp_path, target):
    out = {"output": copy.output, "results": copy.results, "trace": copy.run / "cases" / "new.html",
           "elsewhere": tmp_path / "page.csv"}[target]
    before = out.read_bytes() if out.exists() else None
    assert copy.build(dataset_dir, out=out) == 2
    assert (out.read_bytes() if out.exists() else None) == before


@pytest.mark.parametrize("name", ["output", "trace", "results"])
def test_an_input_that_cannot_be_read_is_reported_without_a_traceback(copy, dataset_dir, name, capsys):
    path = {"output": copy.output, "trace": copy.run / "cases" / "case_01.json", "results": copy.results}[name]
    path.write_bytes(b"[1, 2]" if name != "output" else b"\xff\xfe\x00")
    assert copy.build(dataset_dir) == 2 and not copy.out.exists()
    assert capsys.readouterr().err.strip()


def test_a_mistyped_samples_file_is_an_error(copy, dataset_dir, tmp_path):
    assert copy.build(dataset_dir, "--samples", str(tmp_path / "none.csv")) == 2 and not copy.out.exists()


def test_a_turn_without_figures_is_not_shown_as_matched():
    source = (UI_DIR / "agent.js").read_text(encoding="utf-8")
    assert 'no_figures: "Not applicable (no figures stated)"' in source


def test_the_sources_are_one_link_under_the_answer_and_the_actions_are_small_icons():
    script = "".join(UI_DIR.joinpath(name).read_text(encoding="utf-8") for name in build_ui().SCRIPTS)
    style = UI_DIR.joinpath("app.css").read_text(encoding="utf-8")
    assert "sources-chip" not in script + style
    for label in ("Copy answer", "Good answer", "Bad answer", "Ask again", "More actions", "Share chat", "Export",
                  "Markdown", "JSON"):
        assert label in script
