"""Reading a request: one model call, checked by code, asked again once when a quote is refused."""
import copy

import pytest

from campaign_agent.data.dossier import build_dossier
from campaign_agent.llm.client import FakeBackend, LLMClient
from campaign_agent.llm.env import load_settings
from campaign_agent.planning.extract import extract

SETTINGS = load_settings(None, {"LLM_MODEL_TEXT": "test/text"})
GOOD = {"kind": "outcome_value", "source_id": "case_36", "quote": "$25 for ad_11", "ad_id": "ad_11", "value": 25}
STITCHED = {**GOOD, "quote": "The terms are $25 per qualifying unit for ad_11"}


@pytest.fixture(scope="module")
def dossier(store):
    return build_dossier(store, "case_36")


def run(dossier, *replies):
    backend, usage = FakeBackend(list(replies)), []
    reading = extract(dossier, LLMClient(backend, SETTINGS), usage=usage)
    return reading, backend, usage


def test_accepted_terms_need_one_call(dossier):
    reading, backend, usage = run(dossier, {"terms": [GOOD], "max_bookings": 1})
    assert [t.value for t in reading.terms] == [25] and len(backend.calls) == 1 and len(usage) == 1


def test_a_refused_quote_is_asked_again_once(dossier):
    reading, backend, _ = run(dossier, {"terms": [STITCHED]}, {"terms": [GOOD]})
    assert [t.value for t in reading.terms] == [25] and len(backend.calls) == 2
    reading, backend, _ = run(dossier, {"terms": [STITCHED]}, {"terms": [STITCHED]})
    assert reading.terms == () and len(backend.calls) == 2 and reading.rejected


def test_the_second_answer_never_drops_what_was_already_accepted(dossier):
    other = {**GOOD, "quote": "$22 per qualifying unit for ad_09", "ad_id": "ad_09", "value": 22}
    reading, _, _ = run(dossier, {"terms": [other, STITCHED]}, {"terms": [GOOD]})
    assert sorted(t.value for t in reading.terms) == [22, 25]


def test_only_what_is_written_in_the_question_binds_the_plan(dossier):
    """Filters and counts the model volunteers are advice; they do not forbid anything by themselves."""
    reading, _, _ = run(dossier, {"terms": [], "max_bookings": 1, "rollout_allowed": False, "ad_exclude": ["ad_09"],
                                  "scope_include": ["scope_1379"], "min_confirmed_outcomes": 5})
    spec = reading.binding
    assert (spec.max_bookings, spec.min_confirmed_outcomes, spec.rollout_allowed) == (None, None, True)
    assert (spec.scope_include, spec.ad_exclude) == ((), ())  # naming an ad is not leaving it out
    assert reading.spec.scope_include == ("scope_1379",)  # still shown to the planner


# ---- phase 3 review fixes ---------------------------------------------------

def reworded(dossier, question):
    changed = copy.deepcopy(dossier)
    changed["request"]["question"] = question
    return changed


def test_a_reply_without_a_terms_list_is_asked_again_and_recorded(dossier):
    reading, backend, _ = run(dossier, {}, {})
    assert len(backend.calls) == 2 and "no terms list" in reading.rejected[0]["reason"]
    reading, backend, _ = run(dossier, {"constraints": []}, {"terms": [GOOD]})
    assert [t.value for t in reading.terms] == [25] and reading.rejected == ()
    reading, backend, _ = run(dossier, {"terms": []})
    assert len(backend.calls) == 1 and reading.rejected == ()


def test_a_failed_second_attempt_is_recorded(dossier):
    reading, _, _ = run(dossier, {"terms": [STITCHED]}, "not json", "not json")
    assert any(r["reason"].startswith("the second attempt failed") for r in reading.rejected)


@pytest.mark.parametrize("question, raw, expected", [
    ("Contribution is $22 for ad_09. Do not book ad_11.", {"ad_exclude": ["ad_09", "ad_11"]}, {"ad_exclude": ("ad_11",)}),
    ("Leave ad_09 out of next week.", {"ad_exclude": ["ad_09"]}, {"ad_exclude": ("ad_09",)}),
    ("Book only ad_11 this week.", {"ad_include": ["ad_11"]}, {"ad_include": ("ad_11",)}),
    ("Plan a follow-up for ad_11 only if its count is zero.", {"ad_include": ["ad_11"]}, {"ad_include": ()}),
    ("What should run next week?", {"result_deadline": "2026-12-19"}, {"result_deadline": None}),
    ("We need the result by December 19.", {"result_deadline": "2026-12-19"}, {"result_deadline": "2026-12-19"}),
])
def test_a_restriction_binds_only_when_the_question_words_it(dossier, question, raw, expected):
    reading, _, _ = run(reworded(dossier, question), {"terms": [], **raw})
    assert {name: getattr(reading.binding, name) for name in expected} == expected


def test_an_impossible_date_is_not_a_deadline(dossier):
    reading, _, _ = run(dossier, {"terms": [], "result_deadline": "2026-99-99"})
    assert reading.spec.result_deadline is None


def test_a_value_the_request_already_gives_is_not_asked_for_again(dossier):
    given = copy.deepcopy(dossier)
    given["request"]["outcome_value_usd"] = 26.0
    echoed = {**GOOD, "quote": '"outcome_value_usd":26.0', "value": 26}
    reading, backend, _ = run(given, {"terms": [echoed]})
    assert len(backend.calls) == 1 and reading.terms == ()
