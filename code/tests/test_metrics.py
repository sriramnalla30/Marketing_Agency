"""Phase 2: the metric engine. Facts about the real data, then hand-built dossiers for each rule."""
import json

import pytest

from campaign_agent import config
from campaign_agent.data.dossier import build_dossier
from campaign_agent.data.store import read_csv
from campaign_agent.metrics.engine import compute
from campaign_agent.metrics.limits import limit_rows
from campaign_agent.metrics.projection import capacity_spend_cap_usd, projected_net_usd, projected_outcomes
from campaign_agent.metrics.snapshots import authority_tier, choose
from campaign_agent.metrics.types import Overrides

approx = pytest.approx
SAMPLES = {r["case_id"]: json.loads(r["decision_metrics_json"])
           for r in read_csv(config.resolve_paths().dataset_dir / "sample_output.csv")[1]}
assert sum(map(len, SAMPLES.values())) == 270  # the regression below must not run on a truncated file
SIGNED, DASHBOARD = "Signed seven-day reconciliation.", "Operational dashboard export. Rolling 14-day."
NET = {"objective": "net_value", "outcome_value_usd": 20.0, "incentive_cost_usd": 3.0}
MAX = {"objective": "max_confirmed_outcomes"}


def computed(store, case_id):
    return compute(build_dossier(store, case_id))


def outcome(number, count, reported_on="2026-01-10", definition=None):
    return {"report_id": f"outcome-report_{number}", "count": count, "reported_on": reported_on, "settles_on": None,
            "measurement_definition": definition}


def rate(number, numerator=5, denominator=100, reported_on="2026-01-12", settles_on=None):
    return {"report_id": f"secondary-report_{number}", "numerator": numerator, "denominator": denominator,
            "window_days": 7, "reported_on": reported_on, "settles_on": settles_on}


def delivery(number=1, ad="ad_1", scope="scope_1", spend=100.0, counts=None, rates=None, segments=()):
    """`counts` and `rates` are snapshot histories, oldest first; an empty one means no report exists."""
    counts = [outcome(number, 10)] if counts is None else counts
    rates = [rate(number)] if rates is None else rates
    return {"delivery_id": f"delivery_{number}", "ad_id": ad, "scope_id": scope, "delivery_date": "2026-01-01",
            "spend_usd": spend, "impressions": 1000, "clicks": 10, "interactions": 20, "video_starts": None,
            "video_segments": list(segments),
            "outcomes": {"purchase": {"latest": counts[-1], "history": counts}} if counts else {},
            "secondaries": {"uninstall_rate": {"latest": rates[-1], "history": rates}} if rates else {}}


def limit(number, max_spend=None, capacity=None, effective_on="2026-01-05"):
    return {"limit_id": f"ad-limit_{number}", "scope_id": "scope_1", "ad_id": "ad_1", "max_spend_usd": max_spend,
            "remaining_capacity": capacity, "effective_on": effective_on, "reported_on": "2026-01-05", "reason": "r"}


def scope(number=1, cap=150.0, eligible=1):
    return {"scope_id": f"scope_{number}", "case_id": "case_x", "country": "US", "region": "Seattle",
            "audience": "adults", "platform": "Facebook", "channel": "feed", "device": "mobile", "os": "iOS",
            "language": None, "age_band": "18+", "eligible": eligible, "max_spend_usd": cap}


def dossier(*deliveries, scopes=(), limits=(), upcoming=(), tests=(), referenced=(), peers=(), **request):
    """A minimal dossier. ad_9 is a peer ad; ad_1 to ad_3 are the client's."""
    ads = [{"ad_id": f"ad_{n}", "campaign_id": "campaign_x", "ad_source": "peer" if n == 9 else "campaign",
            "brand": "B", "ad_copy": "c", "cta": "Go", "media_type": None, "media_paths": [], "media_path": None}
           for n in (1, 2, 3, 9)]
    request = {"case_id": "case_x", "campaign_id": "campaign_x", "question": "q", "as_of": "2026-01-20",
               "decision_deadline": "2026-01-22", "budget_usd": 200.0, "objective": "cost_per_outcome",
               "success_event": "purchase", "outcome_value_usd": None, "incentive_cost_usd": None,
               "secondary_metric": "uninstall_rate", "secondary_operator": "<=", "secondary_limit_pct": 10.0, **request}

    def in_scope(d):
        return scope(int(d["scope_id"].split("_")[1]))

    own_scopes = {d["scope_id"]: in_scope(d) for d in deliveries}
    in_force = [{"scope_id": "scope_1", "ad_id": "ad_1", "current": limits[-1], "history": list(limits)}
                ] if limits else []
    brief = {"campaign_id": "campaign_x", "title": "t", "text": ""}
    return {"case_id": "case_x", "as_of": request["as_of"], "request": request, "brief": brief,
            "scopes": list(scopes) or list(own_scopes.values()), "ads": ads, "deliveries": list(deliveries),
            "ad_limits": in_force, "upcoming_limits": list(upcoming), "ab_tests": list(tests), "audit": {},
            "referenced_ids": {"deliveries": [d["delivery_id"] for d in referenced], "ads": []},
            "referenced": {"deliveries": [{**d, "scope": in_scope(d)} for d in referenced], "ads": []},
            "peer": {"ads": ads[-1:], "deliveries": [{**d, "scope": in_scope(d)} for d in peers]}}


def first(*deliveries, **kwargs):
    return compute(dossier(*deliveries, **kwargs)).candidate("ad_1", "scope_1")


@pytest.mark.parametrize("definition, tier", [
    (SIGNED, "A"), ("Final count after pending items.", "A"), ("Reconciled count.", "A"), ("Audited total.", "A"),
    ("Dashboard placeholder. The signed qualifying outcome report controls.", "C"), ("Rolling export.", "C"),
    ("Review still open.", "C"), ("Planning attribution.", "C"), ("Provisional count.", "C"),
    ("The day is a partial export.", "C"), ("Data is incomplete.", "C"), ("Migration pending.", "C"),
    ("Awaiting sign-off.", "C"), ("Preliminary count.", "C"), ("An estimate.", "C"),
    (None, "B"), ("", "B"), ("A first order within 48 hours of the install.", "B")])
def test_authority_tier(definition, tier):
    assert authority_tier(definition) == tier


def test_choose_ranks_authority_then_date_then_report_number():
    signed, dashboard = outcome(1, 23, "2026-01-08", SIGNED), outcome(2, 27, "2026-01-09", DASHBOARD)
    picked = choose([dashboard, signed])
    assert (picked.chosen, picked.rejected, picked.tier, picked.conflict) == (signed, (dashboard,), "A", True)
    still_open = outcome(3, None, "2026-01-05", "Review still open.")
    final = choose([still_open, outcome(4, 8, "2026-01-09", "Final outcomes after reconciliation.")])
    assert (final.chosen["count"], final.conflict) == (8, False)
    assert choose([outcome(5, 1, "2026-01-01"), outcome(6, 2, "2026-01-09", DASHBOARD)]).chosen["count"] == 1  # B > C
    assert choose([outcome(10, 1), outcome(9, 2)]).chosen["report_id"] == "outcome-report_10"  # not text order
    assert choose([outcome(12, 1, "2026-01-01"), outcome(2, 2)]).chosen["report_id"] == "outcome-report_2"
    latest = choose([rate(1, reported_on="2026-01-09"), rate(2)])  # secondary rows carry no definition
    assert (latest.chosen["report_id"], latest.tier, latest.conflict) == ("secondary-report_2", "B", False)


def test_projection_rounds_down():
    assert projected_outcomes(100.0, 12, 72.0) == 16
    assert projected_outcomes(111.83, 11, 111.83) == 11  # float noise must not lose an outcome
    assert [projected_outcomes(100.0, n, s) for n, s in ((None, 72.0), (12, None), (12, 0.0))] == [None] * 3
    assert (projected_net_usd(19, 26.0, 0.0, 58.0), projected_net_usd(160, 9.2, 0.55, 1024.2)) == (436.0, 359.8)
    assert capacity_spend_cap_usd(10, 72.0, 7) == 102.85  # 102.857.. rounds down
    assert capacity_spend_cap_usd(11, 111.83, 11) == 111.83  # an exact cap keeps its last cent
    assert [capacity_spend_cap_usd(0, 72.0, n) for n in (8, 0, None)] == [0.0] * 3
    assert [capacity_spend_cap_usd(c, 72.0, n) for c, n in ((None, 8), (12, 0), (12, None))] == [None] * 3


@pytest.mark.parametrize("case_id", SAMPLES)
def test_sample_metrics_are_reproduced(store, case_id):
    bundle = computed(store, case_id)
    pairs = [(e["ad_variant_id"], e["scope"]["scope_id"]) for e in SAMPLES[case_id]]
    assert sorted((c.ad_id, c.scope_id) for c in bundle.reportable()) == sorted(pairs)
    for pair, entry in zip(pairs, SAMPLES[case_id]):
        result = bundle.candidate(*pair).result
        for block, extra in (("primary", ()), ("secondary", ("meets_limit",))):
            keys = ("name", "value", "unit", "status", *extra)
            assert {k: getattr(getattr(result, block), k) for k in keys} == {k: entry[block][k] for k in keys}, pair
        assert result.spend_usd == approx(entry.get("spend_usd", result.spend_usd))
        assert result.outcomes == entry.get("qualifying_outcomes", result.outcomes)


def test_authority_differs_from_latest_in_only_two_cases(store):
    differs, conflicts = {}, set()
    for case_id in store.case_ids("all"):
        data = build_dossier(store, case_id)
        event = data["request"]["success_event"]
        latest = {d["delivery_id"]: d["outcomes"].get(event, {}).get("latest", {}).get("count")
                  for d in data["deliveries"]}
        for candidate in compute(data).candidates:
            counts = [latest[i] for i in candidate.result.delivery_ids]
            newest = None if None in counts else sum(counts)
            if candidate.result.outcomes != newest:
                differs[case_id] = (candidate.result.outcomes, newest)
            if candidate.result.snapshot_conflict:
                conflicts.add(case_id)
    assert differs == {"case_164": (23, 27), "case_323": (13, 27)} and conflicts == set(differs)


def test_caps_on_real_cases(store):
    c = computed(store, "case_01").candidate("ad_12", "scope_110")
    assert (c.max_fundable_usd, c.capacity_spend_cap_usd, c.ad_limit["limit_id"]) == (55.0, 108.0, "ad-limit_01")
    assert (c.blocked_reasons, c.scope_cap_usd, c.result.spend_usd, c.result.outcomes) == ((), 70.0, 72.0, 8)
    assert c.per_dollar["outcomes_per_usd"] == approx(8 / 72, abs=0.005)
    assert c.per_dollar["net_value_per_usd"] is None  # no outcome value is known
    assert list(c.result.delivery_ids) == ["delivery_02"]
    assert "outcome-report_04" in c.result.outcome_report_ids
    assert "secondary-report_02" in c.result.secondary_report_ids
    eight = computed(store, "case_08")
    capped = [c for c in eight.candidates if c.scope_id == "scope_24"]  # eligible, but its cap is $0
    assert len(capped) == 5 and all(c.eligible and c.max_fundable_usd == 0 for c in capped)
    assert all("zero_scope_cap" in c.blocked_reasons for c in capped)
    closed = [c for c in eight.candidates if c.scope_id in ("scope_05", "scope_51")]
    assert len(closed) == 10 and not any(c.eligible or c.max_fundable_usd for c in closed)
    assert {c.scope_id for c in eight.reportable()} == {"scope_24", "scope_119"}


def test_case_34_segments_and_zero_budget(store):
    bundle = computed(store, "case_34")
    rows = {s.segment_report_id: s for s in bundle.segments}
    later, opening = rows["video-segment_473"], rows["video-segment_443"]
    assert (later.delivery_id, later.ad_id, later.scope_id) == ("delivery_520", "ad_13", "scope_125")
    assert (later.start_ms, later.end_ms, later.starts, later.ends, later.cta_clicks) == (4000, 7800, 549, 301, 29)
    assert (later.cta_per_100_starts, later.timestamp) == (5.28, "00:04–00:07.8")
    assert later.retention == approx(301 / 549, abs=0.005)
    assert (opening.cta_per_100_starts, opening.timestamp) == (0.71, "00:00–00:03")
    assert bundle.candidates and all(c.max_fundable_usd == 0 for c in bundle.candidates)


def test_limit_rows_lists_every_visible_row_with_its_state(store):
    data = build_dossier(store, "case_62")
    rows = limit_rows(data)
    assert {s: {r["limit_id"]: r["state"] for r in rows[s]} for s in ("scope_674", "scope_675")} == {
        "scope_674": {"ad-limit_137": "superseded", "ad-limit_138": "in_force", "ad-limit_139": "upcoming"},
        "scope_675": {"ad-limit_140": "in_force"}}
    assert compute(data).limit_rows == rows
    rows["scope_674"][0]["max_spend_usd"] = -1  # copies: the dossier must not change
    originals = [r for group in data["ad_limits"] for r in group["history"]] + data["upcoming_limits"]
    assert all("state" not in r and r["max_spend_usd"] != -1 for r in originals)


@pytest.mark.parametrize("counts, fields, expected", [
    ([outcome(1, 8)], {}, (12.5, "USD", "confirmed")), ([outcome(1, 0)], {}, (None, "USD", "unavailable")),
    ([outcome(1, None)], {}, (None, "USD", "pending")), ([], {}, (None, "USD", "unavailable")),
    ([outcome(1, 8)], NET, (36.0, "USD", "confirmed")), ([outcome(1, 0)], NET, (-100.0, "USD", "confirmed")),
    ([outcome(1, 8)], {**NET, "incentive_cost_usd": None}, (60.0, "USD", "confirmed")),
    ([outcome(1, 8)], {**NET, "outcome_value_usd": None}, (None, "USD", "unavailable")),
    ([outcome(1, 0)], MAX, (0, "count", "confirmed"))])
def test_primary_value_and_status(counts, fields, expected):
    primary = first(delivery(counts=counts), **fields).result.primary
    assert (primary.value, primary.unit, primary.status) == expected
    assert primary.name == fields.get("objective", "cost_per_outcome")


@pytest.mark.parametrize("counts, other, status", [
    (None, [outcome(2, None)], "pending"), (None, [], "unavailable"), ([outcome(1, None)], [], "unavailable")])
def test_one_unreported_delivery_blocks_the_sum(counts, other, status):
    result = first(delivery(1, counts=counts), delivery(2, counts=other)).result
    assert (result.outcomes, result.primary.value, result.primary.status) == (None, None, status)


@pytest.mark.parametrize("rates, value, status, meets", [
    ([rate(1, 3, 25)], 12.0, "confirmed", False),
    ([rate(1, 50, reported_on="2026-01-09"), rate(2)], 5.0, "confirmed", True),  # the newest wins
    ([], None, "unavailable", None), ([rate(1, 0, 0)], None, "unavailable", None),
    ([rate(1, None)], None, "pending", None), ([rate(1, None, reported_on="2026-01-07")], None, "pending", None),
    ([rate(1, reported_on="2026-01-07")], 5.0, "partial_window", True),  # the window ends 2026-01-08
    ([rate(1, reported_on="2026-01-08")], 5.0, "confirmed", True),
    ([rate(1, 10004, 100000)], 10.0, "confirmed", True)])  # judged on the rounded rate
def test_secondary_value_status_and_verdict(rates, value, status, meets):
    secondary = first(delivery(rates=rates)).result.secondary
    assert (secondary.value, secondary.status, secondary.meets_limit) == (value, status, meets)


def test_secondary_pools_counts_and_keeps_the_rule_and_settle_date():
    pair = (delivery(1, rates=[rate(1, 3, 25)]), delivery(2, rates=[rate(2, 1, 75)]))
    s = first(*pair, secondary_operator=">=").result.secondary
    assert (s.name, s.unit, s.value, s.numerator, s.denominator) == ("uninstall_rate", "percent", 4.0, 4, 100)
    assert (s.operator, s.limit, s.meets_limit) == (">=", 10.0, False)
    assert first(delivery(rates=[rate(1, None, settles_on="2026-01-30")])).result.secondary.settles_on == "2026-01-30"


@pytest.mark.parametrize("counts, expected", [
    ([outcome(1, 10, "2026-01-08", SIGNED), outcome(2, 27, "2026-01-09", DASHBOARD)], (10, True, False)),
    ([outcome(1, 27, definition=DASHBOARD)], (27, False, True)),
    ([outcome(1, None, definition=DASHBOARD)], (None, False, False))])
def test_conflict_and_provisional_flags(counts, expected):
    result = first(delivery(counts=counts)).result
    assert (result.outcomes, result.snapshot_conflict, result.provisional) == expected


@pytest.mark.parametrize("value, other", [(None, (None, "unavailable", None)), (15.0, (30.0, "confirmed", 15.0))])
def test_outcome_value_override_is_per_ad(value, other):
    data = dossier(delivery(1), delivery(2, "ad_2"), **{**NET, "outcome_value_usd": value, "incentive_cost_usd": 2.0})
    bundle = compute(data, Overrides(outcome_value_usd={"ad_1": 20.0}))
    one, two = (bundle.candidate(ad, "scope_1") for ad in ("ad_1", "ad_2"))
    assert (one.result.primary.value, one.result.value_usd) == (80.0, 20.0)
    assert one.per_dollar["net_value_per_usd"] == approx(0.8)
    assert (two.result.primary.value, two.result.primary.status, two.result.value_usd) == other


@pytest.mark.parametrize("kwargs, snapshots, reasons, fundable", [
    ({}, {}, set(), 150.0), ({"budget_usd": 30.0}, {}, set(), 30.0),
    ({"scopes": [scope(eligible=0)]}, {}, {"ineligible_scope"}, 0),
    ({"scopes": [scope(cap=0.0)]}, {}, {"zero_scope_cap"}, 0), ({"scopes": [scope(cap=None)]}, {}, set(), 200.0),
    ({"limits": [limit(1, max_spend=10.0), limit(2, max_spend=40.0)]}, {}, set(), 40.0),  # 10 is superseded
    ({"limits": [limit(1, max_spend=0.0)]}, {}, {"zero_ad_limit"}, 0),
    ({"upcoming": [limit(2, max_spend=0.0, effective_on="2026-02-01")]}, {}, set(), 150.0),  # not enforced
    ({"limits": [limit(1, capacity=0)]}, {}, {"zero_capacity"}, 150.0),
    ({}, {"counts": []}, {"primary_unavailable"}, 150.0),
    ({}, {"counts": [outcome(1, None)]}, {"primary_pending"}, 150.0),
    ({}, {"rates": []}, {"secondary_unavailable"}, 150.0),
    ({}, {"rates": [rate(1, None)]}, {"secondary_pending"}, 150.0),
    ({}, {"rates": [rate(1, 50)]}, {"secondary_fails"}, 150.0)])
def test_caps_and_blocked_reasons(kwargs, snapshots, reasons, fundable):
    c = first(delivery(**snapshots), **kwargs)
    assert (set(c.blocked_reasons), c.max_fundable_usd) == (reasons, fundable)
    assert c.eligible is ("ineligible_scope" not in reasons)
    assert (c.ad_limit is None) is ("limits" not in kwargs)
    assert c.capacity_spend_cap_usd == (0.0 if "zero_capacity" in reasons else None)


def test_only_client_pairs_inside_case_scopes_are_candidates():
    bundle = compute(dossier(delivery(1), delivery(2, "ad_9"), referenced=[delivery(3, "ad_2", "scope_7")],
                             peers=[delivery(4, "ad_9", "scope_8")]))
    assert [(c.ad_id, c.scope_id) for c in bundle.candidates] == [("ad_1", "scope_1")]
    assert bundle.candidate("ad_9", "scope_1") is None and bundle.candidate("ad_2", "scope_7") is None
    assert isinstance(bundle.peers, tuple) and bundle.peers and all(isinstance(p, dict) for p in bundle.peers)


@pytest.mark.parametrize("fields", [{}, MAX, NET], ids=["cost", "count", "net"])
def test_reportable_orders_by_scope_number_then_best_first(fields):
    bundle = compute(dossier(
        delivery(1, "ad_1", "scope_10"), delivery(2, "ad_1", "scope_9", counts=[outcome(2, 5)]),
        delivery(3, "ad_2", "scope_9"), delivery(4, "ad_3", "scope_9", counts=[outcome(4, None)]),
        delivery(5, "ad_2", "scope_11"), scopes=[scope(9), scope(10), scope(11, eligible=0)], **fields))
    assert [(c.scope_id, c.ad_id) for c in bundle.reportable()] == [
        ("scope_9", "ad_2"), ("scope_9", "ad_1"), ("scope_9", "ad_3"), ("scope_10", "ad_1")]


def arms_of(*deliveries, numbers=((1,), (2, 3)), **kwargs):
    rows = [{"arm_id": f"arm_0{i}", "delivery_id": f"delivery_{n}", "assignment_method": "random",
             "changed_element": f"change {i}", "held_fixed": "copy"} for i, ids in enumerate(numbers, 1) for n in ids]
    test = {"comparison_id": "ab-test_01", "reported_on": "2026-01-15", "arms": rows}
    return {a.arm_ref: a for a in compute(dossier(*deliveries, tests=[test], **kwargs)).arms}


def test_arm_with_several_deliveries_is_pooled():
    arms = arms_of(delivery(1), delivery(2, "ad_2"),
                   delivery(3, "ad_2", spend=50.0, counts=[outcome(3, 15)], rates=[rate(3, 1)]))
    arm, r = arms["ab-test_01/arm_02"], arms["ab-test_01/arm_02"].result
    assert (arm.comparison_id, arm.arm_id, arm.pooled, arm.pooling_blocked_reason) == (
        "ab-test_01", "arm_02", True, None)
    assert (arm.changed_element, arm.held_fixed, arm.assignment_method) == ("change 2", "copy", "random")
    assert sorted(arm.delivery_ids) == ["delivery_2", "delivery_3"]
    assert (r.spend_usd, r.outcomes, r.primary.value, r.secondary.value) == (150.0, 25, 6.0, 3.0)
    assert arms["ab-test_01/arm_01"].pooled is False


@pytest.mark.parametrize("third, reason", [
    ({"scope": "scope_2"}, "different_scopes"),
    ({"counts": [outcome(3, 10, definition=SIGNED)]}, "different_snapshot_tiers")])
def test_arm_pooling_refused(third, reason):
    arm = arms_of(delivery(1), delivery(2, "ad_2"), delivery(3, "ad_2", **third))["ab-test_01/arm_02"]
    assert (arm.result, arm.pooled, arm.pooling_blocked_reason) == (None, False, reason)
    assert sorted((list(p.delivery_ids), p.spend_usd, p.outcomes) for p in arm.parts) == [
        (["delivery_2"], 100.0, 10), (["delivery_3"], 100.0, 10)]


@pytest.mark.parametrize("places", [("peers",), ("referenced",), ("peers", "referenced")])
def test_arm_delivery_outside_the_case_is_found_and_counted_once(places):
    other = delivery(2, "ad_2", "scope_7")
    kwargs = {place: [delivery(1), other] if place == "peers" else [other] for place in places}
    arms = arms_of(delivery(1), numbers=((1,), (2,)), **kwargs)
    for number, arm in enumerate((arms["ab-test_01/arm_01"], arms["ab-test_01/arm_02"]), 1):
        assert list(arm.delivery_ids) == [f"delivery_{number}"]
        assert (arm.result.spend_usd, arm.result.outcomes) == (100.0, 10)


def test_segment_with_no_starts_past_one_minute():
    segment = {"segment_report_id": "video-segment_1", "delivery_id": "delivery_1", "segment_start_ms": 65000,
               "segment_end_ms": 70500, "playbacks_at_start": 0, "playbacks_at_end": 0, "cta_clicks": 0}
    row = compute(dossier(delivery(segments=[segment]))).segments[0]
    assert (row.cta_per_100_starts, row.timestamp) == (None, "01:05–01:10.5")


def test_arm_details_that_differ_between_its_rows_are_all_kept():
    rows = [{"arm_id": arm, "delivery_id": f"delivery_{n}", "assignment_method": method,
             "changed_element": f"change {int(arm[-1])}", "held_fixed": "copy"}
            for arm, n, method in (("arm_01", 1, "random"), ("arm_02", 2, "random"),
                                   ("arm_02", 3, "Refill delivery, not randomised."))]
    test = {"comparison_id": "ab-test_01", "reported_on": "2026-01-15", "arms": rows}
    bundle = compute(dossier(delivery(1), delivery(2, "ad_2"), delivery(3, "ad_2"), tests=[test]))
    arm = {a.arm_ref: a for a in bundle.arms}["ab-test_01/arm_02"]
    assert arm.assignment_method == "random; Refill delivery, not randomised."
    assert arm.changed_element == "change 2"


@pytest.mark.parametrize("field, value", [("objective", "max_reach"), ("secondary_operator", "<")])
def test_an_unknown_rule_is_refused_not_guessed(field, value):
    with pytest.raises(ValueError, match=field):
        compute(dossier(delivery(1), **{field: value}))


def test_a_disagreement_on_the_same_day_is_flagged():
    assert choose([outcome(1, 9, "2026-01-09"), outcome(2, 12, "2026-01-09")]).conflict is True
