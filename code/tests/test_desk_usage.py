"""Tokens and money per model for every turn. The "live" client here is a stand-in: nothing is called or paid."""
from __future__ import annotations

import dataclasses

import pytest

from campaign_agent.application.contracts import Patch, Usage
from campaign_agent.application.readings import replay_client
from campaign_agent.llm.client import FakeBackend, LLMClient
from campaign_agent.llm.dry import SETTINGS
from campaign_agent.llm.env import AgentLimits
from tests.test_conversation_eval import Desk

LUNA_IN, LUNA_OUT = 0.1, 0.5  # USD per million tokens, the price table's row for openai/gpt-6-luna


def priced(model: str):
    """A live client that answers like the saved reading, billed as `model` from the price table."""
    settings = dataclasses.replace(SETTINGS, model_text=model, model_vision=model, price_input=None, price_output=None)

    def client() -> LLMClient:
        return LLMClient(FakeBackend(replay_client({"terms": []}).backend.replies), settings)

    return client


def live_turn(store, path, model: str):
    desk = Desk(store, path, live=priced(model))
    return desk, desk.original(mode="live")


def test_an_offline_turn_used_no_model(store, tmp_path):
    usage = Desk(store, tmp_path).original().usage
    assert (usage.calls, usage.cost_usd, usage.models) == (0, 0.0, ())


def test_a_live_turn_says_what_each_model_used_and_cost(store, tmp_path):
    _, turn = live_turn(store, tmp_path, "openai/gpt-6-luna")
    [used] = turn.usage.models
    assert used.model == "openai/gpt-6-luna" and used.calls == turn.usage.calls >= 1
    assert used.input_tokens > 0 and used.output_tokens > 0
    expected = (used.input_tokens * LUNA_IN + used.output_tokens * LUNA_OUT) / 1e6
    assert used.cost_usd == pytest.approx(expected, abs=2e-6)
    assert turn.usage.cost_usd == pytest.approx(used.cost_usd, abs=2e-6)


def test_a_model_without_a_price_has_tokens_but_an_unknown_cost(store, tmp_path):
    _, turn = live_turn(store, tmp_path, "vendor/unpriced")
    [used] = turn.usage.models
    assert used.input_tokens > 0 and used.cost_usd is None and turn.usage.cost_usd is None


def test_the_figures_come_back_with_the_saved_conversation(store, tmp_path):
    desk, turn = live_turn(store, tmp_path, "openai/gpt-6-luna")
    again = desk.service.get_turn("local", desk.thread, turn.turn_id)
    assert again.usage == turn.usage


def test_a_turn_saved_before_models_were_listed_still_reads():
    assert Usage.model_validate({"mode": "live", "calls": 1, "cost_usd": 0.1}).models == ()


def test_a_conversation_at_its_cap_is_not_planned_with_the_model_again(store, tmp_path):
    """The cap counts every paid turn, a replayed request and a changed value as much as a typed question."""
    desk = Desk(store, tmp_path, live=priced("openai/gpt-6-luna"), limits=AgentLimits(thread_cap_usd=1e-9))
    first = desk.original(mode="live")
    assert first.usage.calls >= 1
    again = desk.original(mode="live")
    changed = desk.ask(parent=first, patch=Patch(budget_cents=4000), mode="live")
    for turn in (again, changed):
        assert turn.plan is None and turn.usage.calls == 0 and "limit" in turn.message.lower()
