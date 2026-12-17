"""Finding a campaign or a decision from what is said about it, and what is done when several fit (D14).

The model's side is scripted. The search, the planner (on saved readings), the gates and the checks are real."""
import json
from types import SimpleNamespace

import pytest

from campaign_agent.agent import retrieval, tools, verify
from campaign_agent.agent.tools import search
from campaign_agent.agent.loop import AgentRunner
from campaign_agent.agent.types import AgentState, ToolContext
from campaign_agent.application import agent_turn
from campaign_agent.application.readings import SPEC_PROMPT, TraceReadings, replay_client
from campaign_agent.discovery.catalog import Catalog
from campaign_agent.llm.client import FAKE_CALLS, BackendError, FakeBackend, LLMClient
from campaign_agent.llm.env import AgentLimits
from evaluation import agent_eval, recall_eval
from tests.test_agent_loop import SETTINGS, Model, calls, said

STARBUCKS = "campaign_03"
MATCH_PROMPT = "You match what"
# The message of regression D14, word for word: no case, no brand.
D14 = ("Can we commit the last $130 today? The client needs first fulfilled orders and wants a plan before the "
       "booking deadline. Require at least 11 confirmed outcomes before funding an unproven option. Count one first "
       "paid app order per new customer after an ad-attributed install, once a participating store fulfills it.")
TWINS = ("case_87", "case_102")


@pytest.fixture(scope="module")
def catalog(store):
    return Catalog.build(store, "test")


@pytest.fixture(scope="module")
def index(store, catalog):
    return retrieval.index_of(store, catalog)


def matcher(found):
    """A model that answers only the meaning search: `found` is the IDs it names, or a BackendError."""
    def reply(model, messages, params):
        assert messages[0]["content"].startswith(MATCH_PROMPT)
        return found if isinstance(found, BackendError) else {"matches": [{"id": i, "why": ""} for i in found]}

    return lambda: LLMClient(FakeBackend(reply), SETTINGS, sleep=lambda _: None)


def context(store, catalog, *, question="", client_factory=None, established=(), **state):
    ctx = ToolContext(store=store, catalog=catalog, state=AgentState(**state), question=question,
                      client_factory=client_factory)
    ctx.established_cases.update(established)
    return ctx


def run(ctx, name, **arguments):
    result, _ = tools.run_tool(ctx, name, arguments)
    return result


class Planner(Model):
    """The scripted model of the loop tests, with a meaning search and one saved booking reading per decision."""

    def __init__(self, steps=(), answers=(), cases=TWINS, matches=(), absent=()):
        super().__init__(steps, answers, absent=absent)
        readings = {case: TraceReadings.default().reading_for(case) for case in cases}
        if not all(readings.values()):
            pytest.skip("no saved reading")
        self.readers = {case: replay_client(r).backend for case, r in readings.items()}
        self.matches = list(matches)

    def complete(self, model, messages, params):
        system = messages[0]["content"]
        if "tools" not in params and system.startswith(MATCH_PROMPT):
            found = self.matches.pop(0) if self.matches else []
            return FakeBackend([{"matches": [{"id": i} for i in found]}]).complete(model, messages, params)
        if "tools" not in params and not system.startswith(("You write the answer", "You check one answer")):
            asked = json.loads(messages[1]["content"]) if system.startswith(SPEC_PROMPT) else {}
            reader = self.readers.get(asked.get("case_id")) or next(iter(self.readers.values()))
            return reader.complete(model, messages, params)
        return super().complete(model, messages, params)


def turn(store, catalog, model, question, state=None, **kwargs):
    runner = AgentRunner(store, catalog, client_factory=model.client, limits=AgentLimits())
    return runner.run(question, state or AgentState(), **kwargs)


def funded(plan):
    return {a.ad_id: a.amount_cents for a in plan.allocations}


def ask(*cases):
    return calls(("ask_user", {"question": "Which one do you mean?",
                               "options": [{"label": c.replace("_", " "), "resolves": {"case_id": c}}
                                           for c in cases]}))


BOOK = calls(("plan_budget", {"case_id": "case_87", "budget_cents": 13000, "min_confirmed_outcomes": 11}))


# ---- campaign cards -------------------------------------------------------------

def test_every_campaign_has_a_card_the_model_reads_before_the_question(store, catalog, index):
    assert [c.campaign_id for c in index.cards] == sorted((r["campaign_id"] for r in catalog.brands()),
                                                          key=lambda c: int(c.split("_")[1]))
    for card in index.cards:
        for name in ("brand", "goal", "counts", "metric", "places", "budget", "deadline_rule", "events"):
            assert getattr(card, name), (card.campaign_id, name)
        assert len(card.examples) == 2, card.campaign_id

    runner = AgentRunner(store, catalog, client_factory=None)
    first = runner._opening("Hello", AgentState(), (), None)[0]["content"]
    for card in index.cards:
        assert card.campaign_id in first and card.brand in first
    assert "places their first paid in-app order" in first  # the qualifying outcome, from the brief
    assert first == runner._opening("Something else", AgentState(), (), None)[0]["content"]  # a static prefix


# ---- finding by words -------------------------------------------------------------

def test_every_recorded_question_finds_its_decision_from_its_words_alone(catalog, index):
    missed = []
    for case_id, scenario in catalog.scenarios.items():
        ranked = [m.case_id for m in index.cases(scenario.question)]
        twins = {c for c, s in catalog.scenarios.items() if s.question == scenario.question}
        if case_id not in ranked[:3] or ranked[0] not in twins or set(index.recorded(scenario.question)) != twins:
            missed.append(case_id)
    assert missed == []


def test_identical_questions_are_all_returned(index):
    assert set(index.recorded(D14)) == set(TWINS)
    assert index.recorded("Which Starbucks ad is best?") == ()


def test_find_cases_takes_the_words_and_needs_no_campaign(store, catalog):
    ctx = context(store, catalog, question=D14)
    found = run(ctx, "find_cases", question=D14)

    assert {row["case_id"] for row in found.rows} == set(TWINS)
    assert set(ctx.matched) == set(TWINS)


def test_the_search_returns_candidates_and_says_what_matched(store, catalog):
    ctx = context(store, catalog, question=D14)
    found = run(ctx, "search_catalog", kind="case", budget_usd=130, min_confirmed_outcomes=11,
                deadline="2026-06-04")

    assert [row["id"] for row in found.rows][:2] == ["case_87", "case_102"] and len(found.rows) <= 3
    assert {"wording", "budget $130", "minimum of 11", "deadline June 4, 2026"} <= set(found.rows[0]["matched"])
    assert found.rows[0]["campaign_id"] == STARBUCKS


# Other wordings of D14: no recorded question is these words.
D14_REWORDED = ("Client wants first fulfilled orders and has $130 left to commit today. Nothing unproven gets money "
                "unless it has 11 confirmed outcomes. What do we book before the deadline?")


def test_decisions_that_fit_the_stated_figures_equally_are_all_matched(store, catalog, index):
    assert index.recorded(D14_REWORDED) == ()
    ctx = context(store, catalog, question=D14_REWORDED, client_factory=matcher([STARBUCKS]))
    found = run(ctx, "search_catalog", kind="case", budget_usd=130, min_confirmed_outcomes=11)

    assert ctx.matched == TWINS and [row["case_id"] for row in found.rows] == list(TWINS)


def test_a_search_with_figures_is_a_search_for_decisions(store, catalog):
    """Seen live: the model asked for a campaign, with the budget and the minimum, then searched again without them."""
    ctx = context(store, catalog, question=D14_REWORDED, client_factory=matcher([STARBUCKS]))
    first = run(ctx, "search_catalog", kind="campaign", budget_usd=130, min_confirmed_outcomes=11)
    again = run(ctx, "find_cases", question=D14_REWORDED, campaign_id=STARBUCKS)

    assert [row["case_id"] for row in first.rows] == list(TWINS)
    assert [row["case_id"] for row in again.rows] == list(TWINS) and ctx.matched == TWINS


def test_one_figure_is_enough_for_decisions_that_record_the_very_same_question(store, catalog):
    """Seen live: the model passed the minimum and left the budget out."""
    ctx = context(store, catalog, question=D14_REWORDED, client_factory=matcher([STARBUCKS]))
    run(ctx, "search_catalog", kind="case", min_confirmed_outcomes=11)

    assert ctx.matched == TWINS


def test_a_single_close_decision_is_offered_never_taken(catalog):
    one = retrieval.Match("case_87", 0.4, ("wording", "budget $130", "minimum of 11"))
    other = retrieval.Match("case_238", 0.4, ("wording", "budget $130"))

    assert search.tied([one], catalog) == ()
    assert search.tied([retrieval.Match("case_87", 0.4, ("wording",)),
                        retrieval.Match("case_102", 0.4, ("wording",))], catalog) == ()  # no figure at all
    assert search.tied([retrieval.Match("case_87", 0.4, ("budget $130",)), other], catalog) == ()  # other words


def test_a_description_without_figures_matches_nothing_exactly(store, catalog):
    ctx = context(store, catalog, question=D14_REWORDED, client_factory=matcher([STARBUCKS]))
    run(ctx, "search_catalog", kind="case")

    assert ctx.matched == ()


def test_a_description_finds_the_campaign_by_meaning(store, catalog):
    ctx = context(store, catalog, question="the coffee chain whose first app order we want",
                  client_factory=matcher([STARBUCKS]))
    found = run(ctx, "search_catalog", kind="campaign", text="coffee chain app orders")

    assert found.rows[0]["id"] == STARBUCKS and "meaning" in found.rows[0]["matched"]


# ---- "not in the data" --------------------------------------------------------------

@pytest.mark.parametrize("methods, proven", [
    ({"name": [], "words": []}, True),
    ({"name": [], "words": [], "meaning": []}, True),
    ({"name": []}, False),                                 # one search is not proof
    ({"name": [], "words": [], "meaning": None}, False),   # a search that did not run is not proof
    ({"name": [], "words": [], "meaning": [STARBUCKS]}, False),
])
def test_absence_needs_two_searches_that_ran_and_found_nothing(methods, proven):
    assert verify.proven_absent(methods) is proven


def test_a_name_no_search_knows_is_said_to_be_missing(store, catalog):
    ctx = context(store, catalog, question="How is Pepsi doing?", client_factory=matcher([]))
    result = run(ctx, "resolve_entity", text="Pepsi", kind="brand")

    assert result.facts[0].status == "unavailable" and not result.candidates


@pytest.mark.parametrize("found", [[STARBUCKS], BackendError(None, "down")])
def test_a_name_one_search_misses_is_not_said_to_be_missing(store, catalog, found):
    """"Sbux" is no name in the data and shares no word with a card; only its meaning finds it."""
    ctx = context(store, catalog, question="How many creatives does Sbux have live?", client_factory=matcher(found))
    result = run(ctx, "resolve_entity", text="Sbux", kind="brand")

    assert not any(f.status == "unavailable" for f in result.facts)
    if isinstance(found, list):
        assert result.candidates == [STARBUCKS] and result.rows[0]["id"] == STARBUCKS


def test_an_answer_may_not_call_an_entry_missing_without_that_proof(store, catalog):
    model = Planner((calls(("list_ads", {"campaign_id": STARBUCKS})), "DONE"),
                    [said("That campaign is not in the data."), said("No match in the data.")],
                    absent=[["entry"], ["entry"]])
    outcome = turn(store, catalog, model, "the one about first app orders")

    assert outcome.status == "unresolved" and "not in the data" not in outcome.answer
    assert any("Starbucks" in point for point in outcome.points)


# ---- several matches ---------------------------------------------------------------

def test_d14_both_decisions_are_planned_shown_side_by_side_and_asked_about(store, catalog):
    model = Planner((BOOK, ask(*TWINS)))
    outcome = turn(store, catalog, model, D14)

    assert outcome.status == "clarify" and outcome.candidates == TWINS
    first, second = outcome.alternatives
    assert (first.case_id, second.case_id) == TWINS
    assert funded(first.plan) == {"ad_12": 6500} and first.plan.held_cents == 6500
    assert funded(second.plan) == {"ad_13": 13000} and second.plan.held_cents == 0
    assert "ad-limit_77" in first.plan.allocations[0].sources
    assert any("ad_13" in n and "pending until June 5, 2026" in n for n in first.notes)
    assert any("at least 11 confirmed outcomes" in n for n in first.notes)
    rows = {r.ad_id: (r.outcomes, r.cost_per_outcome_cents) for r in second.rows}
    assert rows == {"ad_12": (13, 569), "ad_13": (22, 336)}
    assert [resolves for _, _, resolves in outcome.options] == [{"case_id": c} for c in TWINS]
    assert all("87" in label or "102" in label for _, label, _ in outcome.options)
    assert first.label != second.label and "$65" in first.label and "$130" in second.label
    assert outcome.state.case_id is None and outcome.plan is None
    golden = next(item for item in agent_eval.load_set("golden") if item["id"] == "D14")
    assert golden["question"] == D14
    scored = agent_eval.score(golden, outcome, set())
    assert scored["passed"], scored
    recalled = recall_eval.score(catalog.scenarios["case_87"], set(TWINS), outcome)
    assert recalled["passed"] and recalled["budget"] and recalled["minimum"] and not recalled["absent"], recalled


def test_both_are_planned_even_when_the_model_only_asks(store, catalog):
    model = Planner((calls(("find_cases", {"question": D14})), ask(*TWINS)))
    outcome = turn(store, catalog, model, D14)

    assert outcome.status == "clarify" and [a.case_id for a in outcome.alternatives] == list(TWINS)


def test_the_chosen_decision_alone_is_planned_after_the_click(store, catalog):
    state = turn(store, catalog, Planner((BOOK, ask(*TWINS))), D14).state
    chosen = state.pending_question["options"]["opt-2"]
    model = Planner((calls(("plan_budget", {"case_id": "case_102", "min_confirmed_outcomes": 11})), "DONE"),
                    [said("The money goes to the video ad_13.")])
    outcome = turn(store, catalog, model, D14, state, chosen=chosen)

    assert outcome.status == "answered" and not outcome.alternatives
    assert funded(outcome.plan) == {"ad_13": 13000} and outcome.state.case_id == "case_102"


# ---- rules the message states ---------------------------------------------------

def test_a_minimum_the_user_states_is_enforced_and_shown(store, catalog):
    ctx = context(store, catalog, question="Book case 87 but require at least 14 confirmed outcomes",
                  established=("case_87",))
    ctx.client_factory = lambda: replay_client(TraceReadings.default().reading_for("case_87"))
    result = run(ctx, "plan_budget", case_id="case_87", min_confirmed_outcomes=14)

    assert not result.error and funded(ctx.plan) == {}  # ad_12 has 13, ad_13 is pending
    assert any(f.value == 14 and "confirmed outcomes" in f.label.casefold() for f in result.facts)


def test_a_minimum_nobody_wrote_is_refused(store, catalog):
    ctx = context(store, catalog, question="Book case 87", established=("case_87",))
    ctx.client_factory = lambda: replay_client(TraceReadings.default().reading_for("case_87"))
    result = run(ctx, "plan_budget", case_id="case_87", min_confirmed_outcomes=14)

    assert "did not write" in result.error and ctx.plan is None


# ---- what the page is given -----------------------------------------------------

def test_only_the_facts_the_answer_cites_are_shown(store, catalog):
    model = Planner((calls(("get_campaign", {})), "DONE"),
                    [lambda payload: said("There are 30 campaigns [F1].")])
    outcome = turn(store, catalog, model, "how many campaigns are there")
    fields = agent_turn.fields_of(outcome, catalog)

    assert len(outcome.facts) == 4
    assert [f.id for f in fields["facts"]] == ["F1"] and not fields["citations"]


@pytest.mark.parametrize("steps, answers", [
    (("Ask me about the campaigns.",), ()),
    ((calls(("list_ads", {"campaign_id": STARBUCKS})), "DONE"), [said("Those are the ads.")]),
])
def test_an_answer_with_no_figure_has_no_number_check(store, catalog, steps, answers):
    outcome = turn(store, catalog, Planner(steps, answers), "what can you do")

    assert outcome.checked == "no_figures"


# ---- the recall run when the provider refuses -------------------------------------

REFUSED = "The model provider refused the request (402: out of AIRouter credits)."


def recall_run(monkeypatch, tmp_path, catalog, ids, refused=(), *extra):
    """recall_eval over `ids` against a desk that answers well, or refuses the questions of `refused`."""
    asked = []
    by_question = {catalog.scenarios[i].question: catalog.scenarios[i] for i in ids}

    class Desk:
        store = None

        def run(self, question, state):
            asked.append(question)
            scenario = by_question[question]
            failed = scenario.scenario_id in refused
            stated = {"budget_cents": scenario.budget_cents,
                      "min_confirmed_outcomes": recall_eval.written_minimum(question)}
            return SimpleNamespace(
                status="failed" if failed else "answered", answer=REFUSED if failed else "Planned.", points=[],
                candidates=[] if failed else [scenario.scenario_id], alternatives=[], plan=None,
                state=SimpleNamespace(case_id=None), calls=[] if failed else [("plan_budget", stated)],
                usage=[], understood=[], prompt_versions=[], steps=[], facts=[])

    desk = Desk()
    desk.catalog = catalog
    monkeypatch.setattr(recall_eval, "build_runner", lambda *a: desk)
    monkeypatch.setattr(recall_eval.retrieval, "index_of", lambda *a: None)
    monkeypatch.setattr(recall_eval, "FOLDER", tmp_path)
    monkeypatch.setattr(recall_eval, "RUNS", tmp_path)
    recall_eval.main(["--name", "t", "--only", ",".join(ids), "--workers", "1", *extra])
    return json.loads((tmp_path / "recall-t.json").read_text(encoding="utf-8")), asked


def distinct(catalog, count):
    found = {}
    for case_id, scenario in catalog.scenarios.items():
        found.setdefault(scenario.question, case_id)
    return list(found.values())[:count]


def test_a_refused_turn_is_not_run_and_never_becomes_a_golden_failure(monkeypatch, tmp_path, catalog):
    ids = distinct(catalog, 2)
    result, _ = recall_run(monkeypatch, tmp_path, catalog, ids, refused=(ids[1],))

    assert [r["status"] for r in result["rows"]] == ["answered", "not_run"]
    assert result["summary"]["run"] == 1 and result["summary"]["top1"] == "1/1"
    assert not (tmp_path / "golden_recall.json").exists()


def test_resume_asks_only_what_was_refused(monkeypatch, tmp_path, catalog):
    ids = distinct(catalog, 2)
    recall_run(monkeypatch, tmp_path, catalog, ids, refused=(ids[1],))
    result, asked = recall_run(monkeypatch, tmp_path, catalog, ids, (), "--resume")

    assert asked == [catalog.scenarios[ids[1]].question]
    assert [r["status"] for r in result["rows"]] == ["answered", "answered"]
    assert result["summary"]["run"] == 2 and result["summary"]["passed"] == 2


def test_the_run_stops_asking_once_the_credit_is_gone(monkeypatch, tmp_path, catalog):
    ids = distinct(catalog, 3)
    result, asked = recall_run(monkeypatch, tmp_path, catalog, ids, refused=tuple(ids))

    assert len(asked) == 1 and result["summary"]["stopped_for_credit"] is True
    assert result["summary"]["run"] == 0
