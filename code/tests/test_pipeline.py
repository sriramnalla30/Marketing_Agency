"""Phase 4: the planner review, repair and fallback, and one case from dossier to output row. Fake model only."""
import json

import pytest

from campaign_agent.data.store import read_csv
from campaign_agent.llm.client import BackendError, FakeBackend, FatalLLMError, LLMClient
from campaign_agent.llm.env import load_settings
from campaign_agent.metrics.types import Secondary
from campaign_agent.output.writer import write_output
from campaign_agent.planning.constrain import Constraints, Option
from campaign_agent.planning.grounding import ungrounded
from campaign_agent.planning.payload import one_more
from campaign_agent.planning.pipeline import run_case
from campaign_agent.planning.planner import review
from evaluation.main import evaluate

SETTINGS = load_settings(None, {"LLM_MODEL_TEXT": "test/text", "LLM_MODEL_ESCALATE": "test/big"})
NOTE = "The funded placements clear the limit."
BLOCKED = {"fund": [{"ad_id": "ad_13", "scope_id": "scope_110"}], "rationale": NOTE}  # misses the uninstall limit
BOTH = {("ad_13", "scope_29"): 110, ("ad_12", "scope_110"): 55}


def accept(payload, **changes):
    fund = [{"ad_id": f["ad_id"], "scope_id": f["scope_id"]} for f in payload["draft"]["fund"]]
    return {"fund": fund, "rationale": NOTE, **changes}


def model(spec, *plans):
    """A fake backend: `spec` answers the request reading, `plans` answer the reviews in turn (the last repeats)."""
    remaining = list(plans) or [accept]

    def reply(name, messages, params):
        payload = json.loads(messages[1]["content"])
        if messages[0]["content"].startswith("You read one advertising budget request"):
            return spec
        if messages[0]["content"].startswith("You check one advertisement"):
            return {"meets": None, "evidence": "", "shows": ""}  # unknown, unless a test says otherwise
        plan = remaining.pop(0) if len(remaining) > 1 else remaining[0]
        return plan(payload) if callable(plan) else plan

    return FakeBackend(reply)


def run(store, case_id, *plans, spec=None):
    backend = model(spec or {"terms": []}, *plans)
    result = run_case(store, case_id, LLMClient(backend, SETTINGS, sleep=lambda _: None))
    return result, backend


def funded(result):
    return {(a["ad_variant_id"], a["scope"]["scope_id"]): a["allocation_usd"]
            for a in json.loads(result.row["allocations_json"])}


def errors(store, dataset_dir, tmp_path, result, requests="sample_marketing_requests.csv"):
    path = tmp_path / "output.csv"
    write_output(path, [result.row])
    wanted = [r for r in read_csv(dataset_dir / requests)[1] if r["case_id"] == result.row["case_id"]]
    return [f for f in evaluate(store, path, wanted, "submission") if f.severity == "error"]


def test_the_accepted_draft_is_written_and_passes_the_evaluator(store, dataset_dir, tmp_path):
    result, backend = run(store, "case_01")
    assert funded(result) == BOTH and result.row["unallocated_budget_usd"] == "15"
    assert result.trace["plan_stage"] == "draft" and len(backend.calls) == 2
    rationale = result.row["rationale"]
    assert rationale.startswith("Fund $") and "$110 for ad_13 in scope_29" in rationale and NOTE in rationale
    refs = [r["source_id"] for r in json.loads(result.row["evidence_refs_json"])]
    assert refs[0] == "case_01" and {"scope_29", "scope_110", "ad-limit_01", "outcome-report_02"} <= set(refs)
    assert len(refs) == len(set(refs)) and errors(store, dataset_dir, tmp_path, result) == []
    assert [c["purpose"] for c in result.trace["llm_calls"]] == ["spec", "planner"]
    json.dumps(result.trace)


def test_the_planner_chooses_pairs_but_never_amounts(store):
    choice = {"fund": [{"ad_id": "ad_12", "scope_id": "scope_110", "allocation_usd": 999}], "rationale": NOTE}
    result, _ = run(store, "case_01", choice)
    assert funded(result) == {("ad_12", "scope_110"): 55} and result.row["unallocated_budget_usd"] == "125"


def test_nothing_is_funded_when_the_planner_says_so(store):
    result, _ = run(store, "case_01", {"fund": [], "rationale": "Wait for the pending report."})
    assert funded(result) == {} and result.row["unallocated_budget_usd"] == "180"
    assert result.row["rationale"].startswith("Allocate nothing")


def test_a_blocked_pair_is_sent_back_once(store):
    result, backend = run(store, "case_01", BLOCKED, accept)
    assert funded(result) == BOTH and result.trace["plan_stage"] == "repaired" and len(backend.calls) == 3
    assert "G6" in {v["code"] for v in result.trace["violations"]}
    assert "G6" in backend.calls[-1][1][-1]["content"]  # the repair request says what was wrong


def test_repeated_violations_fall_back_to_the_draft(store, dataset_dir, tmp_path):
    result, backend = run(store, "case_01", BLOCKED)
    assert funded(result) == BOTH and result.trace["plan_stage"] == "fallback"
    assert [name for name, _, _ in backend.calls][1:] == ["test/text", "test/text", "test/big"]
    assert errors(store, dataset_dir, tmp_path, result) == []


def test_an_invented_number_is_never_written(store):
    result, _ = run(store, "case_01", lambda p: accept(p, rationale="It converts 42% better."))
    assert funded(result) == BOTH and result.trace["plan_stage"] == "fallback"
    assert "42" not in result.row["rationale"] and "G14" in {v["code"] for v in result.trace["violations"]}


@pytest.mark.parametrize("reply", ["not json", {"rationale": NOTE}])
def test_a_planner_that_gives_no_plan_leaves_the_draft(store, reply):
    result, _ = run(store, "case_01", reply)
    assert funded(result) == BOTH and result.trace["plan_stage"] == "fallback"
    assert result.trace["warnings"] or result.trace["violations"]


def test_running_out_of_credit_stops_the_run(store):
    def refuse(payload):
        return BackendError(402, "no credit")

    with pytest.raises(FatalLLMError):
        run(store, "case_01", refuse)


@pytest.mark.parametrize("source, quote, expected", [
    ("ad-limit_01", "Boston operations cleared up to $55", {("ad_13", "scope_29"): 110}),
    ("case_01", "propose a single opening-shot test", BOTH),  # the question's wording only advises
])
def test_only_a_booking_note_can_withhold_on_creative_grounds(store, source, quote, expected):
    term = {"kind": "creative_condition", "source_id": source, "quote": quote, "text": "the cup is visible"}
    result, _ = run(store, "case_01", spec={"terms": [term]})
    assert funded(result) == expected


def test_values_stated_in_the_question_reach_the_metrics(store, dataset_dir, tmp_path):
    terms = [{"kind": "outcome_value", "source_id": "case_36", "quote": f"${usd} for {ad}" if ad == "ad_11"
              else f"${usd} per qualifying unit for {ad}", "ad_id": ad, "value": usd}
             for ad, usd in (("ad_09", 22), ("ad_11", 25))]
    result, _ = run(store, "case_36", spec={"terms": terms})
    metrics = json.loads(result.row["decision_metrics_json"])
    assert {m["ad_variant_id"]: m["inputs"] for m in metrics} == {
        "ad_09": {"outcome_value_usd": 22, "source_id": "case_36"},
        "ad_11": {"outcome_value_usd": 25, "source_id": "case_36"}}
    assert all(m["primary"]["status"] == "confirmed" for m in metrics) and funded(result)
    assert errors(store, dataset_dir, tmp_path, result, "marketing_requests.csv") == []


def test_grounding_accepts_only_numbers_that_are_in_the_input():
    payload = {"cap": 110.0, "rate": 6.67, "note": "settles 2026-06-08, segment 00:04–00:07.8, 1,040 starts"}
    for text in ("$110 at 6.67% over 1040 starts", "settles June 8", "the cut at 00:04–00:07.8", "ad_13 in scope_29",
                 "both of the 2 arms", "a 7-day window"):
        assert ungrounded([text], payload) == [], text
    assert ungrounded(["$111 and 6.7% by 00:05"], payload) == ["00:05", "111", "6.7"]
    assert ungrounded(["a 2% rate", "$2 more"], payload) == ["2", "2"]


# ---- phase 4 review fixes ---------------------------------------------------

@pytest.mark.parametrize("fund", [
    [{"ad_variant_id": "ad_13", "scope": {"scope_id": "scope_29"}}],
    [{"ad_id": "ad_12", "scope_id": "scope_110"}, {"ad_id": "ad_13"}],
    ["ad_13 in scope_29"],
])
def test_a_fund_list_in_the_wrong_shape_never_means_fund_less(store, fund):
    result, _ = run(store, "case_01", {"fund": fund, "rationale": NOTE})
    assert funded(result) == BOTH and result.trace["plan_stage"] == "fallback"
    assert "FORMAT" in {v["code"] for v in result.trace["violations"]}


def test_a_reference_the_model_adds_is_checked_like_any_other_text(store):
    extra = [{"source_id": "placements", "detail": "a field name, not a record"},
             {"source_id": "ad_12", "detail": "Converts 4242 orders."},
             {"source_id": "ad_13", "detail": "The video ad."}]
    result, _ = run(store, "case_01", lambda p: accept(p, extra_refs=extra))
    refs = {r["source_id"]: r["detail"] for r in json.loads(result.row["evidence_refs_json"])}
    assert "placements" not in refs and "4242" not in json.dumps(refs) and refs["ad_13"] == "The video ad."
    assert "G14" in {v["code"] for v in result.trace["violations"]}


def test_listing_more_than_the_money_covers_is_sent_back_and_the_claim_is_not_repeated(store):
    everything = {"fund": [{"ad_id": "ad_13", "scope_id": "scope_29"}, {"ad_id": "ad_12", "scope_id": "scope_110"}],
                  "rationale": "Fund every one of these."}
    result, backend = run(store, "case_34", everything)  # case_34 has no money at all
    assert funded(result) == {} and "every one" not in result.row["rationale"]
    assert result.trace["plan_stage"] == "fallback" and result.trace["violations"]


def test_a_missing_value_is_said_out_loud(store):
    result, _ = run(store, "case_36")
    assert any("value per outcome" in w for w in result.trace["warnings"])


def test_suffixed_and_signed_numbers_are_checked_too():
    assert ungrounded(["3x better, a -47% change, saving $5k"], {"a": 47}) == ["3x", "5k"]
    assert ungrounded(["a -47% change"], {"a": 12}) == ["47"]
    assert ungrounded(["the 7-day window of video-segment_55 in ad_13"], {}) == []


def test_ranges_decimals_and_units_are_checked_too():
    assert ungrounded(["a 40-50% lift, 2.5x better, up 45pp"], {"a": 110}) == ["2.5x", "45pp", "40", "50"]
    assert ungrounded(["a $40-50 range and a 1,200 reach"], {"a": [40, 50, 1200]}) == []


def test_a_listed_pair_that_gets_no_money_is_sent_back_and_the_claim_dropped():
    options = tuple(Option(f"ad_{n}", f"scope_{n}", 100, None, (), None, None, 1.0) for n in (1, 2))
    constraints = Constraints(100, True, None, {}, (), options)
    both = {"fund": [{"ad_id": "ad_1", "scope_id": "scope_1"}, {"ad_id": "ad_2", "scope_id": "scope_2"}],
            "rationale": "Fund both of these."}
    client = LLMClient(FakeBackend(lambda *a: both), SETTINGS, sleep=lambda _: None)
    reviewed = review({}, constraints, client, usage=[])
    assert reviewed.stage == "fallback" and "NOFIT" in {v.code for v in reviewed.violations}
    assert reviewed.plan.fund == (("ad_1", "scope_1"), ("ad_2", "scope_2")) and reviewed.plan.rationale == ""


def test_an_id_written_with_a_space_and_a_time_written_in_seconds_are_not_inventions():
    shown = {"ads": ["ad_194"], "at": "00:05.2", "rate": 0.71}
    assert ungrounded(["ad 194 played 0-5.2 seconds: 0.71 clicks per 100 starts"], shown) == []
    assert ungrounded(["ad 999 played 6.4 seconds"], shown) == ["999", "6.4"]


def test_a_hyphenated_price_is_still_checked():
    assert ungrounded(["a $99-per-arm floor"], {"a": 25}) == ["99"]
    assert ungrounded(["the $25-per-arm floor"], {"q": "the $25-per-arm minimum"}) == []


@pytest.mark.parametrize("operator, limit, expected", [("<=", 10, (8.0, True)), (">=", 5, (0.0, False))])
def test_one_more_bad_event_moves_against_the_limit(operator, limit, expected):
    secondary = Secondary("rate", 4.0, "confirmed", operator, limit, True, 1, 25)
    assert tuple(one_more(secondary).values()) == expected
