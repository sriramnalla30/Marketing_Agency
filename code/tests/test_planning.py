"""Phase 4: constraints, the greedy draft, guards and row assembly."""
import json
import math

import pytest

from campaign_agent.data.dossier import build_dossier
from campaign_agent.data.store import read_csv
from campaign_agent.metrics.engine import compute
from campaign_agent.metrics.types import Overrides
from campaign_agent.output.assemble import build_row, decision_metrics
from campaign_agent.output.writer import write_output
from campaign_agent.planning.constrain import constrain
from campaign_agent.planning.draft import fill
from campaign_agent.planning.guards import check
from campaign_agent.planning.spec import Spec
from campaign_agent.planning.terms import Term
from evaluation.contract import HEADER
from evaluation.main import evaluate
from tests.test_metrics import delivery, dossier, first, limit, outcome, rate, scope

A, B, C = ("ad_1", "scope_2"), ("ad_1", "scope_1"), ("ad_2", "scope_1")  # cost per outcome 4, 5, 10
FAILS, PENDING, INELIGIBLE = ("ad_3", "scope_1"), ("ad_2", "scope_2"), ("ad_1", "scope_3")
NET, MOST = {"objective": "net_value", "outcome_value_usd": 10.0}, {"objective": "max_confirmed_outcomes"}


def term(kind, **fields):
    return Term(kind, "case_x", "q", **fields)


def price(value, ad="ad_1", **fields):
    return term("booking_price", ad_id=ad, value=value, **fields)


def creative(pair):
    return term("creative_condition", ad_id=pair[0], scope_id=pair[1], text="the cup is visible")


def past(number, pair, outcomes=20, spend=100.0, **kwargs):
    kwargs.setdefault("counts", [outcome(number, outcomes)])
    return delivery(number, *pair, spend, **kwargs)


def solve(deliveries, spec=None, terms=(), conditions=None, limits=(), caps=None, overrides=None, **request):
    """(bundle, constraints) of a hand-built case. limits: {pair: (max_spend, capacity)}; scope_3 is ineligible."""
    ids = dict.fromkeys(d["scope_id"] for d in deliveries)
    scopes = [scope(int(i[6:]), (caps or {}).get(i, 150.0), int(i != "scope_3")) for i in ids]
    case = dossier(*deliveries, scopes=scopes, **request)
    case["ad_limits"] = []
    for number, ((ad, scope_id), (spend, capacity)) in enumerate(dict(limits).items(), 1):
        current = {**limit(number, spend, capacity), "ad_id": ad, "scope_id": scope_id}
        case["ad_limits"].append({"ad_id": ad, "scope_id": scope_id, "current": current, "history": [current]})
    bundle = compute(case, overrides)
    return bundle, constrain(bundle, case["request"], spec or Spec(), list(terms), conditions)


BASE = [past(1, B), past(2, C, 10), past(3, A, 25)]
LIMITS, CAPS = {B: (55.0, None)}, {"scope_1": 90.0, "scope_2": 60.0}
ALL = [(A, 60), (B, 55), (C, 35)]
TWO = [past(1, B), past(2, C, 12, 40.0)]  # ad_1: 20 outcomes for $100; ad_2: 12 for $40


def base(spec=None, terms=(), **kwargs):
    return solve(BASE, spec, terms, **{"limits": LIMITS, "caps": CAPS, **kwargs})[1]


def funded(allocations):
    return [((a["ad_variant_id"], a["scope"]["scope_id"]), a["allocation_usd"]) for a in allocations]


def allocations(*items):
    return [{"ad_variant_id": ad, "scope": {"scope_id": sid}, "allocation_usd": usd} for (ad, sid), usd in items]


def codes(constraints, *items):
    return {v.code for v in check(allocations(*items), constraints)}


def pairs_of(options):
    return [(o.ad_id, o.scope_id) for o in options]


def test_base_constraints_and_allocation_format():
    constraints = base()
    assert (constraints.budget, constraints.rollout_allowed, constraints.max_bookings) == (200, True, None)
    assert constraints.scope_caps == CAPS and constraints.group_caps == ()
    assert pairs_of(constraints.ranked()) == [A, B, C]
    assert (constraints.option(*B).cap_usd, constraints.option(*B).booking_price) == (55, None)
    assert constraints.option("ad_9", "scope_1") is None
    result = fill(constraints)
    assert result == allocations(*ALL) and all(type(a["allocation_usd"]) is int for a in result)
    shared = base(terms=[term("shared_cap", ad_ids=("ad_1", "ad_2"), value=100)])
    assert shared.group_caps == ((frozenset({"ad_1", "ad_2"}), 100),)
    tied = [("ad_1", "scope_10"), ("ad_3", "scope_2"), ("ad_2", "scope_2"), ("ad_1", "scope_2")]  # equal results
    assert pairs_of(solve([past(n, pair) for n, pair in enumerate(tied, 1)])[1].ranked()) == tied[::-1]


@pytest.mark.parametrize("spec, terms, expected, blocked", [
    ({"max_bookings": 2}, [], ALL[:2], {}),
    *(({"max_bookings": s}, [term("max_bookings", count=t)], ALL[:1], {}) for s, t in ((2, 1), (1, 3))),
    ({}, [term("shared_cap", ad_ids=("ad_1", "ad_2"), value=100)], [(A, 60), (B, 40)], {}),
    ({"rollout_allowed": False}, [], [], {A: "rollout_not_allowed"}),
    ({}, [term("no_rollout")], [], {A: "rollout_not_allowed"}),
    ({"scope_include": ("scope_1",)}, [], [(B, 55), (C, 35)], {A: "filtered_out"}),
    ({"scope_exclude": ("scope_1",)}, [], [(A, 60)], {B: "filtered_out"}),
    ({"ad_include": ("ad_2",)}, [], [(C, 90)], {B: "filtered_out"}),
    ({"ad_exclude": ("ad_1",)}, [], [(C, 90)], {A: "filtered_out"}),
    ({"min_confirmed_outcomes": 21}, [], [(A, 60)], {B: "below_min_outcomes"}),
    ({}, [term("min_confirmed_outcomes", count=20)], [(A, 60), (B, 55)], {C: "below_min_outcomes"}),  # 20 meets 20
    ({}, [price(50)], [(A, 50), (B, 50), (C, 40)], {}),  # no scope_id: every scope of the ad
    ({}, [price(40, scope_id="scope_1")], [(A, 60), (B, 40), (C, 50)], {}),
    ({}, [price(56, scope_id="scope_1")], [(A, 60), (C, 90)], {B: "booking_does_not_fit"}),  # ad limit is $55
])
def test_fill_applies_each_rule(spec, terms, expected, blocked):
    constraints = base(Spec(**spec), terms)
    result = fill(constraints)
    assert funded(result) == expected and check(result, constraints) == []
    assert all(constraints.option(*pair).blocked == (reason,) for pair, reason in blocked.items())


@pytest.mark.parametrize("kwargs, expected", [
    ({"limits": {B: (33.333, None)}}, [(A, 60), (B, 33.33), (C, 56.67)]),  # two decimals
    ({"limits": {B: (None, 8)}}, [(A, 60), (B, 40), (C, 50)]),  # capacity of 8 outcomes at $5 each
    ({"terms": [price(50, scope_id="scope_1")], "budget_usd": 100.0}, [(A, 60), (C, 40)]),  # never in part
    ({"caps": {"scope_1": None, "scope_2": 60.0}}, [(A, 60), (B, 55), (C, 85)]),
    ({"caps": {"scope_1": 0.0, "scope_2": 60.0}}, [(A, 60)]), ({"budget_usd": 0.0}, []),
])
def test_fill_amounts(kwargs, expected):
    assert funded(fill(base(**kwargs))) == expected
    assert fill(solve([])[1]) == []


def test_fill_walks_the_given_order():
    assert funded(fill(base(), [C, B])) == [(C, 90)]  # the scope is then full
    assert funded(fill(base(), [("ad_9", "scope_1"), B])) == [(B, 55)]  # unknown pair
    assert funded(fill(base(Spec(ad_exclude=("ad_1",))), [B, C])) == [(C, 90)]  # blocked pair
    assert fill(base(), []) == []


@pytest.mark.parametrize("request_fields, per_dollar, terms, first", [
    ({}, False, [], "ad_2"), (NET, False, [], "ad_1"), (NET, True, [], "ad_2"),
    (MOST, False, [], "ad_1"), (MOST, True, [], "ad_2"),
    ({}, False, [term("project_from_price"), price(20), price(6, "ad_2")], "ad_1"),  # projected $5 against $6
    (NET, False, [term("project_from_price"), price(20), price(40, "ad_2")], "ad_2"),  # net $20 against $80
    (MOST, False, [term("project_from_price"), price(20), price(40, "ad_2")], "ad_2"),  # 4 against 12
])
def test_ranking_follows_the_objective(request_fields, per_dollar, terms, first):
    _, constraints = solve(TWO, Spec(per_dollar_ranking=per_dollar), terms, **request_fields)
    assert constraints.ranked()[0].ad_id == first


@pytest.mark.parametrize("capacity, blocked", [(10, set()), (9, {"over_capacity", "booking_does_not_fit"})])
def test_booking_forecast_and_capacity(capacity, blocked):
    terms = [term("project_from_price"), price(50)]
    _, constraints = solve([past(1, B)], terms=terms, limits={B: (None, capacity)}, incentive_cost_usd=1.0, **NET)
    option = constraints.option(*B)
    assert (set(option.blocked), option.booking_price) == (blocked, 50)
    assert (option.projected_outcomes, option.projected_net_usd) == (10, 40.0)
    assert bool(check(allocations((B, 50)), constraints)) == bool(blocked)
    cost = solve([past(1, B)], terms=terms)[1].option(*B)
    assert (cost.projected_outcomes, cost.projected_net_usd) == (10, None)  # net is for net_value only


@pytest.mark.parametrize("value", [5.0, 4.0])  # break-even, then a loss
def test_non_positive_net_value_is_never_funded(value):
    _, constraints = solve([past(1, B)], objective="net_value", outcome_value_usd=value)
    assert constraints.option(*B).blocked == ("non_positive_net_value",)
    assert fill(constraints) == [] and codes(constraints, (B, 10)) == {"G16"}


@pytest.mark.parametrize("bound, conditions, blocked", [
    ([B], None, {B: "creative_unverified", C: "creative_unverified"}),  # C takes its scope's condition
    ([B], {B: True}, {C: "creative_unverified"}),
    ([B], {B: True, C: True}, {}),
    ([B], {B: False, C: None}, {B: "creative_failed", C: "creative_unverified"}),
    ([B, C], {C: True}, {B: "creative_unverified"}),
])
def test_creative_conditions(bound, conditions, blocked):
    constraints = base(terms=[creative(p) for p in bound], conditions=conditions)
    expected = {p: (blocked[p],) if p in blocked else () for p in (A, B, C)}
    assert {p: constraints.option(*p).blocked for p in (A, B, C)} == expected
    assert check(fill(constraints), constraints) == []


def guarded(spec=None, terms=()):
    extra = [past(4, FAILS, rates=[rate(4, 12)]), past(5, PENDING, None), past(6, INELIGIBLE)]
    return solve(BASE + extra, spec, terms, limits=LIMITS, caps=CAPS, budget_usd=100.0)[1]


@pytest.mark.parametrize("spec, terms, items, expected", [
    ({}, [], [(A, 60), (B, 40)], set()), ({}, [], [], set()),
    ({}, [], [(A, 60), (B, 55)], {"G1"}),  # $115 of $100
    ({}, [], [(B, 55), (C, 40)], {"G3"}), ({}, [], [(B, 56)], {"G4"}),  # G3: $95 in a $90 scope
    ({}, [], [(("ad_9", "scope_1"), 10)], {"G5"}), ({}, [], [(("ad_77", "scope_1"), 10)], {"G5"}),  # peer, unknown
    ({}, [], [(FAILS, 10)], {"G6"}), ({}, [], [(PENDING, 10)], {"G7"}),
    ({"ad_exclude": ("ad_2",)}, [], [(C, 10)], {"G8"}),
    ({"rollout_allowed": False}, [], [(A, 10)], {"G8"}), ({"min_confirmed_outcomes": 21}, [], [(B, 10)], {"G8"}),
    ({"max_bookings": 1}, [], [(A, 10), (B, 10)], {"G8"}),
    ({}, [term("shared_cap", ad_ids=("ad_1", "ad_2"), value=80)], [(A, 60), (C, 30)], {"G11"}),
    ({}, [price(50)], [(B, 40)], {"G12"}), ({}, [price(50)], [(B, 50.5)], {"G12"}),
    ({}, [creative(B)], [(B, 10)], {"G16"}),
])
def test_guard_codes(spec, terms, items, expected):
    assert codes(guarded(Spec(**spec), terms), *items) == expected


def test_guard_ineligible_scope_violation_fields_and_bad_amounts():
    constraints = guarded()
    assert "G2" in codes(constraints, (INELIGIBLE, 10))
    violation, = check(allocations((B, 56)), constraints)
    assert (violation.code, violation.ad_id, violation.scope_id) == ("G4", *B) and violation.message
    assert all("G1" in codes(constraints, (B, amount)) for amount in (-5, "55", None, math.nan))


@pytest.fixture(scope="module")
def samples(store, dataset_dir):
    """(dossier, bundle, reference row) of every sample case."""
    references = read_csv(dataset_dir / "sample_output.csv")[1]
    assert len(references) == 37
    return [(case, compute(case), r) for r in references for case in [build_dossier(store, r["case_id"])]]


def test_fill_funds_what_the_reference_funds(samples):
    differing, violations = [], {}
    for case, bundle, reference in samples:
        constraints = constrain(bundle, case["request"], Spec(), [])
        result = fill(constraints)
        if dict(funded(result)).keys() != dict(funded(json.loads(reference["allocations_json"]))).keys():
            differing.append(case["case_id"])
        if found := check(result, constraints):
            violations[case["case_id"]] = found
    assert violations == {}
    assert len(samples) - len(differing) >= 34, differing


def test_decision_metrics_match_the_samples(samples):
    for case, bundle, reference in samples:
        entries = decision_metrics(bundle)
        by_pair = {(e["ad_variant_id"], e["scope"]["scope_id"]): e for e in entries}
        wanted = json.loads(reference["decision_metrics_json"])
        assert list(by_pair) == pairs_of(bundle.reportable()) and len(wanted) == len(entries), case["case_id"]
        for want in wanted:
            got = by_pair[(want["ad_variant_id"], want["scope"]["scope_id"])]
            assert "inputs" not in got
            for block, extra in (("primary", ()), ("secondary", ("operator", "limit", "meets_limit"))):
                keys = ("name", "value", "unit", "status", *extra)
                assert {k: got[block][k] for k in keys} == {k: want[block][k] for k in keys}, case["case_id"]
            for key in {"spend_usd", "qualifying_outcomes"} & want.keys():
                assert got.get(key) == pytest.approx(want[key]), case["case_id"]


def test_decision_metrics_omit_unknowns_and_cite_value_sources():
    deliveries = [past(1, B), past(2, C, None, None)]
    bundle, _ = solve(deliveries, overrides=Overrides({"ad_1": 12.5}), objective="net_value")
    known, unknown = sorted(decision_metrics(bundle, {"ad_1": "ad-limit_1"}), key=lambda e: e["ad_variant_id"])
    assert known["inputs"] == {"outcome_value_usd": 12.5, "source_id": "ad-limit_1"}
    assert (known["spend_usd"], known["qualifying_outcomes"]) == (100, 20)
    assert not {"inputs", "spend_usd", "qualifying_outcomes"} & unknown.keys()


@pytest.mark.parametrize("budget, amount, unallocated", [
    (180.0, 165, "15"), (100.0, 33.33, "66.67"), (50.0, 50, "0"), (80.0, None, "80")])
def test_build_row_writes_compact_strings(budget, amount, unallocated):
    items = allocations((B, amount)) if amount else []
    built = build_row("case_x", budget, items, [], [], [], [], "why")
    assert list(built) == HEADER and all(isinstance(v, str) for v in built.values())
    assert built["unallocated_budget_usd"] == unallocated
    assert built["allocations_json"] == json.dumps(items, separators=(",", ":"))


def test_write_output_is_lf_utf8_and_atomic(tmp_path):
    rows = [build_row("case_x", 10.0, [], [], [], [], [], 'Hold “both”, not B — 10% 🎯 "quoted"')]
    path = tmp_path / "output.csv"
    write_output(path, rows)
    raw = path.read_bytes()
    assert raw.startswith(",".join(HEADER).encode() + b"\n") and b"\r" not in raw  # so no BOM either
    assert read_csv(path) == (HEADER, rows)

    def broken():
        yield rows[0]
        raise RuntimeError("stop")

    with pytest.raises(RuntimeError):
        write_output(path, broken())
    assert path.read_bytes() == raw and list(tmp_path.iterdir()) == [path]


def test_case_01_is_reproduced_and_passes_the_evaluator(store, dataset_dir, tmp_path):
    case = build_dossier(store, "case_01")
    bundle = compute(case)
    result = fill(constrain(bundle, case["request"], Spec(), []))
    assert dict(funded(result)) == {("ad_13", "scope_29"): 110, ("ad_12", "scope_110"): 55}
    built = build_row("case_01", case["request"]["budget_usd"], result, decision_metrics(bundle), [], [],
                      [{"source_id": "case_01", "detail": "$180 remaining"}], "Fund the pairs that clear the limit.")
    assert built["unallocated_budget_usd"] == "15"
    path = tmp_path / "output.csv"
    write_output(path, [built])
    requests = [r for r in read_csv(dataset_dir / "sample_marketing_requests.csv")[1] if r["case_id"] == "case_01"]
    assert [f for f in evaluate(store, path, requests, "release") if f.severity == "error"] == []


# ---- a rule stated in one booking note binds that booking only ----------------

NOTE = {"ad_id": "ad_1", "scope_id": "scope_1"}  # pair B


@pytest.mark.parametrize("rule, expected, blocked", [
    (term("no_rollout", **NOTE), [(A, 60), (C, 90)], {B: ("rollout_not_allowed",)}),
    (term("max_bookings", count=1, **NOTE), ALL, {}),
    (term("max_bookings", count=0, **NOTE), [(A, 60), (C, 90)], {B: ("rollout_not_allowed",)}),
    (term("min_confirmed_outcomes", count=99, **NOTE), [(A, 60), (C, 90)], {B: ("below_min_outcomes",)}),
])
def test_a_note_rule_binds_its_own_booking(rule, expected, blocked):
    constraints = base(terms=[rule])
    assert funded(fill(constraints)) == expected
    assert {p: constraints.option(*p).blocked for p in (A, B, C)} == {p: blocked.get(p, ()) for p in (A, B, C)}


def test_an_all_or_nothing_slot_is_not_part_booked():
    _, constraints = solve([past(1, B)], terms=[price(60.0)], budget_usd=50.0)
    assert fill(constraints) == []


def test_a_joint_cap_holds_both_options():
    _, constraints = solve([past(1, B), past(2, C, 10)], caps={"scope_1": 120.0},
                           terms=[term("shared_cap", ad_ids=("ad_1", "ad_2"), value=90)],
                           limits={B: (60.0, None)})
    assert sum(a["allocation_usd"] for a in fill(constraints)) <= 90


def test_a_minimum_met_exactly_passes():
    result = first(delivery(rates=[rate(1, 1, 10)]), secondary_operator=">=").result.secondary
    assert (result.value, result.meets_limit) == (10.0, True)


def test_an_unknown_unit_value_is_unavailable_not_zero():
    _, constraints = solve([past(1, B)], objective="net_value", outcome_value_usd=None)
    option = constraints.option(*B)
    assert option.projected_net_usd is None
    assert fill(constraints) == []
