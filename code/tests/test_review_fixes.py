"""Phase 5 review findings: nothing fails open, and nothing is dropped without saying so. Fake model only."""
import json

import pytest
from PIL import Image

from campaign_agent.creative.compare import _assignment, facts
from campaign_agent.creative.media import MediaLibrary
from campaign_agent.creative.recommend import recommendations
from campaign_agent.creative.test_cost import feasibility
from campaign_agent.data.dossier import build_dossier
from campaign_agent.metrics.engine import compute
from campaign_agent.metrics.types import Arm
from campaign_agent.output.refs import evidence_refs
from campaign_agent.planning.grounding import ungrounded
from campaign_agent.planning.terms import Term
from campaign_agent.planning.verify_terms import verify
from tests.test_creative import SLOT_ROWS, TEST, library, run  # noqa: F401  (library is a fixture)
from tests.test_pipeline import NOTE, accept, errors, funded

CUP = {"kind": "creative_condition", "source_id": "ad-limit_01", "quote": "Boston operations cleared up to $55",
       "text": "the cup is visible"}
BOTH = {("ad_13", "scope_29"): 110, ("ad_12", "scope_110"): 55}
WITHOUT_BOSTON = {("ad_13", "scope_29"): 110}
VIDEO = "media/starbucks/scheduled-pickup-1094349916323568.mp4"
PICTURE = "media/flipkart/apparel-first-order-2747340085716616.jpg"


def met(payload):
    return {"meets": True, "evidence": "seen", "shows": "a cup"}


def purposes(result):
    return [c["purpose"] for c in result.trace["llm_calls"]]


# ---- a rule that could not be read never opens the door --------------------------------------------------

@pytest.mark.parametrize("keep", ["80%", 100, 55.5])
def test_a_booking_rule_that_is_still_refused_keeps_its_booking_withheld(store, dataset_dir, tmp_path, keep):
    bad = {**CUP, "fields": {"keep_top_pct": keep}}
    result, _ = run(store, "case_01", {"terms": [bad]}, accept)
    assert funded(result) == WITHOUT_BOSTON and "spec_retry" in purposes(result)
    assert "could not be verified" in result.row["rationale"]
    assert any("creative_condition" in w for w in result.trace["warnings"])
    assert errors(store, dataset_dir, tmp_path, result) == []


def test_a_test_condition_that_is_still_refused_stops_the_test(store):
    bad = {"kind": "conditional_test", "source_id": "case_34", "quote": "only while nothing at all has happened",
           "ad_id": "ad_13"}
    result, _ = run(store, "case_34", {"terms": [bad], "test_wanted": True},
                    lambda p: accept(p, proposed_test=TEST))
    assert result.row["comparisons_json"] == "[]"
    assert "could not be verified" in result.row["rationale"]


def test_a_labelled_slot_with_no_price_is_refused_not_read_as_a_shared_date(store):
    slot = {"kind": "test_option", "source_id": "ad-limit_698",
            "fields": {"label": "Accelerated", "start_date": "2026-02-22", "review_days": 2},
            "quote": SLOT_ROWS[2]["quote"]}
    terms, rejected = verify([slot], build_dossier(store, "case_433"))
    assert terms == () and rejected[0]["reason"].startswith("a test option needs")


# ---- media: a pass needs everything to have been seen, in the right shape --------------------------------

def test_what_could_not_be_read_is_listed(dataset_dir, tmp_path):
    shown = MediaLibrary(dataset_dir, tmp_path)
    missed: list = []
    assert [label for label, _ in shown.shots([PICTURE, "media/flipkart/gone.jpg"], missed=missed)] == ["image 1"]
    assert len(missed) == 1 and "gone.jpg" in missed[0]


def test_an_oversized_picture_is_skipped_not_fatal(dataset_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10)
    missed: list = []
    assert MediaLibrary(dataset_dir, tmp_path).shots([PICTURE], missed=missed) == [] and missed


def test_the_last_played_stretch_is_always_looked_at(library):
    windows = [(0, 1500), (1500, 3000), (3000, 4500), (4500, 6000)]
    some = [label for label, _ in library.shots([VIDEO], windows=windows)]
    assert len(some) == 3 and some[0] == "00:00.8" and some[-1] == "00:05.2"
    assert len(library.shots([VIDEO], windows=windows, every_window=True)) == 4


class Partial(MediaLibrary):
    """Reads what it can and says one file was not seen."""

    def shots(self, paths, windows=None, keep_top=None, **options):
        found = super().shots(paths, windows, keep_top, **options)
        if options.get("missed") is not None:
            options["missed"].append("one file was not read")
        return found


def test_a_condition_cannot_pass_on_part_of_the_media(store, dataset_dir, tmp_path):
    result, _ = run(store, "case_01", {"terms": [CUP]}, accept, Partial(dataset_dir, tmp_path), met)
    assert funded(result) == WITHOUT_BOSTON
    assert result.trace["media_checks"][0]["meets"] is None
    assert any("ad_12" in w for w in result.trace["warnings"])


def test_every_image_of_an_ad_reaches_its_condition_check(store, library):
    term = {"kind": "creative_condition", "source_id": "ad-limit_665", "quote": "The paid unit accepts exactly one image.",
            "text": "one image only"}
    result, _ = run(store, "case_188", {"terms": [term]}, accept, library, met)
    assert 8 in {len(check["frames"]) for check in result.trace["media_checks"]}


@pytest.mark.parametrize("listed, expected", [
    (["cup visible: NO"], None),
    ({"need": "cup", "met": False}, None),
    ([{"need": "cup", "met": True}, "no other address: NOT MET"], None),
    ([{"need": "cup", "met": False}, "noise"], False),
])
def test_requirements_in_the_wrong_shape_never_pass(store, library, listed, expected):
    reply = {"requirements": listed, "meets": True, "evidence": "", "shows": "x"}
    result, _ = run(store, "case_01", {"terms": [CUP]}, accept, library, lambda payload: reply)
    check, = result.trace["media_checks"]
    assert check["meets"] is expected and funded(result) == WITHOUT_BOSTON


def test_an_unverified_condition_is_warned_and_stated_even_when_the_model_wrote_a_rationale(store):
    result, _ = run(store, "case_01", {"terms": [CUP]}, accept)  # no media library at all
    assert funded(result) == WITHOUT_BOSTON and NOTE in result.row["rationale"]
    assert "could not be verified" in result.row["rationale"]
    assert any("ad_12" in w for w in result.trace["warnings"])


def test_without_a_media_library_the_reason_given_is_the_library_not_the_file(store):
    term = {"kind": "creative_condition", "source_id": "ad-limit_665", "quote": "The paid unit accepts exactly one image.",
            "text": "one image only"}
    result, _ = run(store, "case_188", {"terms": [term]}, accept)
    evidence = {check["evidence"] for check in result.trace["media_checks"]}
    assert evidence == {"no media library was given, so nothing was looked at"}


def test_a_description_that_says_nothing_is_warned(store, library):
    result, _ = run(store, "case_01", {"needs_vision": True}, accept, library, lambda payload: {"description": "x"})
    assert result.trace["media"] == [] and any("description" in w for w in result.trace["warnings"])


# ---- tests: what was not checked or not designed is said ------------------------------------------------

def test_a_missing_design_is_said_and_not_dressed_as_a_proposal(store):
    term = {"kind": "min_media_per_arm", "source_id": "case_637", "value": 25,
            "quote": "calculate the shortfall against the $25-per-arm minimum"}
    result, _ = run(store, "case_637", {"terms": [term], "test_wanted": True}, accept)
    assert result.row["comparisons_json"] == "[]"
    assert "No follow-up test design was produced" in result.row["rationale"]
    assert any("test design" in w for w in result.trace["warnings"])


def test_a_deadline_that_cannot_be_checked_is_said():
    slot = Term("test_option", "case_x", "q", fields={"label": "Standard", "total_usd": 28})
    assert "could not be checked" in feasibility([slot], 40.0, 2, "2026-02-25", None).sentence
    assert "could not be checked" not in feasibility([slot], 40.0, 2, None, None).sentence


def test_a_proposed_test_with_no_stated_price_says_so(store):
    result, _ = run(store, "case_01", {"test_wanted": True}, lambda p: accept(p, proposed_test=TEST))
    assert result.row["comparisons_json"] != "[]" and "cost was not checked" in result.row["rationale"]


# ---- creative and prose: nothing disappears quietly ------------------------------------------------------

def test_a_real_record_stays_the_source_and_a_dropped_suggestion_is_reported(store):
    dossier = build_dossier(store, "case_01")
    edit = {"ad_variant_id": "ad_12", "element": "copy", "proposed_change": "x", "source_id": "ab-test_01"}
    dropped: list = []
    kept = recommendations([edit, {**edit, "ad_variant_id": "ad_999"}, {**edit, "element": ""}],
                           dossier, compute(dossier), dropped)
    assert [k["source_id"] for k in kept] == ["ab-test_01"] and len(dropped) == 2
    for source in ("scope_29", "outcome-report_02"):
        item, = recommendations([{**edit, "source_id": source}], dossier, compute(dossier))
        assert item["source_id"] == source


@pytest.mark.parametrize("given", [["make it brighter"], [{"ad_variant_id": "ad_999", "element": "a",
                                                          "proposed_change": "b"}], []])
def test_a_wanted_creative_change_that_comes_to_nothing_is_warned(store, given):
    result, _ = run(store, "case_34", {"creative_wanted": True},
                    lambda p: accept(p, creative_recommendations=given))
    assert result.row["creative_recommendations_json"] == "[]"
    assert any("creative" in w for w in result.trace["warnings"])


def test_prose_removed_for_an_invented_number_is_kept_in_the_warnings(store):
    result, _ = run(store, "case_01", {}, lambda p: accept(p, rationale="It converts 42% better."))
    assert any("It converts 42% better." in w for w in result.trace["warnings"])


# ---- comparisons, grounding and references ---------------------------------------------------------------

def test_arm_totals_and_all_their_scopes_decide_what_differed(store):
    def varied(case_id, comparison_id):
        dossier = build_dossier(store, case_id)
        item, = [f for f in facts(dossier, compute(dossier)) if f["comparison_id"] == comparison_id]
        return item["varied"]

    assert "spend" not in varied("case_638", "ab-test_638")  # 115.62 on each side, one arm in two deliveries
    assert "placement scope" in varied("case_52", "ab-test_52")


@pytest.mark.parametrize("text, random", [
    ("Arm B received a randomized share of the audience.", True),
    ("This was not a randomised test.", False),
    ("Delivered without randomisation.", False),
    ("No randomisation was used.", False),
    ("Subjects were not properly randomised.", False),
    ("Randomisation failed after day one.", False),
    ("A non-randomized split.", False),
])
def test_only_an_affirmed_randomisation_is_called_random(text, random):
    arm = Arm.__new__(Arm)
    object.__setattr__(arm, "assignment_method", text)
    assert (_assignment([arm]) == "The arms were randomised.") is random


@pytest.mark.parametrize("text, payload", [
    ("per 100,000 installs", {}),
    ("ad 1.5 times better", {"ad": "ad_13"}),
    ("$4 per order", {"t": "00:04–00:07.8"}),
    ("clicks rise 7.8%", {"t": "00:04–00:07.8"}),
    ("a 40-percent lift", {}),
    ("a 3-fold gain", {}),
])
def test_a_number_nobody_showed_is_caught(text, payload):
    assert ungrounded([text], payload)


@pytest.mark.parametrize("text", ["the cue at 7.8 seconds", "between 4 and 7.8 seconds", "from second 4 onward",
                                  "clicks per 100 starts", "ad 13 leads", "a 40-percent share", "the 7-day window"])
def test_numbers_that_were_shown_still_pass(text):
    assert ungrounded([text], {"ad": "ad_13", "t": "00:04–00:07.8", "share": 40}) == []


def test_an_ad_with_no_copy_is_not_quoted_as_none(store):
    dossier = build_dossier(store, "case_08")
    refs = evidence_refs(dossier, compute(dossier), (), [], ["ad_36"], [], "")
    detail = next(r["detail"] for r in refs if r["source_id"] == "ad_36")
    assert "None" not in detail
