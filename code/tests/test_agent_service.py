"""A conversation answered by the agent, through the same service the page talks to. The model is scripted."""
import pytest

from campaign_agent.application.contracts import AskInput, Context, Patch
from campaign_agent.application.readings import TraceReadings
from campaign_agent.application.service import DeskService
from campaign_agent.conversation.repository import SqliteRepository
from campaign_agent.llm.env import AgentLimits
from tests.test_agent_loop import BEST_IN_BOSTON, COUNT_ADS, STARBUCKS, Model, calls, cited, said


class Talk:
    def __init__(self, store, tmp_path, models=(), *, live=True, limits=AgentLimits()):
        self.models, self.count = list(models), 0
        self.repository = SqliteRepository(tmp_path / "desk.sqlite")
        self.service = DeskService(store, self.repository, data_version="test", readings=TraceReadings.default(),
                                   live_client_factory=self._client if live else None, limits=limits)
        self.thread = self.service.create_thread()
        self.current = None

    def _client(self):
        return self.current.client()

    def send(self, message="", *, after=None, mode="live", **fields):
        if message or fields.get("choice_id"):
            self.current = self.models.pop(0) if self.models and mode == "live" else self.current
        self.count += 1
        ask = AskInput(client_request_id=f"r{self.count}", message=message, mode=mode,
                       parent_turn_id=after.turn_id if after else None, **fields)
        return self.service.ask(Context(thread_id=self.thread), ask)


def test_a_typed_question_is_answered_with_its_trace(store, tmp_path):
    talk = Talk(store, tmp_path, [Model(COUNT_ADS, [cited("client ads", "Starbucks has {v} [{id}].")])])
    turn = talk.send("How many ads are we running for Starbucks?")

    assert turn.status == "answered" and turn.message.startswith("Starbucks has 8")
    assert [s.name for s in turn.agent.steps] == ["resolve_entity", "list_ads"]
    assert turn.agent.checked == "passed"
    assert turn.agent.prompt_versions == ("agent.v6", "composer.v4", "absence.v3")
    assert turn.usage.mode == "live" and turn.usage.calls == 5
    assert turn.context.client == "Starbucks" and turn.ads
    assert talk.service.get_thread("local", talk.thread)[0].agent == turn.agent
    assert talk.repository.turn("local", talk.thread, turn.turn_id).state["agent"]["campaign_id"] == STARBUCKS


def test_without_the_model_a_typed_question_is_not_guessed_at(store, tmp_path):
    offline = Talk(store, tmp_path, live=False).send("How many ads are we running?", mode="offline")

    assert offline.status == "no_match" and offline.title == "Needs the model" and "--allow-live" in offline.message
    assert offline.usage.calls == 0 and offline.agent is None


def test_a_click_on_the_agents_question_answers_the_first_question(store, tmp_path):
    step = calls(("get_performance", {"campaign_id": STARBUCKS, "case_id": "case_01", "region": "Boston"}))
    options = [{"label": "The completed A/B test", "resolves": {"case_id": "case_01"}},
               {"label": "All snapshots pooled", "resolves": {"pool_across_cases": True}}]
    asking = Model((*BEST_IN_BOSTON, calls(("ask_user", {"question": "Which view?", "options": options}))))
    answering = Model((step, "DONE"), [cited("Lowest cost", "The lowest cost per outcome is {v} [{id}].")])
    talk = Talk(store, tmp_path, [asking, answering])

    asked = talk.send("Which Starbucks ad worked best in Boston?")
    assert asked.status == "clarify" and [o.label for o in asked.agent.options][0] == "The completed A/B test"

    answered = talk.send(after=asked, choice_id=asked.agent.options[0].id)
    assert answered.status == "answered" and answered.question == "The completed A/B test"
    assert answered.rows and answered.context.client == "Starbucks"
    assert answering.seen[0][0][2]["content"] == "Which Starbucks ad worked best in Boston?"


def test_a_choice_nobody_offered_is_refused(store, tmp_path):
    talk = Talk(store, tmp_path, [Model(COUNT_ADS, [said("Here they are.")])])
    first = talk.send("Which ads do we run?")

    turn = talk.send(after=first, choice_id="opt-1")

    assert turn.status == "failed" and "choice_id" in turn.errors


def test_a_question_after_a_replayed_request_keeps_that_decision(store, tmp_path):
    follow = Model((calls(("plan_budget", {"case_id": "case_01", "budget_cents": 4000, "regions_only": ["Boston"]})),
                    calls(("compare_turns", {})), "DONE"),
                   [said("Only Boston is booked now.")], planner_case="case_01")
    talk = Talk(store, tmp_path, [follow])
    first = talk.send(scenario_id="case_01", mode="offline")
    assert first.plan and first.agent is None

    second = talk.send("Try $40 instead, Boston only.", after=first)

    assert [(a.ad_id, a.amount_cents) for a in second.plan.allocations] == [("ad_12", 4000)]
    assert second.title == "What changes" and second.delta
    assert second.context.budget_cents == 4000 and second.context.origins["budget_cents"] == "user"


def test_a_control_changes_the_answer_the_agent_gave(store, tmp_path):
    plan = Model((calls(("resolve_entity", {"text": "case_01", "kind": "case"})),
                  calls(("plan_budget", {"case_id": "case_01"})), "DONE"), [said("Booked.")], planner_case="case_01")
    talk = Talk(store, tmp_path, [plan])
    first = talk.send("Plan case_01.")
    assert first.plan

    changed = talk.send(after=first, mode="offline", patch=Patch(budget_cents=4000))

    assert changed.context.budget_cents == 4000 and changed.plan.budget_cents == 4000
    state = talk.repository.turn("local", talk.thread, changed.turn_id).state["agent"]
    assert state["budget_cents"] == 4000 and state["case_id"] == "case_01" and len(state["plans"]) == 2


def test_the_thread_spending_limit_stops_before_the_model(store, tmp_path):
    talk = Talk(store, tmp_path, [Model(COUNT_ADS, [said("Here.")]), Model()],
                limits=AgentLimits(thread_cap_usd=1e-12))
    first = talk.send("Which ads do we run?")
    # the scripted model has no price, so the first turn is given one
    with talk.repository._connect() as connection, connection:
        connection.execute("UPDATE turns SET usage_json = ?", ('{"cost_usd": 0.01}',))

    second = talk.send("And in Boston?", after=first)

    assert second.status == "partial" and second.title == "Limit reached" and second.usage.calls == 0


def test_progress_is_only_told_to_the_conversations_owner(store, tmp_path):
    talk = Talk(store, tmp_path)

    assert talk.service.progress("local", talk.thread, "r1") == []
    assert talk.service.progress("other", talk.thread, "r1") is None


# ---- what the buttons under an answer keep -------------------------------------

def one_answer(store, tmp_path):
    talk = Talk(store, tmp_path, [Model(COUNT_ADS, [cited("client ads", "Starbucks has {v} [{id}].")])])
    return talk, talk.send("How many ads are we running for Starbucks?")


def test_an_answer_can_be_rated_again_and_the_rating_taken_back(store, tmp_path):
    talk, turn = one_answer(store, tmp_path)
    talk.service.rate("local", talk.thread, turn.turn_id, "up")
    talk.service.rate("local", talk.thread, turn.turn_id, "down")

    assert talk.service.ratings("local", talk.thread) == {turn.turn_id: "down"}
    talk.service.rate("local", talk.thread, turn.turn_id, None)
    assert talk.service.ratings("local", talk.thread) == {}


def test_only_an_answer_of_this_conversation_can_be_rated(store, tmp_path):
    talk, turn = one_answer(store, tmp_path)
    other = talk.service.create_thread()

    for thread, turn_id in ((talk.thread, "turn-none"), (other, turn.turn_id)):
        with pytest.raises(LookupError):
            talk.service.rate("local", thread, turn_id, "up")


def test_what_was_asked_is_kept_so_that_it_can_be_asked_again(store, tmp_path):
    talk, turn = one_answer(store, tmp_path)

    assert talk.service.asked("local", talk.thread) == {
        turn.turn_id: {"message": "How many ads are we running for Starbucks?"}}
