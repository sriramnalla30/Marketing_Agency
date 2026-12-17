"""What a follow-up keeps, replaces or drops, and where turns are kept. No model, no network."""
from __future__ import annotations

import sqlite3

import pytest

from campaign_agent.application.contracts import Patch
from campaign_agent.conversation import state
from campaign_agent.conversation.repository import SchemaError, SqliteRepository, TurnRecord
from campaign_agent.discovery.types import Scenario, ScopeInfo

BOSTON_ONLY = state.Frame(campaign_id="c1", scenario_id="s1", regions=("Boston",),
                          patch=Patch(regions=("Boston",), budget_cents=4000), answer="book", plan_turn_id="t2")


def scenario(as_of="2026-06-05", deadline="2026-06-07"):
    scope = ScopeInfo("scope_1", "Boston", "US", "Facebook", "facebook_feed", "iPhone", "new", True)
    return Scenario("s1", "sample", "c1", "Brand", as_of, deadline, "cost_per_outcome", "order", 18000,
                    "uninstall_rate", "<=", 10.0, "?", (scope,), (), ())


# ---- merging ----------------------------------------------------------------

def test_a_later_value_wins_and_the_rest_is_kept():
    earlier = Patch(budget_cents=4000, regions=("Boston",))
    merged = state.merge_patch(earlier, Patch(budget_cents=2000, as_of="2026-06-04"))
    assert merged == Patch(budget_cents=2000, regions=("Boston",), as_of="2026-06-04")
    assert state.merge_patch(merged, Patch()) == merged


def test_a_zero_budget_is_a_value_not_an_absence():
    assert state.merge_patch(Patch(budget_cents=4000), Patch(budget_cents=0)).budget_cents == 0


def test_a_control_must_name_something_the_decision_has():
    assert state.unknown_names(scenario(), Patch(regions=("boston",)), delivered=("ad_1",)) == {}
    found = state.unknown_names(scenario(), Patch(regions=("Atlantis",), ad_ids=("ad_9",)), delivered=("ad_1",))
    assert set(found) == {"regions", "ad_ids"} and "Atlantis" in found["regions"] and "ad_9" in found["ad_ids"]


def test_the_same_decision_keeps_everything():
    carried, warnings = state.carry(BOSTON_ONLY, "c1", "s1")
    assert carried == BOSTON_ONLY and warnings == ()


@pytest.mark.parametrize("campaign, scenario_id", [("c2", "s9"), ("c1", "s2")])
def test_another_decision_inherits_no_money_or_place(campaign, scenario_id):
    carried, warnings = state.carry(BOSTON_ONLY, campaign, scenario_id)
    assert carried == state.Frame(campaign_id=campaign, scenario_id=scenario_id)
    assert warnings and "not carried over" in warnings[0]


def test_nothing_to_warn_about_when_nothing_was_set():
    plain = state.Frame(campaign_id="c1", scenario_id="s1", regions=("Boston",))
    assert state.carry(plain, "c2", "s9")[1] == () and state.carry(None, "c1", "s1")[1] == ()


# ---- dates ---------------------------------------------------------------------

def test_a_deadline_before_the_cutoff_names_the_field_that_was_changed():
    assert set(state.date_errors(scenario(), Patch(as_of="2026-06-08"))) == {"as_of"}
    assert set(state.date_errors(scenario(), Patch(deadline="2026-06-04"))) == {"deadline"}
    assert set(state.date_errors(scenario(), Patch(as_of="2026-06-08", deadline="2026-06-07"))) == {"deadline"}
    assert state.date_errors(scenario(), Patch(as_of="2026-06-07")) == {}


def test_a_frame_survives_being_written_down():
    assert state.Frame.load(BOSTON_ONLY.dump()) == BOSTON_ONLY


# ---- repository -------------------------------------------------------------

def record(turn_id="t1", thread="th1", key="k1", workspace="local", parent=None, choices=None):
    return TurnRecord(turn_id=turn_id, thread_id=thread, workspace=workspace, parent_turn_id=parent,
                      client_request_id=key, payload_hash="h", request_json="{}", result_json='{"a":1}',
                      state={"campaign_id": "c1", "scenario_id": "s1", "regions": ["Boston"]},
                      choices=choices or {}, data_version="v1", mode="offline", usage={"calls": 0})


@pytest.fixture
def repo(tmp_path):
    repository = SqliteRepository(tmp_path / "nested" / "desk.sqlite")
    repository.create_thread("th1", "local")
    repository.create_thread("th2", "other")
    return repository


def test_a_turn_is_read_back_by_its_owner_only(repo):
    assert repo.save_turn(record(choices={"choice-a": {"scenario_id": "s1"}}))
    found = repo.turn("local", "th1", "t1")
    assert found.result_json == '{"a":1}' and found.choices == {"choice-a": {"scenario_id": "s1"}}
    assert found.state["regions"] == ["Boston"] and found.data_version == "v1"
    assert repo.turn("other", "th1", "t1") is None and repo.turn("local", "th2", "t1") is None
    assert repo.thread_workspace("th1") == "local" and repo.thread_workspace("nope") is None


def test_one_request_key_commits_one_turn(repo):
    assert repo.save_turn(record()) is True
    assert repo.save_turn(record(turn_id="t2")) is False
    assert repo.by_request("th1", "k1").turn_id == "t1" and repo.by_request("th1", "other") is None
    assert [t.turn_id for t in repo.turns("local", "th1")] == ["t1"]


def test_turns_come_back_in_the_order_they_were_made(repo):
    for number in (3, 1, 2):
        repo.save_turn(record(turn_id=f"t{number}", key=f"k{number}"))
    assert [t.turn_id for t in repo.turns("local", "th1")] == ["t3", "t1", "t2"]


def test_a_restart_reads_the_same_file(repo):
    repo.save_turn(record())
    assert SqliteRepository(repo.path).turn("local", "th1", "t1").turn_id == "t1"


def test_a_file_from_another_schema_is_refused(tmp_path):
    path = tmp_path / "old.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA user_version = 99")
    connection.close()
    with pytest.raises(SchemaError):
        SqliteRepository(path)
