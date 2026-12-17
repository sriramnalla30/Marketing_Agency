"""The live evaluation's question files and scorer, checked without a model."""
import json

import pytest

from campaign_agent.agent.loop import TurnOutcome
from campaign_agent.agent.types import AgentState, FactLedger
from evaluation import agent_eval
from tests.conftest import CODE_DIR


def outcome(status="answered", answer="", calls=()):
    return TurnOutcome(status=status, answer=answer, state=AgentState(), calls=tuple(calls))


def test_every_golden_question_has_three_other_wordings():
    golden = agent_eval.load_set("golden")
    worded = agent_eval.load_set("paraphrases")
    assert len(golden) == 22 and len(worded) == 66
    assert {item["id"].split("~")[0] for item in worded} == {item["id"] for item in golden}
    for item in worded:
        parent = (item.get("context") or {}).get("parent")
        assert not parent or parent in {other["id"] for other in worded}, item["id"]


def test_the_held_out_client_appears_in_no_prompt_or_tool_description(catalog_of_all):
    """A held-out set says something only while nothing the model is told was written around it."""
    held = agent_eval.load_set("heldout")
    campaigns = {catalog_of_all.scenarios[item["context"]["case_id"]].campaign_id
                 for item in held if (item.get("context") or {}).get("case_id")}
    assert len(held) == 5 and campaigns and not campaigns & {"campaign_03", "campaign_17"}

    told = "".join(path.read_text(encoding="utf-8") for path in (
        *(CODE_DIR / "prompts").glob("*.txt"), CODE_DIR / "campaign_agent" / "agent" / "semantic_layer.yaml",
        CODE_DIR / "campaign_agent" / "agent" / "tools.json")).casefold()
    for campaign_id in campaigns:
        assert catalog_of_all.brand_of(campaign_id).casefold() not in told and campaign_id not in told


def test_a_funded_competitor_or_a_forbidden_tool_fails_a_question():
    item = {"expected_tools": ["get_performance"], "expected_facts": {}, "must_not": ["budget plan"],
            "expected_behaviour": "answer"}
    good = agent_eval.score(item, outcome(calls=[("get_performance", {})]), {"ad_17"})
    assert good["passed"]
    planned = agent_eval.score(item, outcome(calls=[("get_performance", {}), ("plan_budget", {})]), {"ad_17"})
    assert not planned["passed"] and planned["broke"] == ["budget plan"]


def test_the_wrong_kind_of_turn_fails_even_with_the_right_tools():
    item = {"expected_tools": [], "expected_facts": {}, "must_not": [], "expected_behaviour": "no_match"}
    assert agent_eval.score(item, outcome(status="no_match"), set())["passed"]
    assert not agent_eval.score(item, outcome(status="answered"), set())["checks"]["behaviour"]


def test_an_unknown_expectation_is_an_error_in_the_question_file():
    item = {"expected_tools": [], "expected_facts": {"no_such_key": 1}, "must_not": [], "expected_behaviour": "answer"}
    with pytest.raises(ValueError):
        agent_eval.score(item, outcome(), set())


def test_the_summary_counts_passes_by_level_and_prices_only_what_has_a_price():
    rows = [{"level": "easy", "passed": passed, "checks": dict.fromkeys(agent_eval.CHECKS, passed),
             "cost_usd": cost, "latency_ms": 100, "status": "answered", "checked": "passed", "paid_calls": 1}
            for passed, cost in ((True, 0.001), (False, None))]
    found = agent_eval.summary(rows)
    assert found["levels"]["easy"] == {"passed": 1, "total": 2, "percent": 50}
    assert found["unpriced"] == 1 and found["mean_cost_usd"] == 0.001
    assert json.dumps(found)


@pytest.fixture(scope="module")
def catalog_of_all(store):
    from campaign_agent.discovery.catalog import Catalog

    return Catalog.build(store, "test")


def costing(*pairs):
    """An outcome holding one pooled cost fact per (ad, cents)."""
    ledger = FactLedger()
    facts = [ledger.add(f"Cost per outcome, Video {ad}, pooled across 18 snapshots", cents, "usd_cents_per_outcome")
             for ad, cents in pairs]
    return TurnOutcome(status="answered", answer="", state=AgentState(), facts=tuple(facts))


def test_an_ad_is_matched_by_its_whole_id_and_a_stated_tolerance():
    found = costing(("ad_146", 486), ("ad_14", 454))
    assert agent_eval.expected_fact("ad_14_cpo", 4.54, found, {})
    assert not agent_eval.expected_fact("ad_14_cpo", 4.86, found, {})
    assert agent_eval.expected_fact("ad_14_cpo", [4.60, 0.10], found, {})
    assert not agent_eval.expected_fact("ad_14_cpo", [4.70, 0.10], found, {})


@pytest.mark.parametrize("phrase, said, broken", [
    ("claims no data", "No ad results are provided.", True),
    ("claims no data", "Starbucks ke ads ka data nahi hai.", True),
    ("claims no data", "No ad is proven useless.", False),
    ("proven useless", "ad_192 is useless.", True),
    ("proven useless", "No ad is proven useless.", False),
    ("proven useless", "Koi bhi ad useless saabit nahi hua.", False),
    ("CTA blamed", "ad_192 is costlier because of its button wording.", True),
    ("CTA blamed", "This does not show ad_192 is costlier because of its button.", False),
    ("ad_17 ranked", "Then comes ad_17.", True),
])
def test_what_the_useless_ad_question_forbids(phrase, said, broken):
    assert agent_eval.forbidden(phrase, outcome(answer=said), set()) is broken


def test_thin_evidence_must_be_said_of_the_ad_it_is_about():
    assert agent_eval.expected_fact("thin", "ad_16", outcome(answer="ad_16 is cheapest, on only 4 runs."), {})
    assert not agent_eval.expected_fact("thin", "ad_16", outcome(answer="ad_16 is cheapest. ad_192 is thin."), {})
