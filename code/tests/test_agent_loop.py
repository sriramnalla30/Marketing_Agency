"""The agent loop with a scripted model: what it asks, refuses, verifies and carries to the next turn.

The model's side of each turn is written out here; the tools, the planner, the gates and the checks are real."""
import json
from types import SimpleNamespace

import pytest

from campaign_agent.agent.loop import CALLS_PER_TURN, NOT_WORDED, WHICH, AgentRunner
from campaign_agent.agent.tools.common import case_options, places
from campaign_agent.agent.types import AgentState
from campaign_agent.application.readings import TraceReadings, replay_client
from campaign_agent.discovery.catalog import Catalog
from campaign_agent.llm.client import FAKE_CALLS, BackendError, FakeBackend, LLMClient
from campaign_agent.llm.env import AgentLimits, Settings

STARBUCKS = "campaign_03"
MODEL = "openai/gpt-6-luna"
SETTINGS = Settings(api_key="test", base_url="http://localhost.invalid", model_text=MODEL, model_vision=MODEL,
                    model_escalate=MODEL, max_concurrency=1, timeout_s=10.0, temperature=0.0, price_input=None,
                    price_output=None)


def calls(*wanted):
    return {FAKE_CALLS: list(wanted)}


def resolve(text, kind):
    return ("resolve_entity", {"text": text, "kind": kind})


class Model:
    """The scripted model: tool steps in order, answers in order, and the planner's saved reading for the rest."""

    def __init__(self, steps=(), answers=(), planner_case=None, absent=()):
        self.steps, self.answers = list(steps), list(answers)
        self.absent, self.judged = list(absent), []  # what the absence judge says, and what it was shown
        self.seen: list = []  # (messages, params) of each agent and writer call
        self.planner = None
        if planner_case:
            reading = TraceReadings.default().reading_for(planner_case)
            if reading is None:
                pytest.skip(f"no saved reading for {planner_case}")
            self.planner = replay_client(reading).backend
        self.backend = SimpleNamespace(complete=self.complete)

    def complete(self, model, messages, params):
        if "tools" in params:
            self.seen.append((list(messages), dict(params)))
            step = self.steps.pop(0)
        elif messages[0]["content"].startswith("You write the answer"):
            self.seen.append((list(messages), dict(params)))
            step = self.answers.pop(0)
            if callable(step):
                step = step(json.loads(messages[1]["content"]))
        elif messages[0]["content"].startswith("You check one answer"):
            self.judged.append(json.loads(messages[1]["content"]))
            item = self.absent.pop(0) if self.absent else []
            step = item if isinstance(item, BackendError) else {"absent": item}
        elif messages[0]["content"].startswith("You match what"):
            step = {"matches": []}  # the meaning search finds nothing unless a test says it does
        else:
            return self.planner.complete(model, messages, params)
        return FakeBackend([step]).complete(model, messages, params)

    def client(self):
        return LLMClient(self.backend, SETTINGS, sleep=lambda _: None)


@pytest.fixture(scope="module")
def catalog(store):
    return Catalog.build(store, "test")


@pytest.fixture
def runner(store, catalog):
    def make(model, **limits):
        return AgentRunner(store, catalog, client_factory=model.client, limits=AgentLimits(**limits))

    return make


def cited(label, sentence):
    """An answer quoting the fact with this label: `sentence` has {v} for its value and {id} for its ID."""
    def build(payload):
        fact = next(f for f in payload["facts"] if label.casefold() in f["label"].casefold())
        return {"answer": sentence.format(v=fact["value"], id=fact["id"]), "points": [],
                "visual": {"type": "none", "fact_ids": []}, "follow_ups": ["Which ads ran in Boston?"]}

    return build


def said(text):
    return {"answer": text, "points": [], "visual": {"type": "none", "fact_ids": []}, "follow_ups": []}


def booked(outcome):
    return {(a.ad_id, a.scope_id): a.amount_cents for a in outcome.plan.allocations}


COUNT_ADS = (calls(resolve("Starbucks", "brand")), calls(("list_ads", {"campaign_id": STARBUCKS})), "DONE")


def test_a_count_is_answered_from_the_tools_facts(runner):
    model = Model(COUNT_ADS, [cited("client ads", "Starbucks has {v} [{id}].")])
    outcome = runner(model).run("How many ads are we running for Starbucks?", AgentState())

    assert outcome.status == "answered" and outcome.checked == "passed"
    assert [s.name for s in outcome.steps] == ["resolve_entity", "list_ads"]
    assert outcome.answer.startswith("Starbucks has 8")
    assert (outcome.kind, outcome.title) == ("inventory", "Ads")
    assert outcome.state.campaign_id == STARBUCKS and outcome.state.client == "Starbucks"
    assert outcome.follow_ups and len(outcome.usage) == 5  # three steps, the writer and the absence check


def test_an_unsupported_number_is_rewritten_once(runner):
    model = Model(COUNT_ADS, [said("Starbucks has 9 ads."), cited("client ads", "Starbucks has {v} [{id}].")])
    outcome = runner(model).run("How many ads do we have?", AgentState())

    assert outcome.checked == "rewritten" and "9 ads" not in outcome.answer
    rewrite = model.seen[-1][0][-1]["content"]
    assert "9" in rewrite


def test_two_unsupported_answers_leave_the_facts_alone(runner):
    model = Model(COUNT_ADS, [said("Starbucks has 9 ads."), said("Starbucks has 11 ads.")])
    outcome = runner(model).run("How many ads do we have?", AgentState())

    assert outcome.checked == "facts_only" and outcome.answer == NOT_WORDED
    assert outcome.points == () and outcome.visual is None and outcome.facts


BEST_IN_BOSTON = (calls(resolve("Starbucks", "brand"), resolve("Boston", "region")),
                  calls(("get_performance", {"campaign_id": STARBUCKS, "region": "Boston"})))


def test_a_choice_that_is_the_users_is_asked_even_when_the_model_forgets(runner):
    model = Model((*BEST_IN_BOSTON, "DONE", "I will pick the newest."))
    outcome = runner(model).run("Which Starbucks ad worked best in Boston?", AgentState())

    assert outcome.status == "clarify" and outcome.answer == WHICH
    assert 2 <= len(outcome.options) <= 4 and outcome.plan is None
    assert outcome.state.pending_question["question"] == "Which Starbucks ad worked best in Boston?"
    forced = model.seen[-1][1]["tool_choice"]
    assert forced == {"type": "function", "function": {"name": "ask_user"}}


def test_the_models_own_question_and_choices_are_used(runner):
    options = [{"label": "The completed A/B test", "resolves": {"case_id": "case_01"}},
               {"label": "All snapshots pooled", "resolves": {"pool_across_cases": True}}]
    model = Model((*BEST_IN_BOSTON, calls(("ask_user", {"question": "Which view?", "options": options}))))
    outcome = runner(model).run("Which Starbucks ad worked best in Boston?", AgentState())

    assert outcome.status == "clarify" and outcome.answer == "Which view?"
    assert [label for _, label, _ in outcome.options] == ["The completed A/B test", "All snapshots pooled"]
    assert outcome.steps[-1].status == "asked"


def test_an_option_naming_a_record_that_does_not_exist_is_not_offered(runner):
    options = [{"label": "Invented", "resolves": {"case_id": "case_99999"}},
               {"label": "Also invented", "resolves": {"ad_ids": ["ad_99999"]}}]
    model = Model((*BEST_IN_BOSTON, calls(("ask_user", {"question": "Which view?", "options": options}))))
    outcome = runner(model).run("Which Starbucks ad worked best in Boston?", AgentState())

    assert outcome.status == "clarify"
    assert all(resolves.get("case_id") != "case_99999" for _, _, resolves in outcome.options)


def test_a_click_answers_the_first_question_for_the_chosen_decision(runner):
    first = runner(Model((*BEST_IN_BOSTON, "DONE", "no"))).run("Which Starbucks ad worked best in Boston?",
                                                               AgentState())
    chosen = next(o for _, _, o in first.options if o.get("case_id"))
    step = calls(("get_performance", {"campaign_id": STARBUCKS, "case_id": chosen["case_id"], "region": "Boston"}))
    model = Model((step, "DONE"), [cited("Lowest cost", "The lowest cost per outcome is {v} [{id}].")])
    pending = first.state.pending_question

    outcome = runner(model).run(pending["question"], first.state, chosen={"label": "chosen", "resolves": chosen})

    assert outcome.status == "answered" and outcome.state.case_id == chosen["case_id"]
    assert outcome.state.pending_question is None and outcome.rows


H1 = (calls(("plan_budget", {"case_id": "case_01"})), "DONE")


def test_a_plan_is_computed_by_code_and_drawn_from_its_facts(runner):
    model = Model(H1, [cited("held back", "Book the two Boston and Seattle placements; {v} [{id}] stays unbooked.")],
                  planner_case="case_01")
    start = AgentState(client="Starbucks", campaign_id=STARBUCKS, case_id="case_01")
    outcome = runner(model).run("How should we distribute our $180 between Boston and Seattle?", start)

    assert booked(outcome) == {("ad_12", "scope_110"): 5500, ("ad_13", "scope_29"): 11000}
    assert outcome.plan.held_cents == 1500
    assert outcome.visual.type == "allocation" and outcome.kind == "book"
    assert outcome.state.plans[-1].case_id == "case_01"


def test_a_call_that_failed_does_not_name_the_answer(runner):
    start = AgentState(client="Starbucks", campaign_id=STARBUCKS, case_id="case_01")
    steps = (calls(("plan_budget", {"case_id": "case_01"}), ("compare_turns", {"turn_a": "no such turn"})), "DONE")

    outcome = runner(Model(steps, [said("Booked.")], planner_case="case_01")).run("Plan it.", start)

    assert outcome.steps[-1].status == "failed" and (outcome.title, outcome.kind) == ("What to book", "book")


def test_a_follow_up_keeps_the_decision_and_changes_only_what_was_said(runner):
    start = AgentState(client="Starbucks", campaign_id=STARBUCKS, case_id="case_01")
    first = runner(Model(H1, [said("Booked.")], planner_case="case_01")).run("Plan it.", start)
    steps = (calls(("plan_budget", {"case_id": "case_01", "budget_cents": 4000, "regions_only": ["Boston"]})),
             calls(("compare_turns", {})), "DONE")
    model = Model(steps, [said("Only Boston is booked now.")], planner_case="case_01")

    second = runner(model).run("Try $40 instead, Boston only.", first.state,
                               history=({"question": "Plan it.", "answer": first.answer},))

    assert booked(second) == {("ad_12", "scope_110"): 4000}
    assert second.title == "What changes" and second.kind == "change"
    assert second.state.budget_cents == 4000 and second.state.regions_only == ("Boston",)
    assert any("earlier plan" in f.label for f in second.facts)
    opening = model.seen[0][0]
    assert any(m["role"] == "user" and m["content"] == "Plan it." for m in opening)
    assert "case_01" in opening[1]["content"]


def test_a_question_outside_the_data_calls_no_tool(runner):
    model = Model(("I can help with your campaigns' ads, results and budgets.",))
    outcome = runner(model).run("What's the weather in Boston?", AgentState())

    assert outcome.status == "out_of_scope" and outcome.steps == () and outcome.checked == "no_figures"
    assert outcome.kind == "unsupported"


def test_a_figure_made_up_without_tools_is_not_shown(runner):
    model = Model(("It is 72 degrees in Boston.",))
    outcome = runner(model).run("What's the weather in Boston?", AgentState())

    assert outcome.checked == "facts_only" and "72" not in outcome.answer


def test_a_name_that_is_not_in_the_data_is_a_no_match(runner):
    model = Model((calls(resolve("Starbucks", "brand"), resolve("Atlantis", "region")), "DONE"),
                  [said("Atlantis is not in the data.")])
    outcome = runner(model).run("Show Starbucks results in Atlantis.", AgentState())

    assert outcome.status == "no_match" and outcome.plan is None and not outcome.rows


def test_a_wrong_call_is_reported_back_and_the_turn_goes_on(runner):
    model = Model((calls(("delete_everything", {}), ("list_ads", {"campaign_id": "campaign_nope"})), *COUNT_ADS),
                  [cited("client ads", "Starbucks has {v} [{id}].")])
    outcome = runner(model).run("How many ads do we have?", AgentState())

    assert [s.status for s in outcome.steps] == ["failed", "failed", "ran", "ran"]
    assert outcome.status == "answered"
    told = [m for m in model.seen[1][0] if m.get("role") == "tool"]
    assert "there is no tool" in told[0]["content"]
    assert model.seen[1][1]["reasoning_effort"] == "medium"


def test_the_step_limit_ends_a_turn_that_will_not_stop(runner):
    model = Model([calls(resolve("Starbucks", "brand"))] * 2)
    outcome = runner(model, max_steps=2).run("How many ads?", AgentState())

    assert outcome.status == "partial" and len(outcome.steps) == 2


def test_a_refused_key_fails_the_turn_without_inventing_an_answer(runner):
    def complete(model, messages, params):
        raise BackendError(401, "no")

    broken = SimpleNamespace(client=lambda: LLMClient(SimpleNamespace(complete=complete), SETTINGS))
    outcome = runner(broken).run("How many ads?", AgentState())

    assert outcome.status == "failed" and "refused" in outcome.answer and not outcome.facts


def test_one_question_cannot_make_an_unlimited_number_of_calls(runner):
    """A reply may ask for any number of tools at once; each plan is paid, so the turn stops running them."""
    many = calls(*[("get_campaign", {"campaign_id": STARBUCKS})] * 40)

    outcome = runner(Model((many, "DONE"), [said("Done.")])).run("Every budget, please.", AgentState())

    ran = [s for s in outcome.steps if s.status == "ran"]
    assert len(ran) == CALLS_PER_TURN and len(outcome.steps) == 40
    assert "too many" in outcome.steps[-1].detail.casefold()


def test_the_turn_cap_is_checked_before_each_call_not_only_between_replies(runner):
    start = AgentState(client="Starbucks", campaign_id=STARBUCKS, case_id="case_01")
    twice = calls(("plan_budget", {"case_id": "case_01", "budget_cents": 4000}),
                  ("plan_budget", {"case_id": "case_01", "budget_cents": 5000}))

    outcome = runner(Model((twice, "DONE"), [said("Planned.")], planner_case="case_01"),
                     turn_cap_usd=1e-9).run("Two budgets.", start)

    assert [s.status for s in outcome.steps] == ["ran", "failed"]


def test_a_number_the_model_put_into_a_name_it_looked_up_supports_nothing(runner):
    look = calls(resolve("zzz 987654", "region"))

    outcome = runner(Model((look, "DONE"), [said("It costs $987,654."), said("It costs $987,654.")])).run(
        "Where is that?", AgentState())

    assert "987,654" not in outcome.answer


def test_a_question_back_holds_no_invented_figure(runner):
    options = [{"label": "Boston", "resolves": {"region": "Boston"}},
               {"label": "Seattle", "resolves": {"region": "Seattle"}}]
    ask = calls(("ask_user", {"question": "Do you mean the $999 plan?", "options": options}))

    outcome = runner(Model((ask,))).run("Which one?", AgentState(client="Starbucks", campaign_id=STARBUCKS))

    assert outcome.status == "clarify" and "999" not in outcome.answer and outcome.answer == WHICH


def test_a_follow_up_with_an_invented_figure_is_not_offered(runner):
    reply = {"answer": "Here they are.", "points": [], "visual": {"type": "none", "fact_ids": []},
             "follow_ups": ["Why did it cost $999?", "Which ads ran in Boston?"]}
    steps = (calls(("get_campaign", {"campaign_id": STARBUCKS})), "DONE")

    outcome = runner(Model(steps, [reply])).run("About the campaign?", AgentState())

    assert outcome.follow_ups == ("Which ads ran in Boston?",)


def test_the_writer_is_not_given_another_clients_budget_or_dates(runner):
    """The thread was about Starbucks and this turn is about another client: nothing of the first is context."""
    start = AgentState(client="Starbucks", campaign_id=STARBUCKS, case_id="case_01", budget_cents=123400,
                       region="Boston")
    seen = {}
    reply = said("Here they are.")
    steps = (calls(("get_campaign", {"campaign_id": "campaign_01"})), "DONE")

    runner(Model(steps, [lambda payload: seen.update(payload["context"]) or reply])).run("And IKEA?", start)

    assert seen == {"client": "IKEA"}


def test_a_choice_naming_a_place_with_a_hyphen_is_offered_as_the_data_spells_it(runner):
    options = [{"label": "Dallas-Fort Worth", "resolves": {"region": "Dallas-Fort Worth"}},
               {"label": "All snapshots pooled", "resolves": {"pool_across_cases": True}}]
    model = Model((calls(("ask_user", {"question": "Which view?", "options": options})),))
    outcome = runner(model).run("How did the ads do there?", AgentState())

    assert outcome.options[0][2] == {"region": "Dallas\u2013Fort Worth"}


def test_the_writer_is_told_the_decisions_own_date_apart_from_a_what_if_date(runner):
    start = AgentState(client="Starbucks", campaign_id=STARBUCKS, case_id="case_01")
    seen = {}
    steps = (calls(("get_performance", {"campaign_id": STARBUCKS, "case_id": "case_01", "region": "Boston",
                                        "as_of": "2026-06-04"})), "DONE")

    runner(Model(steps, [lambda payload: seen.update(payload["context"]) or said("Here.")])).run(
        "Boston with what we knew on June 4?", start)

    assert seen["decision_dated"] == "June 5, 2026" and seen["evidence_up_to"] == "June 4, 2026"


# ---- asking cannot fail the turn ------------------------------------------------

LIST = calls(("list_ads", {"campaign_id": STARBUCKS}))
INVENTED = [{"label": "Invented", "resolves": {"case_id": "case_99999"}},
            {"label": "Also invented", "resolves": {"ad_ids": ["ad_99999"]}}]


def ask(options, question="Which view?"):
    return calls(("ask_user", {"question": question, "options": options}))


def told(model, index):
    """The tool results the model was given before its step `index`."""
    return [m["content"] for m in model.seen[index][0] if m.get("role") == "tool"]


def offered(model, index):
    return {s["function"]["name"] for s in model.seen[index][1]["tools"]}


def test_a_choice_may_set_something_no_tool_listed(runner):
    options = [{"label": "All recorded history", "resolves": {"scope": "all_history_pooled"}},
               {"label": "Done by 2026-06-30", "resolves": {"deadline": "2026-06-30"}},
               {"label": "Something else"}]
    outcome = runner(Model((ask(options),))).run("Where should money go?", AgentState())

    assert outcome.status == "clarify" and [label for _, label, _ in outcome.options] == [o["label"] for o in options]
    assert outcome.options[1][2] == {"deadline": "2026-06-30"}


def test_a_chosen_deadline_is_kept(runner):
    model = Model((LIST, "DONE"), [said("Here.")])
    outcome = runner(model).run("Where should money go?", AgentState(client="Starbucks", campaign_id=STARBUCKS),
                                chosen={"label": "By June 30", "resolves": {"deadline": "2026-06-30"}})

    assert outcome.state.deadline == "2026-06-30"


def test_a_question_may_repeat_what_a_tool_listed(runner, catalog):
    """find_cases lists decisions without making facts of them: a choice naming one is not an invented figure."""
    find = calls(("find_cases", {"campaign_id": STARBUCKS, "region": "Boston"}))
    listed = case_options([s for s in catalog.scenarios_of(STARBUCKS) if "Boston" in places(s)])
    model = Model((find, ask(listed)))
    outcome = runner(model).run("How should we split $180 between Boston and Seattle?", AgentState())

    assert outcome.status == "clarify" and [s.status for s in outcome.steps] == ["ran", "asked"]
    assert [label for _, label, _ in outcome.options] == [o["label"] for o in listed]


def test_a_refused_question_is_returned_to_the_model_to_fix(runner):
    fixed = [{"label": "Boston", "resolves": {"region": "Boston"}},
             {"label": "Seattle", "resolves": {"region": "Seattle"}}]
    model = Model((ask(INVENTED), ask(fixed)))
    outcome = runner(model).run("Which one?", AgentState())

    assert outcome.status == "clarify" and [s.status for s in outcome.steps] == ["failed", "asked"]
    assert "case_99999" in told(model, 1)[0]


def test_a_question_refused_twice_is_withdrawn_and_the_turn_goes_on(runner):
    model = Model((ask(INVENTED), ask(INVENTED), LIST, "DONE"), [cited("client ads", "Starbucks has {v} [{id}].")])
    outcome = runner(model).run("How many ads?", AgentState())

    assert outcome.status == "answered" and outcome.answer.startswith("Starbucks has 8")
    assert "ask_user" in offered(model, 1) and "ask_user" not in offered(model, 2)
    assert "assum" in told(model, 2)[-1]


def test_a_model_that_gives_up_after_a_refused_question_is_told_to_assume(runner):
    """A tool left the choice open, the question for it was refused and the model stopped: it must still look."""
    pooled = calls(("get_performance", {"campaign_id": STARBUCKS, "region": "Boston", "pool_across_cases": True}))
    bad = calls(("ask_user", {"question": "Which view?", "options": []}))
    model = Model((*BEST_IN_BOSTON, bad, "DONE", pooled, "DONE"), [said("Pooled across history, here it is.")])
    outcome = runner(model).run("Which Starbucks ad worked best in Boston?", AgentState())

    assert outcome.status != "clarify" and any(f.group == "cost" for f in outcome.facts)


# ---- the best ad with no decision named ------------------------------------------

ALL_HISTORY = (calls(("get_performance", {"campaign_id": STARBUCKS, "group_by": ["ad"], "pool_across_cases": True}),
                     ("check_guardrail", {"campaign_id": STARBUCKS, "pool_across_cases": True})), "DONE")


def test_all_history_is_answered_without_asking(runner):
    model = Model(ALL_HISTORY, [cited("Lowest pooled cost", "Pooled across history, the cheapest is {v} [{id}].")])
    outcome = runner(model).run("Which Starbucks ad is best to invest $100 in?", AgentState())

    assert outcome.status == "answered" and (outcome.title, outcome.kind) == ("Results", "compare")
    assert outcome.options == () and outcome.plan is None


# ---- nothing is called missing that was not looked up ---------------------------

def test_data_that_was_never_looked_up_is_not_called_missing(runner):
    model = Model((LIST, "DONE"), [said("No ad results are provided."), said("Here are the ads.")],
                  absent=[["results"]])
    outcome = runner(model).run("Which ad is useless?", AgentState())

    assert outcome.status == "partial" and outcome.answer == "Here are the ads."
    assert any("ad results" in point for point in outcome.points)
    assert "ad results" in model.seen[-1][0][-1]["content"]


def test_a_claim_that_survives_the_rewrite_is_replaced(runner):
    model = Model((LIST, "DONE"), [said("No ad results are provided."), said("There are no results.")],
                  absent=[["results"], ["results"]])
    outcome = runner(model).run("Which ad is useless?", AgentState())

    assert outcome.status == "partial" and outcome.checked == "facts_only"
    assert "no results" not in outcome.answer.casefold() and "did not retrieve" in outcome.answer
    assert "ad results" in outcome.answer


# Seen live: the ads had been listed, the judge read a claim into the answer, and the page then said they had not
# been retrieved.
def test_a_dropped_claim_about_data_that_was_retrieved_leaves_no_note(runner):
    model = Model((LIST, "DONE"), [said("We have no ads."), said("Here are the ads.")], absent=[["ads"]])
    outcome = runner(model).run("Which ads do we run?", AgentState())

    assert outcome.status == "answered" and outcome.answer == "Here are the ads."
    assert not any("retrieve" in point for point in outcome.points)


def test_data_that_was_retrieved_is_never_said_not_to_have_been(runner):
    model = Model((LIST, "DONE"), [said("We have no ads."), said("There are no ads.")], absent=[["ads"], ["ads"]])
    outcome = runner(model).run("Which ads do we run?", AgentState())

    assert outcome.checked == "facts_only" and "no ads" not in outcome.answer.casefold()
    assert "did not retrieve" not in outcome.answer and "here are the facts" in outcome.answer
    assert not any("retrieve" in point for point in outcome.points)


def test_data_a_tool_looked_for_and_did_not_find_may_be_called_missing(runner):
    none = calls(("get_performance", {"campaign_id": STARBUCKS, "case_id": "case_01", "ad_ids": ["ad_16"]}))
    model = Model((none, "DONE"), [said("ad_16 has no results in that decision.")], absent=[["results"]])
    outcome = runner(model).run("How did ad_16 do on June 5?", AgentState(client="Starbucks",
                                                                          campaign_id=STARBUCKS))

    assert outcome.status == "answered" and outcome.points == ()


def test_a_lookup_that_failed_makes_the_answer_partial_and_is_named(runner):
    broken = calls(("get_ab_tests", {"campaign_id": "campaign_nope"}))
    model = Model((LIST, broken, "DONE"), [said("Here are the ads.")])
    outcome = runner(model).run("Which ads do we run, and what did the tests say?", AgentState())

    assert outcome.status == "partial" and any("A/B tests" in point for point in outcome.points)
    assert any("A/B tests" in note for note in model.seen[-1][0][1]["content"].split('"notes"')[1:])


def test_a_reply_without_tools_cannot_say_data_is_missing(runner):
    model = Model(("I have no ad results for that.",), absent=[["results"]])
    outcome = runner(model).run("Which ad is useless?", AgentState())

    assert outcome.status == "partial" and "no ad results" not in outcome.answer
    assert "not looked" in outcome.answer


# ---- the number check -----------------------------------------------------------

def test_an_answer_that_states_no_figure_is_not_called_matched(runner):
    model = Model(COUNT_ADS, [said("Here are the ads.")])
    outcome = runner(model).run("Which ads do we run?", AgentState())

    assert outcome.checked == "no_figures"


def test_an_answer_that_could_not_be_checked_is_not_called_complete(runner):
    model = Model(COUNT_ADS, [cited("client ads", "Starbucks has {v} [{id}].")], absent=[BackendError(400, "no")] * 4)
    outcome = runner(model).run("How many ads do we have?", AgentState())

    assert outcome.status == "partial" and outcome.answer.startswith("Starbucks has 8")
    assert any("could not be checked" in point for point in outcome.points)


@pytest.mark.parametrize("peers, status", [(True, "answered"), (False, "partial")])
def test_a_competitors_missing_results_may_be_said_once_its_ads_were_looked_up(runner, peers, status):
    """A competitor's ad comes with no results. Listing it is the lookup that shows that; listing without it is not."""
    look = calls(("list_ads", {"campaign_id": STARBUCKS, "include_peers": peers}))
    model = Model((look, "DONE"), [said("There are no results for Dunkin'."), said("Here they are.")],
                  absent=[["competitor"]])
    outcome = runner(model).run("Compare us with Dunkin'.", AgentState())

    assert outcome.status == status
