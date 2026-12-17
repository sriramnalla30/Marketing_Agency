"""The fourteen tools, without a model: every golden fact comes out of the data, and the gates hold."""
import re

import pytest

from campaign_agent.agent import tools, visuals
from campaign_agent.agent.types import AgentState, PlanSnapshot, ToolContext, iso
from campaign_agent.agent.verify import unsupported
from campaign_agent.application.readings import TraceReadings, replay_client
from campaign_agent.discovery.catalog import Catalog
from campaign_agent.format import money

STARBUCKS = "campaign_03"


@pytest.fixture(scope="module")
def catalog(store):
    return Catalog.build(store, "test")


@pytest.fixture
def context(store, catalog):
    def make(*, established=(), **state):
        ctx = ToolContext(store=store, catalog=catalog, state=AgentState(**state))
        ctx.established_cases.update(established)
        if state.get("case_id"):
            ctx.established_cases.add(state["case_id"])
        return ctx

    return make


def planning(context, case_id, **state):
    """A context whose planner reads the booking rules an earlier run saved, so nothing is paid for."""
    ctx = context(case_id=case_id, campaign_id=STARBUCKS, **state)
    reading = TraceReadings.default().reading_for(case_id)
    if reading is None:
        pytest.skip(f"no saved reading for {case_id}")
    ctx.client_factory = lambda: replay_client(reading)
    return ctx


def run(ctx, name, **arguments):
    result, step = tools.run_tool(ctx, name, arguments)
    assert step.name == name
    return result


def value(result, *words):
    """The one fact whose label is the words, or holds all of them."""
    found = [f for f in result.facts if f.label.casefold() == " ".join(words).casefold()] \
        or [f for f in result.facts if all(w.casefold() in f.label.casefold() for w in words)]
    assert len(found) == 1, (words, [f.label for f in result.facts])
    return found[0]


def booked(ctx):
    return {(a.ad_id, a.scope_id): a.amount_cents for a in ctx.plan.allocations}


# ---- decisions ----------------------------------------------------------------

def test_money_the_user_means_to_spend_is_not_a_search_filter(context):
    """"$100 more for the next months" names no decision: searching for a $100 one finds nothing and says so."""
    refused = run(context(), "find_cases", campaign_id=STARBUCKS, budget_usd=100)
    assert "budget_usd" in refused.error
    found = run(context(), "find_cases", campaign_id=STARBUCKS, as_of_to="2026-06-05")
    assert found.rows and all(row["budget"].startswith("$") for row in found.rows)
    described = next(s["function"] for s in tools.schemas() if s["function"]["name"] == "find_cases")
    assert "budget_usd" not in described["parameters"]["properties"] and "not a filter" in described["description"]


@pytest.mark.parametrize("said", ["Starbucks", "starbucks", "Starbuks"])
def test_a_brand_resolves_to_its_campaign(context, said):
    ctx = context()
    run(ctx, "resolve_entity", text=said, kind="brand")
    assert ctx.used["campaign_id"] == STARBUCKS and ctx.used["client"] == "Starbucks"


def test_a_peer_brand_is_never_a_client(context):
    ctx = context(campaign_id=STARBUCKS, client="Starbucks")
    result = run(ctx, "resolve_entity", text="Dunkin'", kind="brand")
    assert "competitor" in result.facts[0].display and "campaign_id" not in ctx.used


def test_an_unknown_place_is_said_to_be_unknown_and_not_replaced(context):
    ctx = context(campaign_id=STARBUCKS)
    result = run(ctx, "resolve_entity", text="Atlantis", kind="region")
    assert result.facts[0].status == "unavailable"
    assert "region" not in ctx.used and "Seattle" in result.notes[0]


def test_the_biggest_budget_is_renault(context):
    result = run(context(), "get_campaign")
    first = value(result, "Largest total budget", "Renault", "campaign_17")
    assert first.value == 81_000 and first.display == "$810"


# ---- inventory ----------------------------------------------------------------

def test_starbucks_has_eight_client_ads_and_the_peer_is_not_one(context):
    ctx = context()
    result = run(ctx, "list_ads", campaign_id=STARBUCKS)
    assert value(result, "Starbucks client ads").value == 8
    assert value(result, "Text ads").value == 1 and value(result, "Video ads").value == 7
    assert "ad_17" not in value(result, "IDs of the").value
    assert any("ad_17" in rule for rule in ctx.rules)
    assert result.facts[0].sources and len(ctx.ads) == 8


def test_boston_ads(context):
    result = run(context(), "list_ads", campaign_id=STARBUCKS, region="Boston")
    ids = set(value(result, "IDs of the").value.split(", "))
    assert ids == {"ad_12", "ad_13", "ad_14", "ad_146", "ad_15", "ad_16"}


def test_bad_arguments_say_how_to_fix_them(context):
    result, step = tools.run_tool(context(), "list_ads", {"campaign_id": "campaign_999"})
    assert step.status == "failed" and "resolve_entity" in result.error
    result, step = tools.run_tool(context(), "list_ads", {"brand": "Starbucks"})
    assert step.status == "failed" and "campaign_id" in result.error
    assert tools.run_tool(context(), "drop_table", {})[1].status == "failed"


# ---- results ------------------------------------------------------------------

def test_the_completed_boston_comparison(context):
    ctx = context()
    tests = run(ctx, "get_ab_tests", campaign_id=STARBUCKS, region="Boston")
    assert value(tests, "Cost per outcome", "ad_13").value == 600
    assert value(tests, "Cost per outcome", "ad_12").value == 900
    assert "ab-test_01" in value(tests, "ab-test_01, reported").sources
    assert ctx.used["case_id"] == "case_01" and "case_01" in ctx.established_cases

    results = run(ctx, "get_performance", campaign_id=STARBUCKS, case_id="case_01",
                  delivery_ids=["delivery_01", "delivery_02"])
    video = value(results, "Cost per outcome, Video ad_13 in Boston")
    assert video.value == 600 and video.formula == "$72 / 12 = $6"
    assert value(results, "Cost per outcome, Text ad_12 in Boston").value == 900


def test_results_across_snapshots_ask_first_and_pool_without_repeats(context):
    ctx = context()
    asked = run(ctx, "get_performance", campaign_id=STARBUCKS, region="Boston")
    assert asked.error == "ambiguous" and not asked.facts
    assert {"pool_across_cases": True} in [o["resolves"] for o in asked.options]
    assert any(o["resolves"].get("case_id") == "case_01" for o in asked.options)

    pooled = run(ctx, "get_performance", campaign_id=STARBUCKS, region="Boston", pool_across_cases=True)
    assert value(pooled, "Repeat records counted once").value > 0
    assert all("pooled across" in f.label for f in pooled.facts if f.group == "cost")


# All history, repeated records counted once: (cents per first fulfilled order, uninstall rate %, runs)
ALL_HISTORY = {"ad_16": (300, 2.42, 4), "ad_15": (378, 5.23, 4), "ad_14": (454, 6.58, 4), "ad_146": (486, 8.14, 6),
               "ad_12": (491, 7.58, 26), "ad_13": (598, 7.64, 26), "ad_193": (1562, 6.54, 1),
               "ad_192": (2119, 5.13, 1)}


def of(result, ad_id, group):
    """The one fact of this kind about this ad: "ad_14" is not "ad_146"."""
    found = [f for f in result.facts if f.group == group and re.search(rf"\b{ad_id}\b", f.label)]
    assert len(found) == 1, (ad_id, group, [f.label for f in result.facts if f.group == group])
    return found[0]


def test_pooled_history_gives_cost_spend_and_runs_for_every_ad(context):
    result = run(context(), "get_performance", campaign_id=STARBUCKS, group_by=["ad"], pool_across_cases=True)
    for ad_id, (cost, _, runs) in ALL_HISTORY.items():
        assert of(result, ad_id, "cost").value == cost, ad_id
        assert of(result, ad_id, "runs").value == runs, ad_id
        assert of(result, ad_id, "spend").value > 0
    assert not any("ad_17" in f.label for f in result.facts)


def test_pooled_history_says_which_ads_rest_on_few_runs(context):
    result = run(context(), "get_performance", campaign_id=STARBUCKS, pool_across_cases=True)
    thin = value(result, "Thin evidence")
    assert "ad_16" in thin.value and "ad_12" not in thin.value and "ad_13" not in thin.value
    assert any("useless" in note or "proven" in note for note in result.notes)
    assert "ad_16" in value(result, "Lowest pooled cost per outcome").value
    assert "ad_146" in value(result, "Lowest pooled cost per outcome among ads with 5 or more runs").value
    assert "ad_192" in value(result, "Highest pooled cost per outcome").value


def test_the_guardrail_can_be_read_over_all_history(context):
    ctx = context()
    result = run(ctx, "check_guardrail", campaign_id=STARBUCKS, pool_across_cases=True)
    assert not result.error
    for ad_id, (_, rate, _) in ALL_HISTORY.items():
        fact = of(result, ad_id, "rate")
        assert fact.value == pytest.approx(rate, abs=0.005) and "passes" in fact.label and fact.sources, ad_id
    limits = sorted(f.value for f in result.facts if f.group == "limit")
    assert limits == [10, 14]
    assert value(result, "over the", "limit").value == "none"
    assert any("book" in note for note in result.notes)
    assert ctx.used["campaign_id"] == STARBUCKS and not ctx.used.get("case_id")


def test_a_pooled_what_if_limit_fails_the_ads_above_it(context):
    result = run(context(), "check_guardrail", campaign_id=STARBUCKS, pool_across_cases=True, limit_pct=7)
    assert "fails" in of(result, "ad_146", "rate").label and "passes" in of(result, "ad_16", "rate").label
    assert "ad_146" in value(result, "over the", "limit").value


def test_a_guardrail_check_needs_a_decision_or_all_history(context):
    assert "case_id" in run(context(campaign_id=STARBUCKS), "check_guardrail").error


def test_seattle_pick_in_case_04(context):
    ctx = context(case_id="case_04", campaign_id=STARBUCKS)
    result = run(ctx, "get_performance", campaign_id=STARBUCKS, case_id="case_04", region="Seattle")
    assert value(result, "Cost per outcome, Video ad_16 in Seattle (scope_69)").value == 394
    assert value(result, "Cost per outcome, Video ad_15 in Seattle (scope_69)").value == 585
    best = value(result, "can be booked and pass the limit")
    assert best.value == "ad_16"
    guard = run(ctx, "check_guardrail", case_id="case_04", region="Seattle", ad_ids=["ad_15"])
    pending = value(guard, "Video ad_15", "scope_69", "pending")
    assert pending.value is None and pending.status == "pending"


# ---- guardrails ---------------------------------------------------------------

def test_the_boston_video_fails_the_uninstall_limit(context):
    ctx = context(case_id="case_01", campaign_id=STARBUCKS)
    result = run(ctx, "check_guardrail", case_id="case_01", region="Boston")
    video = value(result, "Video ad_13", "fails")
    assert video.value == 12 and "secondary-report_01" in video.sources
    assert value(result, "Text ad_12", "passes").value == 4
    assert value(result, "Limit on the").value == 10


def test_the_seattle_text_ad_is_pending_and_never_zero(context):
    ctx = context(case_id="case_01", campaign_id=STARBUCKS)
    result = run(ctx, "check_guardrail", case_id="case_01", region="Seattle", ad_ids=["ad_12"])
    pending = value(result, "Text ad_12", "pending")
    assert pending.value is None and pending.display == "pending"
    assert "secondary-report_04" in pending.sources
    assert value(result, "Decision deadline").value == "2026-06-07"
    assert value(result, "expected on").value == "2026-06-08"
    assert all("secondary-report_05" not in f.sources and f.display != "0%" for f in result.facts)


def test_a_decision_is_never_picked_for_the_user(context):
    ctx = context(campaign_id=STARBUCKS)
    for name in ("check_guardrail", "plan_budget"):
        result = run(ctx, name, case_id="case_01")
        assert result.error == "ambiguous" and result.options and not result.facts
    assert ctx.plan is None


# ---- video --------------------------------------------------------------------

def test_video_segments_of_case_34(context):
    result = run(context(case_id="case_34", campaign_id=STARBUCKS), "get_video_segments", case_id="case_34")
    assert value(result, "from 0s to 3s").value == 0.71
    best = value(result, "from 4s to 7.8s")
    assert best.value == 5.28 and best.sources == ("video-segment_473",)
    assert value(result, "Highest click rate").value == "4000-7800 ms"


# ---- plans --------------------------------------------------------------------

def test_the_180_dollar_plan(context):
    ctx = planning(context, "case_01")
    result = run(ctx, "plan_budget", case_id="case_01")
    assert booked(ctx) == {("ad_12", "scope_110"): 5500, ("ad_13", "scope_29"): 11000}
    assert ctx.plan.held_cents == 1500 and value(result, "Held back").value == 1500
    assert not [c for c in ctx.checks if c.status == "fail"]


def test_a_smaller_boston_only_plan_and_its_change(context):
    ctx = planning(context, "case_01")
    run(ctx, "plan_budget", case_id="case_01")
    earlier = ctx.plans_made[-1]
    again = planning(context, "case_01", plans=(earlier,))
    run(again, "plan_budget", case_id="case_01", budget_cents=4000, regions_only=["Boston"])
    assert booked(again) == {("ad_12", "scope_110"): 4000}
    change = run(again, "compare_turns")
    assert value(change, "Budget, earlier plan").value == 18000
    assert value(change, "ad_13 in Seattle, new plan").value == 0


def test_a_higher_ceiling_lets_the_boston_video_pass(context):
    ctx = planning(context, "case_01")
    result = run(ctx, "plan_budget", case_id="case_01", secondary_limit_pct=12)
    assert value(result, "Video ad_13 in Boston: passes").value == 12
    assert any("assumption" in w for w in ctx.warnings)


def test_an_earlier_cutoff_hides_the_later_booking_note(context):
    ctx = planning(context, "case_01")
    run(ctx, "plan_budget", case_id="case_01", as_of="2026-06-04")
    assert booked(ctx)[("ad_12", "scope_110")] == 7000
    assert "ad-limit_01" not in ctx.citations


def test_a_follow_up_keeps_what_the_user_had_set(context):
    ctx = planning(context, "case_01", budget_cents=4000, regions_only=("Boston",))
    run(ctx, "plan_budget", case_id="case_01")
    assert booked(ctx) == {("ad_12", "scope_110"): 4000}
    cleared = planning(context, "case_01", budget_cents=4000, regions_only=("Boston",))
    run(cleared, "plan_budget", case_id="case_01", regions_only=[])
    assert cleared.used["regions_only"] == () and cleared.plan.budget_cents == 4000


def test_a_what_if_asked_first_is_compared_with_the_plan_on_the_recorded_values(context):
    ctx = planning(context, "case_01")
    run(ctx, "plan_budget", case_id="case_01", as_of="2026-06-04", regions_only=["Boston"])
    change = run(ctx, "compare_turns")
    assert not change.error
    assert value(change, "ad_12 in Boston, recorded plan").value == 5500
    assert value(change, "ad_12 in Boston, new plan").value == 7000
    assert any("recorded values" in note for note in change.notes)
    assert booked(ctx) == {("ad_12", "scope_110"): 7000}  # the answer's plan stays the what-if


def test_compare_needs_an_earlier_plan(context):
    ctx = context()
    ctx.plans_made.append(PlanSnapshot("case_01", 1, 1, (), "2026-06-05"))
    assert "earlier plan" in run(ctx, "compare_turns").error


def test_every_decision_can_be_found_by_its_brand_places_and_date(context, catalog):
    """A decision the tools could not reach would be a question the desk could never answer."""
    ctx = context()
    for scenario in catalog.scenarios.values():
        found = run(ctx, "find_cases", campaign_id=scenario.campaign_id, region=scenario.scopes[0].region,
                    as_of_from=scenario.as_of, as_of_to=scenario.as_of,
                    objective=scenario.objective, limit=20)
        assert scenario.scenario_id in {row["case_id"] for row in found.rows} or len(found.rows) == 20, \
            scenario.scenario_id


def test_a_place_that_only_resembles_one_of_another_client_is_not_taken(context):
    """"Atlantis" is close in spelling to a city of some campaign; with no client settled it must not become it."""
    ctx = context()
    result = run(ctx, "resolve_entity", text="Atlantis", kind="region")
    assert result.facts[0].status == "unavailable" and not result.rows
    assert not ctx.used.get("region")


def test_a_misspelt_place_of_the_settled_client_is_still_found(context):
    ctx = context(campaign_id=STARBUCKS)
    result = run(ctx, "resolve_entity", text="Seatle", kind="region")
    assert result.rows[0]["id"] == "Seattle" and ctx.used.get("region") == "Seattle"


def test_a_description_of_an_ad_is_not_reported_as_a_missing_name(context):
    """Ads have no titles. "The pickup video" is something to look for, not a name the data lacks."""
    result = run(context(campaign_id=STARBUCKS), "resolve_entity", text="pickup video", kind="ad")
    assert result.error and "get_video_segments" in result.error and not result.facts


def test_an_ad_id_that_does_not_exist_is_still_said_to_be_missing(context):
    result = run(context(campaign_id=STARBUCKS), "resolve_entity", text="ad_99999", kind="ad")
    assert result.facts[0].status == "unavailable"


@pytest.mark.parametrize("written", ["20250101", "2026-W01-1", "June 4"])
def test_a_date_is_only_taken_as_year_month_day(written):
    """Dates are compared as text against the records, so any other spelling would let later records in."""
    with pytest.raises(ValueError):
        iso(written)


def test_the_verifier_reads_money_written_against_its_currency():
    assert unsupported(["It costs USD5000."], ()) and unsupported(["It costs ad 7777 dollars."], ())


# ---- what a thread has set, and whose records a call may read --------------------

CUT = dict(campaign_id=STARBUCKS, case_id="case_01")


def test_an_arm_that_ran_as_two_deliveries_is_one_pooled_result(context):
    result = run(context(campaign_id=STARBUCKS), "get_ab_tests", campaign_id=STARBUCKS, case_id="case_412")
    costs = {f.label.split(",")[1].split(" in ")[0].strip(): f.value for f in result.facts if f.group == "cost"}
    assert costs == {"Video ad_13": 846, "Video ad_146": 458}
    assert any("delivery_536, delivery_537" in note for note in result.notes)


def test_the_date_set_earlier_in_the_conversation_still_cuts_the_evidence(context):
    ctx = context(as_of="2026-05-28", **CUT)
    checked = run(ctx, "check_guardrail", case_id="case_01")
    assert all(f.as_of == "2026-05-28" for f in checked.facts if f.group == "rate")
    measured = run(ctx, "get_performance", campaign_id=STARBUCKS, case_id="case_01")
    assert all(f.value is None for f in measured.facts if f.group == "cost")
    assert not run(ctx, "get_ab_tests", campaign_id=STARBUCKS, case_id="case_01").facts
    limits = run(context(as_of="2026-05-20", **CUT), "get_limits", case_id="case_01")
    assert not [f for f in limits.facts if f.group == "ad_limit"]


def test_the_what_if_limit_set_earlier_is_the_one_checked(context):
    result = run(context(secondary_limit_pct=1.0, **CUT), "check_guardrail", case_id="case_01")
    limit = next(f for f in result.facts if f.group == "limit")
    assert (limit.value, limit.status) == (1.0, "hypothetical")


def test_a_date_given_now_replaces_the_one_set_earlier(context):
    result = run(context(as_of="2026-05-28", **CUT), "check_guardrail", case_id="case_01", as_of="2026-06-05")
    assert all(f.as_of == "2026-06-05" for f in result.facts if f.group == "rate")


def test_a_budget_of_nothing_set_earlier_is_still_the_budget(context):
    ctx = planning(context, "case_01", budget_cents=0)
    run(ctx, "plan_budget", case_id="case_01")
    assert ctx.plan.budget_cents == 0 and not ctx.plan.allocations


@pytest.mark.parametrize("name", ["get_ab_tests", "list_placements", "list_ads", "get_performance"])
def test_a_decision_of_another_client_is_not_read_under_this_one(context, catalog, name):
    other = next(s for s in catalog.scenarios.values() if s.campaign_id != STARBUCKS and s.comparison_ids)
    result = run(context(campaign_id=STARBUCKS), name, campaign_id=STARBUCKS, case_id=other.scenario_id)
    assert "not a decision" in result.error and not result.facts


def test_the_models_operator_cannot_turn_the_limit_around(context):
    result = run(context(**CUT), "check_guardrail", case_id="case_01", operator=">=")
    assert "operator" in result.error and not result.facts


def test_a_second_client_in_one_turn_does_not_keep_the_first_clients_decision(context, catalog):
    other = next(s.campaign_id for s in catalog.scenarios.values() if s.campaign_id != STARBUCKS)
    ctx = context(campaign_id=STARBUCKS)
    run(ctx, "check_guardrail", case_id="case_01", limit_pct=5)
    ctx.established_cases.add("case_01")
    run(ctx, "check_guardrail", case_id="case_01", limit_pct=5)
    run(ctx, "get_campaign", campaign_id=other)
    assert ctx.used["campaign_id"] == other
    assert not {"case_id", "secondary_limit_pct", "region", "as_of"} & set(ctx.used)


def test_a_plan_is_compared_only_with_a_plan_of_the_same_client(context, catalog):
    other = next(s for s in catalog.scenarios.values() if s.campaign_id != STARBUCKS)
    old = PlanSnapshot(case_id=other.scenario_id, budget_cents=123400, held_cents=123400, allocations=(),
                       as_of=other.as_of)
    ctx = planning(context, "case_01", plans=(old,))
    run(ctx, "plan_budget", case_id="case_01", budget_cents=4000)
    result = run(ctx, "compare_turns")
    assert "$1,234" not in [f.display for f in result.facts]
    assert any("recorded" in note for note in result.notes)


def test_pooled_runs_without_a_settled_result_are_not_counted_as_zero(context):
    result = run(context(), "get_performance", campaign_id="campaign_13", delivery_ids=["delivery_1963"],
                 pool_across_cases=True)
    assert value(result, "Outcomes").value is None and value(result, "Runs counted").value == 0
    assert value(result, "Outcomes").status != "confirmed"


def test_pooled_history_by_decision_gives_each_decision_all_its_own_runs(context):
    result = run(context(), "get_performance", campaign_id="campaign_01", pool_across_cases=True, group_by=["case"])
    runs = {r["group"]: r["runs"] for r in result.rows}
    assert runs.get("case_409") == 3


def test_an_ad_with_no_completed_test_can_still_be_asked_about_by_decision(context):
    result = run(context(), "get_performance", campaign_id="campaign_04", ad_ids=["ad_18"])
    assert result.error == "ambiguous"
    assert [o for o in result.options if "case_id" in o["resolves"]]
    assert [o for o in result.options if o["resolves"].get("pool_across_cases")]


def test_an_ad_card_of_one_decision_counts_only_that_decision(context):
    ctx = context(campaign_id=STARBUCKS)
    run(ctx, "list_ads", campaign_id=STARBUCKS, case_id="case_01")
    assert {(a.ad_id, a.deliveries, a.scenarios) for a in ctx.ads} == {("ad_12", 2, 1), ("ad_13", 2, 1)}


def test_a_copy_of_a_run_in_another_snapshot_is_counted_once(catalog):
    [ad] = catalog.inventory("campaign_01", ad_ids=("ad_01",))
    assert ad.deliveries == 23


def test_video_segments_of_an_ad_stop_at_the_conversations_date(context):
    ctx = context(as_of="2026-01-01", **CUT)
    assert not run(ctx, "get_video_segments", ad_id="ad_13").facts


def test_two_runs_of_one_video_are_told_apart(context):
    result = run(context(), "get_video_segments", ad_id="ad_107")
    labels = [f.label for f in result.facts if f.group == "segment"]
    assert len(labels) == len(set(labels))


def test_two_plans_in_one_turn_are_not_drawn_as_one(context):
    ctx = planning(context, "case_01")
    run(ctx, "plan_budget", case_id="case_01")
    run(ctx, "plan_budget", case_id="case_01", budget_cents=4000)
    drawn = visuals.build(None, ctx.ledger)
    assert sum(bar.value for bar in drawn.bars) == 4000


def test_a_negative_amount_is_written_with_its_sign_first():
    assert money(-150) == "-$1.50" and money(-200) == "-$2"


def test_a_date_range_of_decisions_is_only_taken_as_year_month_day(context):
    result = run(context(), "find_cases", campaign_id=STARBUCKS, as_of_to="June 4")
    assert "YYYY-MM-DD" in result.error


@pytest.mark.parametrize("typed", ("Dallas-Fort Worth", "dallas fort worth", "Dallas\u2013Fort Worth"))
def test_a_place_typed_without_the_long_dash_finds_the_same_test(context, typed):
    result = run(context(), "get_ab_tests", campaign_id="campaign_06", region=typed, case_id="case_317")
    assert {row["comparison_id"] for row in result.rows} == {"ab-test_317"}


def test_a_budget_limited_to_a_typed_place_is_still_placed_there(context):
    ctx = planning(context, "case_01", regions_only=())
    run(ctx, "plan_budget", case_id="case_01", regions_only=["boston "])
    assert ctx.used["regions_only"] == ("Boston",)


def test_a_place_no_decision_has_is_an_error_and_not_an_empty_result(context):
    result = run(context(), "get_ab_tests", campaign_id="campaign_06", region="Gotham")
    assert result.error and "Gotham" not in result.error and "Dallas\u2013Fort Worth" in result.error


def test_a_place_typed_without_its_accent_is_still_that_place(context, catalog):
    owner = next(s.campaign_id for s in catalog.scenarios.values() for p in s.scopes if p.region == "S\u00e3o Paulo")
    result = run(context(), "list_placements", campaign_id=owner, region="Sao Paulo")
    assert not result.error and result.rows


def test_a_platform_the_data_does_not_name_that_way_is_not_read_as_having_no_placements(context):
    result = run(context(), "list_placements", campaign_id=STARBUCKS, platform="google")
    assert result.error and "Google Ads" in result.error


def test_a_what_if_evidence_date_is_not_called_the_date_of_the_decision(context):
    result = run(context(case_id="case_01", campaign_id=STARBUCKS), "get_performance", campaign_id=STARBUCKS,
                 case_id="case_01", region="Boston", as_of="2026-06-04")
    assert "decision dated June 5, 2026" in result.notes[0] and "up to June 4, 2026" in result.notes[0]


def test_the_ad_still_waiting_for_its_result_is_named_by_code(context):
    result = run(context(case_id="case_04", campaign_id=STARBUCKS), "get_performance", campaign_id=STARBUCKS,
                 case_id="case_04", region="Seattle")
    assert value(result, "still pending", "cannot be booked").display == "Video ad_15 in Seattle (scope_69)"


def test_the_decision_the_conversation_holds_says_which_test_is_meant(context):
    """Four tests ran in Dallas. With one decision already held there is nothing to ask the user about."""
    result = run(context(campaign_id="campaign_06", case_id="case_317"), "get_ab_tests", campaign_id="campaign_06",
                 region="Dallas-Fort Worth")

    assert not result.options and not any("ask_user" in note for note in result.notes)
    assert any("case_317" in note and "ab-test_317" in note for note in result.notes)
    assert {"ab-test_317", "ab-test_294"} <= {row["comparison_id"] for row in result.rows}  # the rest stay in view
