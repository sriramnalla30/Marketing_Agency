"""Request spec parsing, and code verification of terms quoted from the case text."""
import copy
import dataclasses

import pytest

from campaign_agent.data.dossier import build_dossier
from campaign_agent.planning.spec import Spec, parse_spec
from campaign_agent.planning.terms import KINDS, Term
from campaign_agent.planning.verify_terms import verify

AD_09 = {"kind": "outcome_value", "source_id": "case_36", "quote": "$22 per qualifying unit for ad_09",
         "ad_id": "ad_09", "value": 22, "effective_on": "2026-12-15"}
OLD_CAP = {"kind": "shared_cap", "source_id": "case_82", "ad_ids": ["ad_135", "ad_136"], "value": 133,
           "effective_on": "2026-09-29", "quote": "effective on 2026-09-29 was $133"}
NEW_CAP = {**OLD_CAP, "ad_ids": ["ad_136", "ad_135"], "value": 110, "effective_on": "2026-10-05",
           "quote": "effective on 2026-10-05 is $110"}
LIMIT = {"kind": "outcome_value", "source_id": "ad-limit_737", "quote": "Contribution is $9.20", "value": 9.2}
LATER = {"source_id": "ad-limit_738", "quote": "contribution $11.45 before incentive", "value": 11.45}
TEXT = ("Use at most two reservations and require twelve confirmed orders. Each booking costs $125 and each arm needs "
        "$40 of media. The shared cap for ad_09 and ad_11 is $110. Each unit of ad_09 is worth $22. The test arm price "
        "is $19 with a $5 fee, 2 arms and 28 available per arm, starting December 18 with review after three days.")
OPTION = {"label": "standard", "arm_price_usd": 19, "fee_usd": 5, "arms": 2, "min_per_arm": 12,
          "available_per_arm": 28, "start_date": "2026-12-18", "review_days": 3}
REJECTED = [
    *((36, {**AD_09, **change}) for change in (
        {"kind": "discount"}, {"source_id": "case_82"}, {"quote": "$22 per qualifying unit for ad_11"},
        {"quote": "$22 per qualifying unit for ad_09 and $25 for ad_11"}, {"value": 23}, {"value": None},
        {"value": 0}, {"ad_id": None}, {"ad_id": "ad_06"}, {"ad_id": "ad_999"}, {"scope_id": "scope_1"},
        {"effective_on": "2026-12-14"})),
    *((59, {**LIMIT, **change}) for change in ({"ad_id": "ad_102"}, {"scope_id": "scope_341"}, LATER)),
    (82, {"kind": "no_rollout", "source_id": "ad-limit_489", "quote": "Earlier provisional allocation limit."}),
    (82, {"kind": "no_rollout", "source_id": "ad-limit_492", "quote": "Next allocation window"}),
    (82, {**NEW_CAP, "ad_ids": ["ad_135"]}), (82, {**NEW_CAP, "ad_ids": ["ad_135", "ad_999"]})]


@pytest.fixture(scope="module")
def cases(store):
    return {n: build_dossier(store, f"case_{n}") for n in (36, 59, 82)}


def asking(dossier, question):  # the same case with a different request text
    changed = copy.deepcopy(dossier)
    changed["request"]["question"] = question
    return changed


def test_spec_defaults_and_valid_fields(cases):
    assert Spec().rollout_allowed is True and Spec().max_bookings is None and Spec().explicit_ids == ()
    for raw in (None, True, 7, "text", [], [{"max_bookings": 1}]):
        assert dataclasses.replace(parse_spec(raw, cases[59]), ambiguities=()) == Spec(), raw
    raw = {"deliverables": ["allocation"], "rollout_allowed": False, "max_bookings": 1, "result_deadline": "2026-12-20",
           "scope_include": ["scope_1379"], "scope_exclude": [], "ad_include": ["ad_09"], "ad_exclude": ["ad_11"],
           "min_confirmed_outcomes": 3, "comparison_wanted": True, "test_wanted": True, "creative_wanted": True,
           "needs_vision": True, "per_dollar_ranking": True, "ambiguities": ["window unclear"]}
    spec = parse_spec(raw, cases[36])
    for name, value in raw.items():
        assert getattr(spec, name) == (tuple(value) if isinstance(value, list) else value), name


@pytest.mark.parametrize("name, bad", [
    ("deliverables", "allocation"), ("rollout_allowed", "no"), ("max_bookings", "two"), ("max_bookings", True),
    ("scope_include", "scope_1379"), ("ad_include", [9, None, {}]), ("ad_exclude", {"ad_11": 1}),
    ("min_confirmed_outcomes", 1.5), ("test_wanted", 1), ("result_deadline", 20261220), ("needs_vision", [True])])
def test_wrong_type_keeps_the_default_and_is_noted(cases, name, bad):
    spec = parse_spec({name: bad}, cases[36])
    assert getattr(spec, name) == getattr(Spec(), name) and spec.ambiguities


def test_ids_are_limited_to_the_case_and_read_from_the_question(cases):
    for name, known, unknown in (("scope_include", "scope_1379", "scope_1"), ("ad_include", "ad_09", "ad_999"),
                                 ("scope_exclude", "scope_1379", "scope_1"), ("ad_exclude", "ad_11", "ad_999")):
        spec = parse_spec({name: [known, unknown]}, cases[36])
        assert getattr(spec, name) == (known,) and any(unknown in note for note in spec.ambiguities), name
    dossier = asking(cases[36], "Compare delivery_2372 with ad_09 in scope_1379. Keep ad_09.")
    assert sorted(parse_spec({}, dossier).explicit_ids) == ["ad_09", "delivery_2372", "scope_1379"]


def test_term_kinds_and_frozen_term():
    assert set(KINDS) == set("outcome_value booking_price max_bookings shared_cap min_confirmed_outcomes no_rollout "
                             "conditional_test creative_condition project_from_price test_option "
                             "min_media_per_arm".split())
    term, other = (Term("no_rollout", "case_36", "q") for _ in range(2))
    assert dataclasses.astuple(term)[3:] == (None, (), *[None] * 5, {}) and term.fields is not other.fields
    with pytest.raises(dataclasses.FrozenInstanceError):
        term.value = 1


def test_accepted_terms_junk_items_quote_tolerance_and_limit_row_sources(cases):
    ad_11 = {**AD_09, "quote": "$25 for ad_11", "ad_id": "ad_11", "value": 25}
    accepted, rejected = verify([None, "x", 5, {}, AD_09, ad_11], cases[36])
    assert len(rejected) == 4 and all(isinstance(t, Term) for t in accepted)
    assert sorted((t.ad_id, t.value, t.effective_on) for t in accepted) == [
        ("ad_09", 22, "2026-12-15"), ("ad_11", 25, "2026-12-15")]
    quote = "the draft creative  question is 'SHOULD the ad show a passing test result before the demo preview?'"
    creative = {"kind": "creative_condition", "source_id": "case_82", "quote": quote, "text": "wait 7 seconds"}
    assert [t.kind for t in verify([creative], cases[82])[0]] == ["creative_condition"]
    term = {"kind": "no_rollout", "source_id": "ad-limit_490", "quote": "Current signed spend clearance"}
    found = [verify([LIMIT], cases[59])[0], verify([term], cases[82])[0]]
    assert [(t.ad_id, t.scope_id, t.value) for terms in found for t in terms] == [
        ("ad_101", "scope_340", 9.2), ("ad_135", "scope_1381", None)]


@pytest.mark.parametrize("case, term", REJECTED)
def test_bad_terms_are_rejected_with_a_reason(cases, case, term):
    accepted, rejected = verify([term], cases[case])
    assert accepted == () and len(rejected) == 1 and rejected[0]["reason"] and "term" in rejected[0]


def test_shared_cap_keeps_the_latest_or_smallest_visible_value(cases):
    undated = [{**cap, "effective_on": None} for cap in (OLD_CAP, NEW_CAP)]
    for pair in ([OLD_CAP, NEW_CAP], [NEW_CAP, OLD_CAP], undated, undated[::-1]):
        accepted = verify(pair, cases[82])[0]
        assert [(t.value, sorted(t.ad_ids)) for t in accepted] == [(110, ["ad_135", "ad_136"])]
    earlier = copy.deepcopy(cases[82])
    earlier["as_of"] = earlier["request"]["as_of"] = "2026-10-01"
    accepted, rejected = verify([OLD_CAP, NEW_CAP], earlier)
    assert [t.value for t in accepted] == [133] and len(rejected) == 1


@pytest.mark.parametrize("kind, needed", [
    ("outcome_value", {"ad_id": "ad_09", "value": 22}), ("booking_price", {"value": 125}),
    ("min_media_per_arm", {"value": 40}), ("max_bookings", {"count": 2}),
    ("min_confirmed_outcomes", {"count": 12}), ("shared_cap", {"value": 110, "ad_ids": ["ad_09", "ad_11"]}),
    ("conditional_test", {"ad_id": "ad_09"}), ("creative_condition", {"text": "show the preview first"}),
    ("test_option", {"fields": {"arm_price_usd": 19}}), ("project_from_price", {}), ("no_rollout", {})])
def test_required_fields_per_kind(cases, kind, needed):
    quote = "Each unit of ad_09 is worth $22" if kind == "outcome_value" else TEXT
    term, dossier = {"kind": kind, "source_id": "case_36", "quote": quote, **needed}, asking(cases[36], TEXT)
    accepted, rejected = verify([term], dossier)
    assert [t.kind for t in accepted] == [kind], rejected
    for name in needed:
        assert verify([{k: v for k, v in term.items() if k != name}], dossier)[0] == (), name


def test_numbers_and_dates_must_be_written_in_the_source(cases):
    bad = [{"kind": "test_option", "fields": fields} for fields in
           ({**OPTION, "fee_usd": 7}, {**OPTION, "start_date": "2026-12-19"}, {"fee_usd": 5})]
    bad += [{"kind": "booking_price", "value": 25}, {"kind": "max_bookings", "count": 4}]  # only $125 and $40
    for term, count in [({"kind": "test_option", "fields": OPTION}, 1), *((t, 0) for t in bad)]:
        raw = {"source_id": "case_36", "quote": TEXT, **term}
        assert len(verify([raw], asking(cases[36], TEXT))[0]) == count, term


def test_month_day_dates_and_conflicting_outcome_values(cases):
    dossier = asking(cases[36], "From December 10 ad_09 is worth $22. From December 15 ad_09 is worth $25.")
    early = {**AD_09, "quote": "From December 10 ad_09 is worth $22", "effective_on": "2026-12-10"}
    late = {**AD_09, "quote": "From December 15 ad_09 is worth $25", "value": 25}
    assert [t.value for t in verify([late, early], dossier)[0]] == [25]
    undated = asking(cases[36], "For ad_09 an order is worth $22. For ad_09 an order is worth $25.")
    early, late = ({**t, "effective_on": None, "quote": f"ad_09 an order is worth ${t['value']}"} for t in (early, late))
    dossier = undated
    accepted, rejected = verify([early, late], dossier)
    assert accepted == () and len(rejected) == 2 and len(verify([early, early], dossier)[0]) == 1


def test_a_quote_may_join_whole_sentences_but_not_rewrite_one(cases):
    """case_82: the live model quoted two separate sentences for the current cap."""
    joined = {**NEW_CAP, "quote": "The shared cap covers ad_135 and ad_136 together. "
                                  "The shared cap published and effective on 2026-10-05 is $110."}
    assert [t.value for t in verify([joined], cases[82])[0]] == [110]
    stitched = {**NEW_CAP, "quote": "The shared cap published on 2026-10-05 is $110."}
    assert verify([stitched], cases[82])[0] == ()


def test_a_test_slot_may_give_one_total_price(cases):
    text = "Standard costs $28 total and needs 24 users per arm."
    term = {"kind": "test_option", "source_id": "case_36", "quote": text,
            "fields": {"total_usd": 28, "min_per_arm": 24}}
    assert len(verify([term], asking(cases[36], text))[0]) == 1
    wrong = {**term, "fields": {"total_usd": 29}}
    assert verify([wrong], asking(cases[36], text))[0] == ()


# ---- phase 3 review fixes ---------------------------------------------------

def test_a_terms_number_must_be_in_its_quote(cases):
    """$25 is written in the question, but not in the words quoted for ad_09."""
    assert verify([{**AD_09, "value": 25}], cases[36])[0] == ()


@pytest.mark.parametrize("text, term", [
    ("Contribution is worth $22 per order for ad_09.", {"ad_id": "ad_11", "value": 22, "kind": "outcome_value",
                                                        "quote": "Contribution is worth $22 per order"}),
    ("Spend $60 on ad_09 in Boston.", {"ad_id": "ad_11", "value": 60, "kind": "booking_price",
                                       "quote": "Spend $60 on ad_09 in Boston"}),
])
def test_a_price_or_value_stays_with_the_ad_its_sentence_names(cases, text, term):
    dossier = asking(cases[36], text)
    assert verify([{"source_id": "case_36", **term}], dossier)[0] == ()
    right = {"source_id": "case_36", **term, "ad_id": "ad_09"}
    assert len(verify([right], dossier)[0]) == 1


@pytest.mark.parametrize("quote", [".", "at", "o reserva", "$40 of me"])
def test_a_quote_must_be_whole_words_and_long_enough(cases, quote):
    term = {"kind": "no_rollout", "source_id": "case_36", "quote": quote}
    assert verify([term], asking(cases[36], TEXT))[0] == ()


@pytest.mark.parametrize("effective_on", ["2025-12-20", None])
def test_a_rule_dated_after_as_of_never_binds(cases, effective_on):
    dossier = asking(cases[36], "From December 20 ad_09 is worth $30.")
    term = {**AD_09, "quote": "ad_09 is worth $30", "value": 30, "effective_on": effective_on}
    assert verify([term], dossier)[0] == ()


def test_the_date_is_read_from_the_sentence_when_the_model_leaves_it_out(cases):
    accepted, rejected = verify([OLD_CAP, {**NEW_CAP, "effective_on": None}], cases[82])
    assert [(t.value, t.effective_on) for t in accepted] == [(110, "2026-10-05")]
    assert len(rejected) == 1 and rejected[0]["term"]["value"] == 133


def test_a_stricter_undated_cap_beats_an_older_dated_one_and_the_loser_is_recorded(cases):
    text = ("The shared cap for ad_135 and ad_136 effective on 2026-09-29 was $133. "
            "The shared cap for ad_135 and ad_136 is now $110.")
    old = {**OLD_CAP, "quote": "effective on 2026-09-29 was $133"}
    new = {**NEW_CAP, "quote": "ad_135 and ad_136 is now $110", "effective_on": None}
    accepted, rejected = verify([old, new], asking(cases[82], text))
    assert [t.value for t in accepted] == [110] and [r["term"]["value"] for r in rejected] == [133]


def test_a_shared_cap_is_one_rule_whichever_ad_the_model_hangs_it_on(cases):
    assert [t.value for t in verify([{**OLD_CAP, "ad_id": "ad_135"}, NEW_CAP], cases[82])[0]] == [110]


def test_test_slots_are_told_apart_by_their_prices_and_conflicts_are_recorded(cases):
    text = "Slot one is $19 per arm. Slot two is $25 per arm."
    dossier = asking(cases[36], text)
    one, two = ({"kind": "test_option", "source_id": "case_36", "quote": f"Slot {name} is ${usd} per arm",
                 "fields": {"arm_price_usd": usd}} for name, usd in (("one", 19), ("two", 25)))
    assert sorted(t.fields["arm_price_usd"] for t in verify([one, two, one], dossier)[0]) == [19, 25]
    same_label = [{**t, "fields": {**t["fields"], "label": "standard"}} for t in (one, two)]
    accepted, rejected = verify(same_label, dossier)
    assert accepted == () and len(rejected) == 2


@pytest.mark.parametrize("change", [
    {"ad_id": ["ad_09"]}, {"scope_id": ["scope_1379"]}, {"ad_ids": [{}]}, {"source_id": ["case_36"]},
    {"kind": ["outcome_value"]}, {"fields": {"label": ["standard"]}}, {"effective_on": ["2026-12-15"]}])
def test_wrongly_typed_model_output_is_refused_not_raised(cases, change):
    accepted, rejected = verify([{**AD_09, **change}], cases[36])
    assert accepted == () and len(rejected) == 1
