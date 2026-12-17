"""The standalone demo: one public file made from the invented fixture and the app's own assets, and nothing else."""
from __future__ import annotations

import importlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from campaign_agent import config
from campaign_agent.application.contracts import TurnResult

ROOT = config.CODE_DIR.parent
DEMO = config.CODE_DIR / "demo"
UI_DIR = config.CODE_DIR / "scripts" / "ui"
CSP = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; "
       "form-action 'none'")

pytestmark = pytest.mark.skipif(not DEMO.is_dir(), reason="the release bundle does not carry the public demo")


def build_demo():
    return importlib.import_module("scripts.build_demo")


def adapter():
    return importlib.import_module("scripts.demo_adapter")


def block(text: str, name: str) -> dict:
    found = re.search(rf'<script type="application/json" id="{name}">(.*?)</script>', text, re.S)
    assert found, f"no {name} block"
    return json.loads(found.group(1))


@pytest.fixture(scope="module")
def built() -> str:
    return build_demo().page()


@pytest.fixture(scope="module")
def replay(built) -> dict:
    return block(built, "replay")


@pytest.fixture
def fixture() -> dict:
    return json.loads((DEMO / "demo_fixture.json").read_text(encoding="utf-8"))


def turn(replay: dict, action: str) -> TurnResult:
    return TurnResult.model_validate(replay["actions"][action]["turn"])


def booked(result: TurnResult) -> dict:
    return {a.ad_id: a.amount_cents for a in result.plan.allocations}


def rows(result: TurnResult) -> dict:
    return {r.ad_id: r for r in result.rows}


# ---------- the answers ----------

def test_the_replay_block_follows_the_brief(replay):
    assert set(replay) == {"brand", "placement", "disclaimer", "start", "actions"}
    assert replay["brand"] == "Harbor Bean" and replay["start"] == ["compare", "book"]
    assert list(replay["actions"]) == ["compare", "book", "why", "change", "small"]
    for action in replay["actions"].values():
        assert set(action) == {"label", "parent", "next", "turn"}
        assert action["parent"] is None or action["parent"] in replay["actions"]
        assert action["next"] and set(action["next"]) <= set(replay["actions"])
    assert replay["actions"]["book"]["next"] == ["why", "change", "small"]


def test_every_turn_is_a_valid_precomputed_turn(replay):
    seen = set()
    for name, action in replay["actions"].items():
        result = turn(replay, name)
        assert result.usage.mode == "replay" and result.usage.calls == 0 and result.usage.cost_usd == 0
        assert result.question == action["label"] and result.status == "answered" and result.message
        parent = action["parent"]
        assert result.parent_turn_id == (replay["actions"][parent]["turn"]["turn_id"] if parent else None)
        assert result.turn_id not in seen
        seen.add(result.turn_id)
        used = {s for item in [*result.rows, *result.facts, *(result.plan.allocations if result.plan else ())]
                for s in item.sources}
        assert used and used <= {c.id for c in result.citations}, name


def test_the_cheaper_video_fails_the_ceiling_and_the_text_passes(replay):
    result = turn(replay, "compare")
    video, text = rows(result)["sample-video"], rows(result)["sample-text"]
    assert (video.cost_per_outcome_cents, video.rate_pct, video.meets_limit) == (600, 12.0, False)
    assert (text.cost_per_outcome_cents, text.rate_pct, text.meets_limit) == (900, 4.0, True)
    assert result.intent == "compare" and result.plan is None


def test_booking_funds_55_on_text_and_holds_45(replay):
    result = turn(replay, "book")
    assert booked(result) == {"sample-text": 5500}
    assert (result.plan.budget_cents, result.plan.held_cents) == (10000, 4500)
    assert result.plan.drafted_by == "fixture"


def test_why_not_video_shows_3_of_25_against_10_percent(replay):
    result = turn(replay, "why")
    video = rows(result)["sample-video"]
    assert (video.rate_numerator, video.rate_denominator, video.limit_pct) == (3, 25, 10.0)
    assert "3 of 25" in result.message and "10%" in result.message
    assert result.intent == "explain" and result.plan is None


def test_a_12_percent_ceiling_is_a_hypothetical_that_funds_70_on_video_and_holds_30(replay):
    result = turn(replay, "change")
    assert booked(result) == {"sample-video": 7000} and result.plan.held_cents == 3000
    assert result.context.limit_pct == 12 and result.context.origins["limit_pct"] == "user"
    assert result.message.startswith("Hypothetical") and any("hypothetical" in w.lower() for w in result.warnings)
    assert ("Funded", "$55", "$70") in [(d.label, d.before, d.after) for d in result.delta]


def test_a_40_dollar_budget_funds_40_on_text_and_does_not_inherit_12_percent(replay):
    result = turn(replay, "small")
    assert booked(result) == {"sample-text": 4000} and result.plan.held_cents == 0
    assert result.context.limit_pct == 10 and result.context.budget_cents == 4000
    assert result.context.origins["budget_cents"] == "user" and result.context.origins["limit_pct"] == "scenario"
    assert result.parent_turn_id == replay["actions"]["book"]["turn"]["turn_id"]
    assert "12%" not in " ".join([result.message, *result.warnings])


def test_every_plan_adds_up_and_stays_under_its_caps(replay, fixture):
    caps = {e["id"]: e["ad_cap_cents"] for e in fixture["evidence"]}
    plans = [turn(replay, name).plan for name in replay["actions"]]
    plans = [p for p in plans if p]
    assert len(plans) == 3
    for plan in plans:
        assert sum(a.amount_cents for a in plan.allocations) + plan.held_cents == plan.budget_cents
        assert len(plan.allocations) <= fixture["max_bookings"]
        for allocation in plan.allocations:
            assert allocation.amount_cents <= fixture["scope_cap_cents"]
            assert caps[allocation.ad_id] is None or allocation.amount_cents <= caps[allocation.ad_id]


def played(changed: dict, action: str) -> TurnResult:
    return TurnResult.model_validate(adapter().build_replay(changed)["actions"][action]["turn"])


def test_the_answers_follow_the_evidence(fixture):
    fixture["evidence"][1]["uninstalls"] = 2  # 8%: the video now passes and is cheaper
    assert booked(played(fixture, "book")) == {"sample-video": 7000}


def test_evidence_published_after_the_cutoff_is_not_used(fixture):
    fixture["evidence"][1]["reported_on"] = "2026-06-09"
    result = played(fixture, "change")
    assert booked(result) == {"sample-text": 5500}
    assert "sample-video" not in rows(result) and "sample-video" not in {c.id for c in result.citations}


@pytest.mark.parametrize("change", [{"status": "pending"}, {"eligible": False}, {"orders": 0}],
                         ids=["pending", "ineligible", "no-orders"])
def test_an_ad_that_cannot_be_judged_is_not_booked(fixture, change):
    fixture["evidence"][0].update(change)
    result = played(fixture, "book")
    assert result.plan.allocations == () and result.plan.held_cents == 10000


def test_a_ceiling_nothing_meets_books_nothing(fixture):
    fixture["secondary"]["limit_pct"] = 1
    result = played(fixture, "book")
    assert result.plan.allocations == () and result.plan.held_cents == 10000


def test_the_ceiling_includes_its_own_value(fixture):
    fixture["secondary"]["limit_pct"] = 4
    assert booked(played(fixture, "book")) == {"sample-text": 5500}


# ---------- the file ----------

def test_the_file_asks_for_nothing_outside_itself(built):
    assert f'<meta http-equiv="Content-Security-Policy" content="{CSP}">' in built
    for needle in ("http:", "https:", "fetch(", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon",
                   "import(", "@import", "url(", "<link", " src=", "/api/", "X-Desk-Token", "connect-src"):
        assert needle not in built, needle


def test_the_file_holds_no_path_of_this_computer(built):
    lowered = built.lower()
    for place in (ROOT, Path.home()):
        for form in (str(place), place.as_posix(), str(place).replace("\\", "\\\\")):
            assert form.lower() not in lowered
    assert not re.search(r"(?<![A-Za-z0-9])[A-Za-z]:(?:\\{1,2}|/)[A-Za-z0-9_.]", built)
    assert "/home/" not in built and "/Users/" not in built


def test_the_file_holds_no_dataset_brand_or_record_id(built, dataset_dir):
    brands = set()
    for path in dataset_dir.glob("*.sqlite"):
        connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            for (name,) in connection.execute("select name from sqlite_master where type='table'").fetchall():
                if "brand" in [r[1] for r in connection.execute(f"pragma table_info({name})")]:
                    brands |= {r[0] for r in connection.execute(f"select distinct brand from {name}") if r[0]}
        finally:
            connection.close()
    assert "Starbucks" in brands
    assert [b for b in brands if re.search(rf"(?<!\w){re.escape(b)}(?!\w)", built)] == []
    assert not re.search(r"(?<![A-Za-z])(?:case|campaign|scope|ad|report|limit|delivery)_\d+", built)


def test_it_is_labelled_precomputed_and_has_no_chat_box(built):
    assert "precomputed example" in built.lower()
    for name in ("common.js", "artifacts.js", "answer.js", "replay.js"):
        script = UI_DIR.joinpath(name).read_text(encoding="utf-8")
        for box in ('el("textarea"', 'type: "text"', 'type: "search"'):
            assert box not in script, f"{name}: {box}"


def test_the_live_app_and_the_demo_share_the_renderers(built):
    live = importlib.import_module("scripts.build_ui").page({})
    for name in ("common.js", "artifacts.js", "answer.js"):
        shared = UI_DIR.joinpath(name).read_text(encoding="utf-8")
        assert shared in built and shared in live, name


def test_no_script_builds_markup_from_data():
    scripts = sorted(UI_DIR.glob("*.js"))
    assert len(scripts) >= 6
    for path in scripts:
        text = path.read_text(encoding="utf-8")
        for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                       "</script"):
            assert unsafe not in text, f"{path.name}: {unsafe}"


@pytest.mark.parametrize("which", ["demo", "live"])
def test_each_bundled_script_is_valid_javascript(built, tmp_path, which):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    text = built if which == "demo" else importlib.import_module("scripts.build_ui").page({})
    script = tmp_path / "bundle.js"
    script.write_text(text.split("<script>\n", 1)[1].rsplit("\n</script>", 1)[0], encoding="utf-8")
    checked = subprocess.run([node, "--check", str(script)], capture_output=True, text=True, timeout=60)
    assert checked.returncode == 0, checked.stderr


# ---------- the build ----------

_watch: list | None = None


def _audit(event: str, args: tuple) -> None:
    if _watch is not None and event in ("open", "os.listdir", "os.scandir", "glob.glob"):
        _watch.append((event, args[0]))


sys.addaudithook(_audit)  # an audit hook cannot be removed: it records only while a list is set


def test_building_reads_nothing_outside_the_allowlist():
    global _watch
    module = build_demo()
    module.page()  # whatever Python imports on first use is imported now
    _watch = []
    try:
        module.page()
        events = _watch
    finally:
        _watch = None
    installed = [Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve()]
    read = set()
    for event, target in events:
        if isinstance(target, int):
            continue
        path = Path(target.decode() if isinstance(target, bytes) else str(target or ".")).resolve()
        if any(path.is_relative_to(place) for place in installed) or not path.is_relative_to(ROOT):
            continue
        assert event == "open", f"the build walked a folder: {path}"
        read.add(path.relative_to(ROOT).as_posix())
    assert read == set(module.ALLOWLIST)
    assert not any(part in name for name in module.ALLOWLIST for part in ("dataset", "runs", "traces", ".env", "*"))


def copied(tmp_path: Path) -> Path:
    """A project holding the allowlisted files and some things that must never be picked up."""
    for name in build_demo().ALLOWLIST:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    for name in ("code/.env", "dataset/brands.csv", "code/runs/one.json", "code/traces/one.json"):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("CANARY-must-not-be-published", encoding="utf-8")
    return tmp_path


def test_the_allowlisted_files_alone_are_enough(tmp_path, built):
    text = build_demo().page(copied(tmp_path))
    assert text == built and "CANARY" not in text


def test_the_command_of_the_brief_writes_the_file(tmp_path, built):
    out = tmp_path / "dist" / "index.html"
    ran = subprocess.run([sys.executable, "code/scripts/build_demo.py", "--out", str(out)], cwd=ROOT,
                         capture_output=True, text=True, timeout=120)
    assert ran.returncode == 0, ran.stderr
    assert out.read_text(encoding="utf-8") == built


def test_it_never_writes_over_its_own_inputs_or_a_non_page(tmp_path, monkeypatch):
    root = copied(tmp_path)
    module = build_demo()
    monkeypatch.setattr(module, "ROOT", root)
    template = root / "code" / "scripts" / "ui" / "page.html"
    before = template.read_bytes()
    assert module.main(["--out", str(template)]) == 2 and template.read_bytes() == before
    assert module.main(["--out", str(root / "dataset" / "index.html")]) == 2
    assert module.main(["--out", str(tmp_path / "page.csv")]) == 2 and not (tmp_path / "page.csv").exists()


@pytest.mark.parametrize("planted", ["https://example.test/x", "C:\\\\Users\\\\someone\\\\file",
                                     "sk-" + "air-v1-0123456789abcdef"], ids=["url", "path", "key"])
def test_a_fixture_that_would_publish_something_private_is_refused(tmp_path, monkeypatch, planted):
    root = copied(tmp_path)
    path = root / "code" / "demo" / "demo_fixture.json"
    fixture = json.loads(path.read_text(encoding="utf-8"))
    fixture["placement"] = planted
    path.write_text(json.dumps(fixture), encoding="utf-8")
    module = build_demo()
    monkeypatch.setattr(module, "ROOT", root)
    assert module.main(["--out", str(tmp_path / "index.html")]) == 2 and not (tmp_path / "index.html").exists()
