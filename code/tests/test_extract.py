"""Reading a request: one model call, checked by code, asked again once when a quote is refused."""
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
    reading, _, _ = run(dossier, {"max_bookings": 1, "rollout_allowed": False, "ad_exclude": ["ad_09"],
                                  "scope_include": ["scope_1379"], "min_confirmed_outcomes": 5})
    spec = reading.binding
    assert (spec.max_bookings, spec.min_confirmed_outcomes, spec.rollout_allowed) == (None, None, True)
    assert (spec.scope_include, spec.ad_exclude) == ((), ("ad_09",))  # ad_09 is named in the question
    assert reading.spec.scope_include == ("scope_1379",)  # still shown to the planner
