"""Phase 5: comparisons, test cost, media frames, creative checks and recommendations. Fake model only."""
import io
import json

import pytest
from PIL import Image

from campaign_agent.creative.compare import analyzed_comparisons, proposed_comparison
from campaign_agent.creative.media import MediaLibrary
from campaign_agent.creative.recommend import recommendations
from campaign_agent.creative.test_cost import feasibility
from campaign_agent.data.dossier import build_dossier
from campaign_agent.llm.client import FakeBackend, LLMClient
from campaign_agent.metrics.engine import compute
from campaign_agent.planning.pipeline import run_case
from campaign_agent.planning.terms import Term
from campaign_agent.planning.verify_terms import verify
from tests.test_pipeline import NOTE, SETTINGS, accept, errors, funded


def option(label, total, minimum, per_day, available):
    return Term("test_option", "ad-limit_698", "q", fields={
        "label": label, "total_usd": total, "min_per_arm": minimum, "per_day_per_arm": per_day,
        "available_per_arm": available, "start_date": "2026-02-22", "review_days": 2})


SLOTS = [option("Standard", 28, 24, 12, 30), option("Accelerated", 22, 16, 16, 17)]


@pytest.mark.parametrize("deadline, label, cost, fits_deadline", [
    ("2026-02-25", "Accelerated", 22, True),  # standard: 22 + 2 delivery days + 2 review days = 26 February
    ("2026-02-26", "Standard", 28, True),  # the largest feasible slot
    (None, "Standard", 28, None),
])
def test_the_largest_slot_that_fits_money_users_and_date_is_chosen(deadline, label, cost, fits_deadline):
    found = feasibility(SLOTS, available=40.0, arms=2, deadline=deadline, preferred=None)
    assert (found.label, found.fields["estimated_cost_usd"], found.fields["fits_budget"]) == (label, cost, True)
    assert found.fields.get("fits_deadline") == fits_deadline and ("fits_deadline" in found.fields) == bool(deadline)
    assert found.fields["available_for_test_usd"] == 40


def test_a_setup_fee_is_charged_once_and_a_shortfall_is_stated():
    paid = Term("test_option", "case_x", "q", fields={"arm_price_usd": 19, "fee_usd": 5})
    assert feasibility([paid], 50.0, 2, None, None).fields["estimated_cost_usd"] == 43
    floor = Term("min_media_per_arm", "case_637", "q", value=25)
    short = feasibility([floor], 30.0, 2, None, None)
    assert short.fields == {"estimated_cost_usd": 50, "available_for_test_usd": 30, "fits_budget": False}
    assert "$15 per arm" in short.sentence and "$20 short" in short.sentence
    assert feasibility([], 30.0, 2, "2026-02-25", None) is None  # no price was given


def test_a_slot_without_enough_users_does_not_fit():
    scarce = option("Small", 10, 40, 40, 17)
    found = feasibility([scarce], 100.0, 2, None, None)
    assert found.fields["fits_budget"] is True and "not enough eligible people" in found.sentence


@pytest.fixture(scope="module")
def library(dataset_dir, tmp_path_factory):
    return MediaLibrary(dataset_dir, tmp_path_factory.mktemp("media"))


def test_images_and_video_frames_are_small_jpegs(library):
    shots = library.shots(["media/flipkart/apparel-first-order-2747340085716616.jpg"])
    assert [label for label, _ in shots] == ["image 1"]
    assert max(Image.open(io.BytesIO(shots[0][1])).size) <= 768
    video = "media/starbucks/scheduled-pickup-1094349916323568.mp4"
    frames = library.shots([video], windows=[(0, 3000), (4000, 7800)])
    assert [label for label, _ in frames] == ["00:01.5", "00:05.9"]
    assert all(data.startswith(b"\xff\xd8") for _, data in frames)
    assert 1 <= len(library.shots([video])) <= 3
    assert library.shots(["media/flipkart/missing.jpg"]) == [] and library.shots([]) == []
    assert library.shots(["../sample_output.csv"]) == []  # only files under the media folder


def test_completed_comparisons_report_every_arm_from_the_records(store):
    dossier = build_dossier(store, "case_01")
    item, = analyzed_comparisons(dossier, compute(dossier), {"ab-test_01": "Text is the version to book."})
    assert (item["status"], item["comparison_id"], item["arms"]) == ("analyzed", "ab-test_01", ["arm_01", "arm_02"])
    assert item["varied"] and item["held_fixed"] and all(isinstance(v, str) for v in item["varied"])
    finding = item["finding"]
    for expected in ("arm_01", "arm_02", "$72", "12 ", "12%", "misses the 10% limit", "Text is the version to book."):
        assert expected in finding, expected


def test_recommendations_keep_to_real_ads_and_use_the_recorded_timestamp(store):
    dossier = build_dossier(store, "case_34")
    bundle = compute(dossier)
    edit = {"ad_variant_id": "ad_13", "element": "opening shot", "proposed_change": "Open on the selector.",
            "reference": "somewhere in the middle", "reason": "More clicks there.", "source_id": "video-segment_473"}
    items = [edit, {**edit, "ad_variant_id": "ad_999"}, {**edit, "element": ""},
             {**edit, "source_id": "video-segment_1"}]
    kept = recommendations(items, dossier, bundle)
    assert len(kept) == 2 and kept[0]["reference"] == "00:04–00:07.8"
    assert kept[1]["source_id"] == "ad_13"  # an unknown source is replaced by the ad it is about


def model(spec, plan, vision=None):
    def reply(name, messages, params):
        system, content = messages[0]["content"], messages[1]["content"]
        if isinstance(content, list):  # a picture was attached
            content = content[0]["text"]
        if system.startswith(("You check one advertisement", "You describe one advertisement")):
            return vision(json.loads(content)) if vision else {"meets": None, "evidence": "", "shows": "a picture"}
        if system.startswith("You read one advertising budget request"):
            return spec
        return plan(json.loads(content))

    return FakeBackend(reply)


def run(store, case_id, spec, plan, library=None, vision=None):
    backend = model({"terms": [], **spec}, plan, vision)
    client = LLMClient(backend, SETTINGS, sleep=lambda _: None)
    return run_case(store, case_id, client, media=library), backend


def test_a_wanted_test_is_proposed_and_the_timestamp_comes_from_the_report(store, dataset_dir, tmp_path, library):
    test = {"arms": ["current opening", "selector first"], "varied": ["opening shot"], "held_fixed": ["copy"],
            "decision_rule": "Switch if the selector cut is cheaper per first order.", "test_option_label": None}
    edit = {"ad_variant_id": "ad_13", "element": "opening shot", "proposed_change": "Open on the selector.",
            "reference": "", "reason": "It draws more clicks.", "source_id": "video-segment_473"}
    plan = lambda p: accept(p, proposed_test=test, creative_recommendations=[edit])
    result, _ = run(store, "case_34", {"test_wanted": True, "creative_wanted": True}, plan, library)
    proposed, = json.loads(result.row["comparisons_json"])
    assert (proposed["status"], proposed["comparison_id"]) == ("proposed", None)
    assert "seven day uninstall rate" in proposed["decision_rule"] and "10%" in proposed["decision_rule"]
    creative, = json.loads(result.row["creative_recommendations_json"])
    assert creative["reference"] == "00:04–00:07.8"
    refs = [r["source_id"] for r in json.loads(result.row["evidence_refs_json"])]
    assert "video-segment_473" in refs and errors(store, dataset_dir, tmp_path, result) == []


def test_a_wanted_test_that_is_missing_is_asked_for_once_and_nothing_else_is_lost(store):
    result, backend = run(store, "case_34", {"test_wanted": True}, accept)
    assert result.trace["plan_stage"] == "fallback" and result.trace["plan"]["rationale"] == NOTE
    assert json.loads(result.row["comparisons_json"]) == [] and len(backend.calls) >= 4


def test_nothing_is_compared_or_recommended_unless_asked(store):
    edit = {"ad_variant_id": "ad_13", "element": "copy", "proposed_change": "x", "source_id": "ad_13"}
    result, _ = run(store, "case_34", {}, lambda p: accept(p, creative_recommendations=[edit]))
    assert result.row["comparisons_json"] == "[]" and result.row["creative_recommendations_json"] == "[]"


@pytest.mark.parametrize("meets, expected", [
    (True, {("ad_13", "scope_29"): 110, ("ad_12", "scope_110"): 55}),
    (False, {("ad_13", "scope_29"): 110}),
    (None, {("ad_13", "scope_29"): 110}),
])
def test_a_booking_note_condition_is_checked_on_the_ad_that_would_be_booked(store, library, meets, expected):
    term = {"kind": "creative_condition", "source_id": "ad-limit_01",
            "quote": "Boston operations cleared up to $55", "text": "the cup is visible"}
    seen = []

    def vision(payload):
        seen.append(payload)
        return {"meets": meets, "evidence": "the copy names a pickup time", "shows": "copy only"}

    result, _ = run(store, "case_01", {"terms": [term]}, accept, library, vision)
    assert funded(result) == expected
    checks = result.trace["media_checks"]
    assert any(c["ad_id"] == "ad_12" and c["scope_id"] == "scope_110" and c["meets"] is meets for c in checks)


def test_a_test_allowed_only_on_a_zero_count_is_refused_when_the_count_is_not_zero(store):
    term = {"kind": "conditional_test", "source_id": "case_34", "quote": "Seattle has already assigned",
            "ad_id": "ad_13"}
    test = {"arms": ["a", "b"], "varied": ["opening"], "held_fixed": ["copy"], "decision_rule": "Switch if cheaper."}
    result, _ = run(store, "case_34", {"terms": [term], "test_wanted": True},
                    lambda p: accept(p, proposed_test=test))
    assert result.row["comparisons_json"] == "[]" and "count" in result.row["rationale"]


TEST = {"arms": ["current opening", "order-ahead shot first"], "varied": ["opening scene"], "held_fixed": ["copy"],
        "decision_rule": "Switch if the edit lowers cost per fulfilled first order.", "test_option_label": None}


def test_a_completed_comparison_and_a_follow_up_are_both_written(store, dataset_dir, tmp_path):
    plan = lambda p: accept(p, proposed_test=TEST, comparison_findings=[
        {"comparison_id": "ab-test_01", "finding": "Text is the version to book."}])
    result, _ = run(store, "case_01", {"comparison_wanted": True, "test_wanted": True}, plan)
    analyzed, proposed = json.loads(result.row["comparisons_json"])
    assert (analyzed["status"], analyzed["comparison_id"]) == ("analyzed", "ab-test_01")
    assert analyzed["finding"].endswith("Text is the version to book.") and proposed["status"] == "proposed"
    refs = [r["source_id"] for r in json.loads(result.row["evidence_refs_json"])]
    assert "ab-test_01" in refs and len(refs) == len(set(refs))
    assert errors(store, dataset_dir, tmp_path, result) == []


@pytest.mark.parametrize("case_id, allowed", [("case_55", True), ("case_83", False)])
def test_a_note_that_allows_a_test_only_on_a_settled_zero_is_applied_by_code(store, case_id, allowed):
    ad = {"case_55": "ad_46", "case_83": "ad_75"}[case_id]
    term = {"kind": "conditional_test", "source_id": case_id, "ad_id": ad,
            "quote": f"Recommend a follow-up creative test for {ad} only if the current cohort has a settled count of zero"}
    seen = []

    def plan(payload):
        seen.append(payload)
        return accept(payload, proposed_test=TEST)

    result, _ = run(store, case_id, {"terms": [term]}, plan)
    proposed = [c for c in json.loads(result.row["comparisons_json"]) if c["status"] == "proposed"]
    assert bool(proposed) is allowed and seen[0]["wanted"]["proposed_test"] is allowed
    assert ("No follow-up test" in result.row["rationale"]) is not allowed
    assert allowed or "settled" in result.row["rationale"]


def seen_payload(store, case_id, spec, **changes):
    seen = []

    def plan(payload):
        seen.append(payload)
        return accept(payload, **changes)

    result, _ = run(store, case_id, spec, plan)
    return seen[0], result


def test_peer_ad_copy_is_shown_only_when_the_question_is_about_peers(store):
    payload, _ = seen_payload(store, "case_33", {})
    assert {p["brand"] for p in payload["peer_ads"]} == {"Meesho"} and all(p["copy"] for p in payload["peer_ads"])
    assert not {p["id"] for p in payload["peer_ads"]} & {a["id"] for a in payload["ads"]}
    assert "peer_ads" not in seen_payload(store, "case_01", {})[0]


def test_the_best_segment_of_each_ad_is_marked_by_code(store):
    payload, _ = seen_payload(store, "case_34", {"creative_wanted": True})
    best = [s for s in payload["segments"] if s.get("best_cta")]
    assert [s["segment_id"] for s in best if s["ad_id"] == "ad_13"] == ["video-segment_473"]
    assert len(best) == len({s["ad_id"] for s in payload["segments"]})
    assert best[0]["cta_clicks_per_100_starts"] is not None


def test_whole_numbers_are_shown_without_a_decimal_point(store):
    payload, _ = seen_payload(store, "case_01", {})
    assert type(payload["request"]["secondary_limit_pct"]) is int and type(payload["request"]["budget_usd"]) is int


@pytest.mark.parametrize("rule, appended", [
    ("Switch only if uninstalls are <= 10.0% on both arms.", False),
    ("Switch only if uninstalls stay at or below 10 %.", False),
    ("Switch if it is cheaper after 110 orders.", True),
])
def test_the_limit_is_added_to_a_decision_rule_only_when_it_is_missing(rule, appended):
    request = {"secondary_limit_pct": 10.0, "secondary_metric": "seven_day_uninstall_rate", "secondary_operator": "<="}
    test = {"arms": ["a", "b"], "varied": ["x"], "held_fixed": [], "decision_rule": rule}
    found = proposed_comparison(test, request, {})["decision_rule"]
    assert ("Both arms must keep" in found) is appended


def test_a_comparison_names_the_format_change_and_states_shared_wording_once(store):
    dossier = build_dossier(store, "case_01")
    item, = analyzed_comparisons(dossier, compute(dossier), {})
    assert len(item["held_fixed"]) == 1 and "control" not in item["held_fixed"][0]
    assert any("video" in v and "text only" in v for v in item["varied"])
    assert "12 outcomes" in item["finding"]


def test_metric_names_reach_the_client_as_words(store):
    test = {**TEST, "decision_rule": "Switch if first_fulfilled_attributed_app_order costs less."}
    _, result = seen_payload(store, "case_01", {"test_wanted": True}, proposed_test=test,
                             rationale="The video misses the seven_day_uninstall_rate limit.")
    assert "seven day uninstall rate limit" in result.row["rationale"]
    assert "_" not in json.loads(result.row["comparisons_json"])[-1]["decision_rule"]


AMUL = "media/amul/nashik-scooping-parlour-1931441694681199.jpg"


def test_a_render_rule_crops_the_picture_before_it_is_looked_at(library):
    whole, = library.shots([AMUL])
    cut, = library.shots([AMUL], keep_top=76)
    (width, height), (cut_width, cut_height) = (Image.open(io.BytesIO(shot[1])).size for shot in (whole, cut))
    assert cut_width == width and cut_height == round(height * 0.76)


def test_a_cleared_crop_is_what_the_media_check_sees(store, library):
    rule = "the only cleared render of the common storefront photo is the top 76% of its height"
    terms = [{"kind": "creative_condition", "source_id": source, "quote": rule, "text": "no other store address",
              "fields": {"keep_top_pct": 76}} for source in ("ad-limit_703", "ad-limit_704")]
    seen = []

    def vision(payload):
        seen.append(payload)
        return {"meets": True, "evidence": "no address in the render", "shows": "a parlour"}

    result, _ = run(store, "case_52", {"terms": terms}, accept, library, vision)
    single = [p for p in seen if "versions" not in p]  # the joint look repeats them per version
    assert single and all(p["render"] == "top 76% of the image" for p in single)
    assert funded(result) and all(c["meets"] is True for c in result.trace["media_checks"])


def test_the_media_check_is_told_how_many_images_the_ad_has(store, library):
    note = "The paid unit accepts exactly one image."
    term = {"kind": "creative_condition", "source_id": "ad-limit_665", "quote": note, "text": "one image only"}
    seen = []

    def vision(payload):
        seen.append(payload)
        return {"meets": False, "evidence": "several images", "shows": "a case"}

    run(store, "case_188", {"terms": [term]}, accept, library, vision)
    assert {p.get("image_count") for p in seen if "versions" not in p} == {8, 1}  # a single image is stated too, not left to guess


SLOT_ROWS = [
    {"label": "Standard", "total_usd": 28, "arms": 2, "min_per_arm": 24, "available_per_arm": 30, "per_day_per_arm": 12,
     "quote": "Standard costs $28 total, needs 24 assigned users per arm, has 30 available per arm in total, and "
              "delivers 12 per arm per day."},
    {"label": "Accelerated", "total_usd": 22, "arms": 2, "min_per_arm": 16, "available_per_arm": 17,
     "per_day_per_arm": 16,
     "quote": "Accelerated costs $22 total, needs 16 per arm, can deliver 16 per arm per day, and has 17 approved "
              "unique users per arm in total for the entire slot."},
    {"start_date": "2026-02-22", "review_days": 2,
     "quote": "Start February 22 and allow two more days after delivery for confirmed download and failure reports."},
]


def test_slot_fields_beside_the_term_are_read_and_a_shared_date_reaches_every_slot(store):
    dossier = build_dossier(store, "case_433")
    raw = [{"kind": "test_option", "source_id": "ad-limit_698", **row} for row in SLOT_ROWS]
    terms, rejected = verify(raw, dossier)
    assert rejected == () and len(terms) == 3
    found = feasibility(terms, 30.0, 2, "2026-02-25", None)
    assert (found.label, found.fields["estimated_cost_usd"], found.fields["fits_deadline"]) == ("Accelerated", 22, True)


def test_one_served_stretch_of_video_is_looked_at_in_three_places(library):
    video = "media/starbucks/scheduled-pickup-1094349916323568.mp4"
    assert [label for label, _ in library.shots([video], windows=[(0, 6000)])] == ["00:01.5", "00:03.0", "00:04.5"]


@pytest.mark.parametrize("met, expected", [([True, True], True), ([True, False], False), ([True, None], None),
                                           ([None, False], False), ([], None)])
def test_code_decides_a_condition_from_its_separate_requirements(store, library, met, expected):
    term = {"kind": "creative_condition", "source_id": "ad-limit_01",
            "quote": "Boston operations cleared up to $55", "text": "the cup is visible"}
    reply = {"requirements": [{"need": "n", "met": value, "seen": f"part {i}"} for i, value in enumerate(met)],
             "meets": True, "shows": "copy only"}  # the list outranks a summary the model also gives
    result, _ = run(store, "case_01", {"terms": [term]}, accept, library, lambda payload: reply)
    check, = result.trace["media_checks"]
    assert check["meets"] is (expected if met else True)


def test_a_price_written_as_dollars_per_arm_counts_as_written(store):
    dossier = build_dossier(store, "case_637")
    term = {"kind": "min_media_per_arm", "source_id": "case_637", "value": 25,
            "quote": "calculate the shortfall against the $25-per-arm minimum"}
    terms, rejected = verify([term], dossier)
    assert [t.value for t in terms] == [25], rejected


def test_code_states_what_one_more_bad_event_would_do(store):
    payload, _ = seen_payload(store, "case_28", {})
    row = next(p for p in payload["placements"] if (p["ad_id"], p["scope_id"]) == ("ad_128", "scope_22"))
    assert (row["secondary"]["numerator"], row["secondary"]["denominator"]) == (1, 21)
    assert row["secondary"]["with_one_more_bad_event"] == {"value": 9.52, "meets_limit": False}
