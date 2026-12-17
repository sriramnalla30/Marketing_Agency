"""The checks on a conversational answer, made apart from whatever produced it. No model, no network."""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from campaign_agent.application.contracts import (AskInput, Allocation, Citation, ComparisonRow, Context, Fact, Patch,
                                                   Plan)
from campaign_agent.data.dossier import build_dossier, strip_audit
from campaign_agent.llm.client import BackendError, FakeBackend, LLMClient
from campaign_agent.llm.dry import SETTINGS, dry_client
from campaign_agent.metrics.engine import compute, result_of
from campaign_agent.planning.constrain import Constraints, Option
from campaign_agent.planning.draft import fill
from campaign_agent.planning.pipeline import run_case
from evaluation.conversation import Expected, check_answer

CAMPAIGN, AS_OF = "campaign_03", "2026-06-05"


def expected(**changes):
    fields = {"campaign_id": CAMPAIGN, "as_of": AS_OF, "budget_cents": 18000, "regions": ("Boston",),
              "only_regions": ("Boston",), "only_ad_ids": None,
              "scope_regions": {"scope_110": "Boston", "scope_29": "Seattle"},
              "scope_caps": {"scope_110": 7000, "scope_29": 11000}}
    return Expected(**{**fields, **changes})


def allocation(ad_id="ad_12", scope_id="scope_110", region="Boston", cents=5500, sources=("ad-limit_01",)):
    return Allocation(ad_id=ad_id, ad_label=ad_id, scope_id=scope_id, region=region, amount_cents=cents,
                      sources=sources)


def plan(*allocations, budget=18000):
    return Plan(budget_cents=budget, held_cents=budget - sum(a.amount_cents for a in allocations),
                allocations=allocations)


ROW = ComparisonRow(key="ad_12|scope_110", ad_id="ad_12", ad_label="Text", format="text", scope_id="scope_110",
                    region="Boston", cap_cents=5500, sources=("secondary-report_02",))
CITATIONS = tuple(Citation(id=i, kind="record", visible_on=AS_OF, excerpt="x")
                  for i in ("secondary-report_02", "ad-limit_01"))
FACT = Fact(id="f1", label="Uninstalls", value=4.0, unit="percent", status="confirmed",
            sources=("secondary-report_02",))


def results(store, expect=None, **parts):
    given = {"rows": (ROW,), "facts": (FACT,), "citations": CITATIONS, "plan": plan(allocation()), **parts}
    return {c.name: c.status for c in check_answer(store, expect or expected(), **given)}


def test_a_sound_answer_passes_every_check_that_can_run(store):
    assert results(store) == {"scope_matches_intent": "pass", "sources_visible": "pass", "no_peer_funded": "pass",
                              "within_budget_and_caps": "pass", "evaluator_review": "not_run"}


def test_without_a_plan_the_money_checks_are_not_run(store):
    found = results(store, plan=None)
    assert found["no_peer_funded"] == found["within_budget_and_caps"] == "not_run"


@pytest.mark.parametrize("parts", [
    {"plan": plan(allocation(scope_id="scope_29", region="Seattle"))},  # outside "only in Boston"
    {"rows": (ROW.model_copy(update={"region": "Seattle", "scope_id": "scope_29"}),)},
    {"plan": plan(allocation(scope_id="scope_999", region="Boston"))},  # not a placement of this decision
])
def test_money_or_rows_outside_what_was_asked_fail(store, parts):
    assert results(store, **parts)["scope_matches_intent"] == "fail"


def test_an_ad_that_was_not_asked_for_fails(store):
    assert results(store, expected(only_ad_ids=("ad_13",)))["scope_matches_intent"] == "fail"


@pytest.mark.parametrize("parts", [
    {"facts": (FACT.model_copy(update={"sources": ("secondary-report_01",)}),)},  # cited nowhere
    {"citations": (*CITATIONS, Citation(id="secondary-report_05", kind="record", excerpt="x"))},  # written later
    {"citations": (*CITATIONS, Citation(id="nothing_01", kind="record", excerpt="x"))},
])
def test_an_uncited_or_future_source_fails(store, parts):
    assert results(store, **parts)["sources_visible"] == "fail"


def test_a_funded_peer_fails(store):
    peer = store.ads_for_campaign(CAMPAIGN, "peer")[0]["ad_id"]
    assert results(store, plan=plan(allocation(ad_id=peer)))["no_peer_funded"] == "fail"


@pytest.mark.parametrize("given", [
    plan(allocation(cents=5600)),  # above the booking's own limit
    plan(allocation(), allocation(ad_id="ad_13", cents=2000)),  # above the placement's limit
    Plan(budget_cents=18000, held_cents=0, allocations=(allocation(),)),  # held money that does not add up
    plan(allocation(), budget=20000),  # not the budget that was asked
])
def test_money_above_a_limit_fails(store, given):
    assert results(store, plan=given)["within_budget_and_caps"] == "fail"


def test_the_evaluator_reads_the_produced_row(store):
    run = run_case(store, "case_01", dry_client())
    good = {"request": store.request("case_01"), "trace": run.trace}
    checks = {c.name: c for c in check_answer(store, expected(), run=good)}
    assert checks["evaluator_review"].status in ("pass", "warn")

    spoiled = {**run.trace, "final_row": {**run.row, "unallocated_budget_usd": "999"}}
    checks = {c.name: c for c in check_answer(store, expected(), run={**good, "trace": spoiled})}
    assert checks["evaluator_review"].status == "fail" and "999" in checks["evaluator_review"].detail


# ---- acceptance rows that the engine already answers; kept here so the desk cannot drift from them ------------

def option(ad_id, cap=100, price=None):
    return Option(ad_id, "scope_1", cap, price, (), None, None, 1.0)


def test_an_all_or_nothing_slot_is_not_part_booked():
    assert fill(Constraints(50, True, None, {}, (), (option("ad_1", cap=60, price=60),))) == []


def test_a_joint_cap_holds_over_two_passing_options():
    constraints = Constraints(200, True, None, {}, ((frozenset({"ad_1", "ad_2"}), 90),),
                              (option("ad_1", cap=60), option("ad_2", cap=60)))
    assert sum(a["allocation_usd"] for a in fill(constraints)) == 90


def delivery(numerator, denominator):
    report = {"report_id": "secondary-report_1", "metric": "rate", "numerator": numerator, "denominator": denominator,
              "reported_on": "2026-06-05", "window_days": None, "settles_on": None, "measurement_definition": "final"}
    outcome = {"report_id": "outcome-report_1", "count": 4, "reported_on": "2026-06-05",
               "measurement_definition": "final", "settles_on": None}
    return {"delivery_id": "delivery_1", "delivery_date": "2026-06-01", "spend_usd": 40.0,
            "outcomes": {"order": {"history": [outcome]}}, "secondaries": {"rate": {"history": [report]}}}


def test_a_minimum_rate_met_exactly_passes():
    request = {"success_event": "order", "secondary_metric": "rate", "secondary_operator": ">=",
               "secondary_limit_pct": 10.0, "objective": "net_value", "incentive_cost_usd": None}
    result = result_of([delivery(1, 10)], request, None)
    assert result.secondary.meets_limit is True
    assert (result.primary.value, result.primary.status) == (None, "unavailable")  # no value: not zero


def test_the_pending_seattle_result_stays_pending(store):
    bundle = compute(strip_audit(build_dossier(store, "case_01")))
    seattle = next(c for c in bundle.candidates if (c.ad_id, c.scope_id) == ("ad_12", "scope_29"))
    secondary = seattle.result.secondary
    assert (secondary.status, secondary.value, secondary.meets_limit) == ("pending", None, None)
    assert seattle.result.secondary_report_ids == ("secondary-report_04",)  # not the report written later


# ---- the service without the model: recorded requests and changed values --------------------------

class Readings:
    """The saved reading of the first sample: no rule in words beyond the dataset's columns."""

    def __init__(self, known=("case_01",), spec=None):
        self.known, self.spec = known, spec

    def reading_for(self, scenario_id):
        if scenario_id not in self.known:
            return None
        return {"terms": []} if self.spec is None else {"terms": [], "spec": self.spec}


class Desk:
    def __init__(self, store, path, readings=None, live=None, **options):
        from campaign_agent.application.service import DeskService
        from campaign_agent.conversation.repository import SqliteRepository

        self.repository = SqliteRepository(path / "desk.sqlite")
        self.service = DeskService(store, self.repository, data_version="test", readings=readings or Readings(),
                                   live_client_factory=live, **options)
        self.thread, self.sent = self.service.create_thread(), 0

    def ask(self, message="", parent=None, **fields):
        self.sent += 1
        fields.setdefault("client_request_id", f"r{self.sent}")
        ask = AskInput(message=message, parent_turn_id=parent.turn_id if parent else None, **fields)
        return self.service.ask(Context(thread_id=self.thread), ask)

    def original(self, **fields):
        return self.ask(scenario_id="case_01", **fields)

    def change(self, parent, **values):
        return self.ask(parent=parent, patch=Patch(**values))

    def boston(self):
        """The first recorded request, with money allowed in Boston only."""
        return self.change(self.original(), regions=("Boston",))


@pytest.fixture
def desk(store, tmp_path):
    return Desk(store, tmp_path)


def booked(turn) -> dict:
    return {(a.ad_id, a.region): a.amount_cents for a in turn.plan.allocations}


def everything(turn) -> str:
    return turn.model_dump_json()


def test_an_original_request_can_be_replayed_directly(desk):
    turn = desk.original()
    assert turn.status == "answered" and booked(turn) == {("ad_12", "Boston"): 5500, ("ad_13", "Seattle"): 11000}
    assert turn.context.origins["budget_cents"] == "scenario" and turn.usage.calls == 0
    assert desk.ask(scenario_id="case_nope").errors.keys() == {"scenario_id"}


def test_words_sent_with_an_original_request_are_not_read(desk, store):
    turn = desk.ask("Put all of it on Seattle and spend $5.", scenario_id="case_01")
    assert booked(turn) == {("ad_12", "Boston"): 5500, ("ad_13", "Seattle"): 11000}
    assert turn.question.startswith(store.request("case_01")["question"][:40])


def test_a_change_with_no_decision_behind_it_is_refused(desk):
    nothing = desk.ask(scenario_id="case_nope")
    turn = desk.change(nothing, budget_cents=4000)
    assert turn.status == "failed" and "no decision" in turn.message and turn.plan is None
    assert desk.ask(patch=Patch(budget_cents=4000)).status == "failed"


def test_a_place_limits_where_the_money_goes(desk):
    turn = desk.boston()
    assert booked(turn) == {("ad_12", "Boston"): 5500} and turn.plan.held_cents == 12500
    assert turn.plan.drafted_by == "code" and turn.context.scope == "Boston only"
    cited = {c.id for c in turn.citations}
    assert turn.facts and cited and {s for f in turn.facts for s in f.sources} <= cited
    assert {c.name: c.status for c in turn.checks}["sources_visible"] == "pass"


def test_a_smaller_budget_branches_and_leaves_the_parent(desk):
    parent = desk.boston()
    child = desk.change(parent, budget_cents=4000)
    assert child.parent_turn_id == parent.turn_id and child.context.scope == "Boston only"
    assert booked(child) == {("ad_12", "Boston"): 4000} and child.plan.held_cents == 0
    assert child.context.origins["budget_cents"] == "user"
    assert any(d.before == "$55" and d.after == "$40" for d in child.delta)
    assert desk.service.get_turn("local", desk.thread, parent.turn_id) == parent


def test_a_changed_ceiling_is_labelled_as_hypothetical(desk):
    turn = desk.change(desk.boston(), secondary_limit_pct=12)
    assert booked(turn) == {("ad_13", "Boston"): 7000} and turn.plan.held_cents == 11000
    assert turn.context.limit_pct == 12 and turn.context.origins["limit_pct"] == "user"
    assert "hypothetical" in " ".join((turn.message, *turn.warnings)).lower()
    assert {c.name: c.status for c in turn.checks}["within_budget_and_caps"] == "pass"


def test_an_earlier_cutoff_replans_without_the_later_note(desk):
    turn = desk.change(desk.boston(), as_of="2026-06-04")
    assert booked(turn) == {("ad_12", "Boston"): 7000} and turn.context.as_of == "2026-06-04"
    assert "ad-limit_01" not in everything(turn) and "secondary-report_05" not in everything(turn)


def test_a_pending_result_is_not_zero_and_its_later_report_stays_unseen(desk):
    turn = desk.original()
    seattle = next(r for r in turn.rows if (r.ad_id, r.region) == ("ad_12", "Seattle"))
    assert (seattle.rate_status, seattle.rate_pct, seattle.meets_limit) == ("pending", None, None)
    assert "secondary-report_04" in {c.id for c in turn.citations}
    assert "secondary-report_05" not in everything(turn)


def test_a_deadline_before_the_cutoff_is_a_field_error(desk):
    parent = desk.boston()
    turn = desk.change(parent, as_of="2026-06-08", deadline="2026-06-07")
    assert turn.status == "failed" and turn.errors and turn.plan is None
    assert not any(s.name == "plan" and s.status == "ran" for s in turn.stages)
    assert desk.service.get_turn("local", desk.thread, parent.turn_id) == parent
    assert booked(desk.change(turn, budget_cents=4000)) == {("ad_12", "Boston"): 4000}  # nothing was lost


def test_nothing_to_spend_books_nothing_and_says_it_once(desk):
    turn = desk.change(desk.boston(), budget_cents=0)
    assert turn.status == "answered" and turn.plan.allocations == () and turn.plan.budget_cents == 0
    assert "No rollout" in turn.message and "budget is $0" in turn.message
    assert "$0 stays held" not in turn.message and turn.suggestions == ()


def test_a_follow_up_test_the_request_asks_for_is_only_proposed(store, tmp_path):
    asked = Desk(store, tmp_path, readings=Readings(spec={"test_wanted": True})).original()
    said = " ".join((asked.message, *asked.warnings, *(f"{f.label} {f.value}" for f in asked.facts))).lower()
    assert "proposed" in said and "not run" in said
    plain = Desk(store, tmp_path / "plain").original()
    assert "proposed" not in " ".join((plain.message, *plain.warnings)).lower()


def test_the_same_request_key_is_one_job_and_one_turn(desk):
    first = desk.original(client_request_id="same")
    again = desk.original(client_request_id="same")
    assert first == again and len(desk.service.get_thread("local", desk.thread)) == 1
    from campaign_agent.application.service import Conflict

    with pytest.raises(Conflict):
        desk.ask(scenario_id="case_02", client_request_id="same")


def test_a_provider_that_fails_gives_no_confident_plan(store, tmp_path):
    def failing():
        def refuse(model, messages, params):
            return BackendError(500, "upstream secret detail C:/private/key")

        return LLMClient(FakeBackend(refuse), SETTINGS, sleep=lambda _: None)

    desk = Desk(store, tmp_path, live=failing)
    offline = desk.original()
    assert offline.usage.calls == 0  # an offline turn never touches the live client
    turn = desk.original(mode="live")
    assert turn.status in ("partial", "failed") and turn.plan is None
    assert turn.usage.mode == "live" and turn.usage.calls >= 1 and turn.usage.cost_usd is None
    assert "private" not in everything(turn) and "upstream" not in everything(turn)


def test_without_a_saved_reading_nothing_is_planned(store, tmp_path):
    turn = Desk(store, tmp_path, readings=Readings(known=())).original()
    assert turn.status == "partial" and turn.plan is None and turn.rows
    assert "booking rules" in turn.message and "not been read" in turn.message


def test_another_workspace_sees_nothing(desk):
    turn = desk.original()
    assert desk.service.get_turn("intruder", desk.thread, turn.turn_id) is None
    assert desk.service.get_thread("intruder", desk.thread) is None
    assert desk.service.get_turn("local", "no-such-thread", turn.turn_id) is None
    ask = AskInput(client_request_id="x", scenario_id="case_01")
    for context in (Context(thread_id=desk.thread, workspace="intruder"), Context(thread_id="no-such-thread")):
        with pytest.raises(LookupError):
            desk.service.ask(context, ask)
    other = desk.service.create_thread()
    with pytest.raises(LookupError):  # a turn of one thread is not a parent in another
        desk.service.ask(Context(thread_id=other), ask.model_copy(update={"parent_turn_id": turn.turn_id}))


def test_no_result_names_a_case_or_a_path(desk, store):
    for turn in (desk.original(), desk.boston()):
        text = everything(turn)
        assert "case_" not in text and str(store.dataset_dir) not in text and ":\\\\" not in text


def test_the_archive_can_be_explored(desk):
    assert desk.service.explore()["brands"] and {"id", "question"} <= set(desk.service.requests()[0])


@pytest.mark.parametrize("patch, field", [
    (Patch(regions=("Atlantis",)), "regions"),
    (Patch(ad_ids=("ad_999",)), "ad_ids"),
])
def test_a_control_naming_something_this_decision_lacks_is_an_error(desk, patch, field):
    turn = desk.ask(parent=desk.boston(), patch=patch)
    assert turn.status == "failed" and set(turn.errors) == {field} and turn.plan is None


def test_two_sends_at_once_are_one_job(store, tmp_path):
    started, release = [], threading.Event()

    class Slow(Readings):
        def reading_for(self, scenario_id):
            started.append(scenario_id)
            release.wait(5)
            return super().reading_for(scenario_id)

    desk = Desk(store, tmp_path, readings=Slow())
    with ThreadPoolExecutor(2) as pool:
        ask = lambda _: desk.ask(scenario_id="case_01", client_request_id="twice")
        sent = [pool.submit(ask, n) for n in range(2)]
        time.sleep(0.5)  # long enough for the second send to reach the first one's job
        release.set()
        first, second = (s.result(timeout=30) for s in sent)
    assert first == second and started == ["case_01"]
    assert len(desk.service.get_thread("local", desk.thread)) == 1


def test_new_data_keeps_old_answers_apart(store, desk):
    from campaign_agent.application.service import DeskService

    plan = desk.boston()
    desk.service = DeskService(store, desk.repository, data_version="newer", readings=Readings())
    changed = desk.change(plan, budget_cents=4000)
    assert changed.delta == () and "data changed" in " ".join(changed.warnings).lower()
    assert changed.data_version == "newer" and desk.service.get_turn("local", desk.thread, plan.turn_id) == plan
