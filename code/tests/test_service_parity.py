"""The conversation plans exactly as the command line does: one pipeline, a patched view of one request, and the
model's saved reading replayed by a stub. No network, no paid call."""
from __future__ import annotations

import json

import pytest

from campaign_agent.application.contracts import AskInput, Context, Patch
from campaign_agent.application.readings import TraceReadings, replay_client, unread_notes, visible_reading
from campaign_agent.data.dossier import build_dossier, strip_audit
from campaign_agent.data.view import RequestView
from campaign_agent.llm.client import FakeBackend, LLMClient
from campaign_agent.llm.dry import SETTINGS, dry_client
from campaign_agent.planning.pipeline import run_case
from campaign_agent.runner import run

BOSTON, SEATTLE = "scope_110", "scope_29"
NOTE_TERM = {"kind": "max_bookings", "source_id": "ad-limit_01", "quote": "Boston operations cleared up to $55",
             "count": 1}


def funded(result) -> dict:
    return {(a["ad_variant_id"], a["scope"]["scope_id"]): a["allocation_usd"]
            for a in json.loads(result.row["allocations_json"])}


# ---- the patched view -------------------------------------------------------

def test_a_view_patches_one_request_and_copies_it(store):
    before = store.request("case_01")
    view = RequestView(store, "case_01", Patch(budget_cents=4005, as_of="2026-06-04", deadline="2026-06-09",
                                               secondary_limit_pct=12))
    changed = view.request("case_01")
    assert (changed["budget_usd"], changed["as_of"], changed["decision_deadline"], changed["secondary_limit_pct"]) \
        == (40.05, "2026-06-04", "2026-06-09", 12.0)
    assert changed["split"] == before["split"] and changed["question"] == before["question"]
    changed["budget_usd"] = 0
    assert view.request("case_01")["budget_usd"] == 40.05 and store.request("case_01") == before


def test_a_view_leaves_every_other_request_alone(store):
    view = RequestView(store, "case_01", Patch(budget_cents=0))
    assert view.request("case_04") == store.request("case_04")
    assert view.hidden_after_cutoff("case_04") == store.hidden_after_cutoff("case_04")
    assert view.case_ids("sample") == store.case_ids("sample") and view.dataset_dir == store.dataset_dir


def test_hidden_records_follow_the_patched_cutoff(store):
    assert store.hidden_after_cutoff("case_01")["ad_limits"] == []
    earlier = RequestView(store, "case_01", Patch(as_of="2026-06-04"))
    hidden = earlier.hidden_after_cutoff("case_01")
    assert hidden["ad_limits"] == ["ad-limit_01"] and "secondary-report_05" in hidden["secondary_reports"]
    assert earlier.lookup("case_01")["as_of"] == "2026-06-04"
    dossier = build_dossier(earlier, "case_01")
    assert dossier["as_of"] == "2026-06-04" and dossier["ad_limits"] == []


def test_an_unpatched_view_is_the_store(store):
    view = RequestView(store, "case_01", Patch())
    assert build_dossier(view, "case_01") == build_dossier(store, "case_01")


# ---- saved readings ---------------------------------------------------------

def test_a_reading_is_read_from_a_saved_trace(tmp_path):
    (tmp_path / "case_01.json").write_text(json.dumps({
        "request": {"question": "q"}, "spec": {"test_wanted": True}, "terms": [NOTE_TERM],
        "rejected_terms": [{"term": None, "reason": "x"}]}), encoding="utf-8")
    (tmp_path / "case_02.json").write_text("not json", encoding="utf-8")
    (tmp_path / "case_03.json").write_text(json.dumps({"spec": None, "terms": []}), encoding="utf-8")
    readings = TraceReadings([tmp_path / "missing", tmp_path])
    found = readings.reading_for("case_01")
    assert found["terms"] == [NOTE_TERM] and found["spec"] == {"test_wanted": True} and found["question"] == "q"
    assert [readings.reading_for(i) for i in ("case_02", "case_03", "case_99", "../case_01")] == [None] * 4


def test_the_default_folders_hold_a_reading_of_the_first_sample():
    assert isinstance(TraceReadings.default().reading_for("case_01")["terms"], list)


def test_a_note_not_yet_written_does_not_apply(store):
    reading = {"terms": [NOTE_TERM], "spec": {}, "rejected_terms": [{"term": NOTE_TERM, "reason": "x"}]}
    later = strip_audit(build_dossier(store, "case_01"))
    earlier = strip_audit(build_dossier(RequestView(store, "case_01", Patch(as_of="2026-06-04")), "case_01"))
    assert visible_reading(reading, later)["terms"] == [NOTE_TERM]
    assert visible_reading(reading, earlier) == {"terms": [], "spec": {}, "rejected_terms": []}
    assert unread_notes(earlier, later) == []  # a note that is gone is not an unread one
    assert unread_notes(later, earlier) == ["ad-limit_01"]  # a note the saved reading never saw is


def test_replaying_a_reading_applies_its_rules(store):
    free = run_case(store, "case_01", replay_client({"terms": [], "spec": {}}))
    bound = run_case(store, "case_01", replay_client({"terms": [NOTE_TERM | {"quote": "cleared up to $55"}]}))
    assert funded(free) == {("ad_13", SEATTLE): 110, ("ad_12", BOSTON): 55}
    assert bound.trace["terms"] == []  # the number 1 is not written in the note, so it is refused as before
    priced = {"kind": "booking_price", "source_id": "ad-limit_01", "quote": "cleared up to $55", "value": 55}
    assert run_case(store, "case_01", replay_client({"terms": [priced]})).trace["terms"][0]["value"] == 55


def test_a_refused_restriction_stays_unread_when_replayed(store):
    refused = {"term": {"kind": "no_rollout", "source_id": "ad-limit_01", "quote": "nothing may run"}, "reason": "x"}
    result = run_case(store, "case_01", replay_client({"terms": [], "rejected_terms": [refused]}))
    assert ("ad_12", BOSTON) not in funded(result)


# ---- the pipeline seam ------------------------------------------------------

def test_without_a_limit_the_pipeline_is_unchanged(store):
    assert run_case(store, "case_01", dry_client()).row == run_case(store, "case_01", dry_client(), only=None).row


@pytest.mark.parametrize("only, expected", [
    ({"scope_ids": {BOSTON}}, {("ad_12", BOSTON): 55}),
    ({"ad_ids": {"ad_13"}}, {("ad_13", SEATTLE): 110}),
    ({"scope_ids": {BOSTON}, "ad_ids": {"ad_13"}}, {}),
    ({"scope_ids": set()}, {}),  # an empty choice funds nothing; it is not "no limit"
    ({"ad_ids": set()}, {}),
])
def test_only_here_funds_nothing_elsewhere(store, only, expected):
    result = run_case(store, "case_01", dry_client(), only=only)
    assert funded(result) == expected


# ---- parity with the command line -------------------------------------------

def stub(reading_terms=()):
    """The same stand-in model for both paths: it states these terms and accepts the drafted plan."""
    def reply(model, messages, params):
        if messages[0]["content"].startswith("You read one advertising budget request"):
            return {"terms": list(reading_terms)}
        if messages[0]["content"].startswith("You check one advertisement"):
            return {"meets": None, "evidence": "", "shows": ""}
        draft = json.loads(messages[1]["content"])["draft"]["fund"]
        return {"fund": [{"ad_id": f["ad_id"], "scope_id": f["scope_id"]} for f in draft], "rationale": ""}

    return LLMClient(FakeBackend(reply), SETTINGS)


class Saved:
    def __init__(self, reading):
        self.reading = reading

    def reading_for(self, scenario_id):
        return self.reading


def desk_for(store, tmp_path, reading, live=None):
    from campaign_agent.application.service import DeskService
    from campaign_agent.conversation.repository import SqliteRepository

    return DeskService(store, SqliteRepository(tmp_path / "desk.sqlite"), data_version="test",
                       readings=Saved(reading), live_client_factory=live)


def booked(service, mode="offline"):
    context = Context(thread_id=service.create_thread())
    return service.ask(context, AskInput(client_request_id="r", scenario_id="case_01", mode=mode))


def allocations(turn, store) -> dict:
    return {(a.ad_id, a.scope_id): a.amount_cents / 100 for a in turn.plan.allocations}


def test_the_desk_and_the_command_line_book_the_same(store, tmp_path):
    command_line = run(store, ["case_01"], stub(), run_dir=tmp_path / "run").rows[0]
    expected = {(a["ad_variant_id"], a["scope"]["scope_id"]): a["allocation_usd"]
                for a in json.loads(command_line["allocations_json"])}

    offline = booked(desk_for(store, tmp_path / "a", {"terms": []}))
    assert offline.status == "answered" and allocations(offline, store) == expected
    assert offline.usage.calls == 0 and offline.usage.cost_usd == 0.0 and offline.plan.drafted_by == "code"

    live = booked(desk_for(store, tmp_path / "b", None, live=stub), mode="live")
    assert live.status == "answered" and allocations(live, store) == expected and live.usage.calls >= 2


def test_plan_one_is_the_command_line_row(store, tmp_path):
    from campaign_agent.application.service import plan_one

    command_line = run(store, ["case_01"], stub(), run_dir=tmp_path / "run").rows[0]
    assert plan_one(store, "case_01", stub()).row == command_line


# ---- what an earlier review refused ------------------------------------------

def test_a_reading_remembers_what_the_review_took_out_of_the_draft(tmp_path):
    def booking(ad: str, usd: int) -> dict:
        return {"ad_variant_id": ad, "scope": {"scope_id": "scope_1"}, "allocation_usd": usd}

    def review(*kept: dict) -> dict:
        trace = {"spec": {}, "terms": [], "draft": [booking("ad_1", 5), booking("ad_2", 5)],
                 "final_row": {"allocations_json": json.dumps(kept)}}
        (tmp_path / "case_01.json").write_text(json.dumps(trace), encoding="utf-8")
        return TraceReadings([tmp_path]).reading_for("case_01")

    less = review(booking("ad_2", 5))
    assert less["declined"] == [["ad_1", "scope_1"]] and less["withheld"] is True
    assert review()["withheld"] is True
    moved = review(booking("ad_3", 5), booking("ad_2", 5))  # the same money, one booking on another video
    assert moved["declined"] == [["ad_1", "scope_1"]] and moved["withheld"] is False


@pytest.mark.parametrize("withheld, status", [(True, "partial"), (False, "answered")])
def test_booking_what_the_review_did_not_is_said_and_withheld_money_is_not_settled(store, tmp_path, withheld, status):
    reading = {"terms": [], "declined": [["ad_12", BOSTON]], "withheld": withheld}
    turn = booked(desk_for(store, tmp_path, reading))
    assert turn.status == status and turn.plan is not None
    assert any("review" in w and "Boston" in w for w in turn.warnings)
