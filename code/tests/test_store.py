"""EvidenceStore: the one gateway to the dataset, safe at any as_of."""
import inspect
import re

import pytest

from campaign_agent.data.store import EvidenceStore, read_csv

ROW_COUNTS = {
    "case_scopes": 1239,
    "delivery_report": 2155,
    "outcome_reports": 4571,
    "secondary_reports": 2193,
    "ad_limits": 792,
    "ads": 221,
    "ab_tests": 210,
    "video_segment_metrics": 594,
}
UNINSTALL = "seven_day_uninstall_rate"


def num(source_id):
    return int(re.search(r"\d+$", source_id).group())


def test_loads_all_tables(store):
    assert store.row_counts() == ROW_COUNTS


def test_case_splits_do_not_overlap(store):
    open_ids, samples = store.case_ids("open"), store.case_ids("sample")
    assert len(open_ids) == 500 and len(samples) == 37
    assert not set(open_ids) & set(samples)
    assert len(store.case_ids("all")) == 537
    assert open_ids == sorted(open_ids, key=num)


def test_every_request_campaign_has_its_own_brief(store):
    campaigns = {store.request(case_id)["campaign_id"] for case_id in store.case_ids("all")}
    briefs = [store.brief(campaign_id) for campaign_id in campaigns]
    assert len({b["file"] for b in briefs}) == len(campaigns) == 30
    assert all(b["campaign_id"] in b["text"] and b["title"] for b in briefs)


def test_request_numbers_are_parsed_and_blanks_are_none(store):
    request = store.request("case_01")
    assert request["split"] == "sample"
    assert request["budget_usd"] == 180.0
    assert request["secondary_limit_pct"] == 10.0
    assert request["incentive_cost_usd"] is None
    assert store.request("case_34")["budget_usd"] == 0.0
    with pytest.raises(KeyError):
        store.request("case_999999")


def test_secondary_after_cutoff_is_absent(store):
    group = store.secondaries(["delivery_04"], "2026-06-05")[("delivery_04", UNINSTALL)]
    assert group["latest"]["report_id"] == "secondary-report_04"
    assert group["latest"]["value_status"] == "pending"
    assert group["latest"]["settles_on"] == "2026-06-08"
    assert [r["report_id"] for r in group["history"]] == ["secondary-report_04"]


def test_secondary_appears_once_the_cutoff_reaches_it(store):
    latest = store.secondaries(["delivery_04"], "2026-06-08")[("delivery_04", UNINSTALL)]["latest"]
    assert latest["report_id"] == "secondary-report_05"
    assert (latest["numerator"], latest["denominator"], latest["value_status"]) == (0, 28, "reported")


def test_current_ad_limit(store):
    current = store.ad_limits(["scope_110"], "2026-06-05")[("scope_110", "ad_12")]["current"]
    assert (current["limit_id"], current["max_spend_usd"], current["remaining_capacity"]) == ("ad-limit_01", 55.0, 12)


def test_limit_states_effective_and_upcoming(store):
    as_of = store.request("case_62")["as_of"]
    group = store.ad_limits(["scope_674"], as_of)[("scope_674", "ad_135")]
    assert group["current"]["limit_id"] == "ad-limit_138"
    assert [r["limit_id"] for r in group["history"]] == ["ad-limit_137", "ad-limit_138"]
    assert [r["limit_id"] for r in store.upcoming_limits(["scope_674"], as_of)] == ["ad-limit_139"]
    assert store.visible_at("ad-limit_139", as_of) is True


def test_limit_not_yet_reported_is_hidden(store):
    as_of = store.request("case_50")["as_of"]
    scope_id = store.lookup("ad-limit_11")["scope_id"]
    effective = store.ad_limits([scope_id], as_of)
    assert all(r["limit_id"] != "ad-limit_11" for g in effective.values() for r in g["history"])
    assert all(r["limit_id"] != "ad-limit_11" for r in store.upcoming_limits([scope_id], as_of))
    assert store.visible_at("ad-limit_11", as_of) is False
    assert "ad-limit_11" in store.hidden_after_cutoff("case_50")["ad_limits"]


def test_lookup_knows_record_types(store):
    assert store.lookup("ad-limit_01")["limit_id"] == "ad-limit_01"
    assert store.lookup("ad_12")["ad_id"] == "ad_12"
    for source_id in ["case_01", "scope_110", "delivery_01", "outcome-report_02", "secondary-report_01",
                      "ab-test_01", "video-segment_02", "campaign_03"]:
        assert store.lookup(source_id) is not None, source_id
    assert store.lookup("ad-limit_999999") is None
    assert store.lookup("not_an_id") is None


def test_arm_needs_its_comparison(store):
    arm = store.lookup("ab-test_01/arm_01")
    assert arm["delivery_ids"] == ["delivery_01"] and arm["reported_on"] == "2026-06-03"
    assert store.lookup("arm_01") is None
    assert store.lookup("ab-test_01/arm_09") is None


def test_visible_at(store):
    assert store.visible_at("secondary-report_05", "2026-06-05") is False
    assert store.visible_at("secondary-report_05", "2026-06-08") is True
    assert store.visible_at("ab-test_01", "2026-06-02") is False
    assert store.visible_at("ad_12", "2000-01-01") is True
    assert store.visible_at("secondary-report_999999", "2030-01-01") is False


def test_ab_tests_group_their_arms(store):
    tests = store.ab_tests(["delivery_01"], "2026-06-05")
    assert [t["comparison_id"] for t in tests] == ["ab-test_01"]
    assert [(a["arm_id"], a["delivery_id"]) for a in tests[0]["arms"]] == [("arm_01", "delivery_01"), ("arm_02", "delivery_02")]
    assert store.ab_tests(["delivery_01"], "2026-06-02") == []


def test_media_paths(store):
    many = store.ad("ad_36")
    assert len(many["media_paths"]) == 8 and many["media_type"] == "image"
    assert all(p.is_file() for p in map(store.dataset_dir.joinpath, many["media_paths"]))
    text_only = store.ad("ad_12")
    assert (text_only["media_paths"], text_only["media_type"], text_only["media_abs_path"]) == ([], None, None)
    assert store.ad("ad_999999") is None


def test_peer_context_respects_cutoff(store):
    later = store.peer_context("campaign_03", "2026-12-31")
    peer_ids = {a["ad_id"] for a in later["ads"]}
    assert "ad_17" in peer_ids
    assert later["deliveries"] and all(d["ad_id"] in peer_ids for d in later["deliveries"])
    assert store.peer_context("campaign_03", "2000-01-01")["deliveries"] == []
    assert [a["ad_id"] for a in store.ads_for_campaign("campaign_03", "peer")] == sorted(peer_ids, key=num)


def test_hidden_totals_across_all_cases(store):
    totals = {"outcome_reports": 0, "secondary_reports": 0, "ad_limits": 0}
    upcoming, effective_by_deadline = 0, 0
    for case_id in store.case_ids("all"):
        request = store.request(case_id)
        for key, ids in store.hidden_after_cutoff(case_id).items():
            totals[key] += len(ids)
        scope_ids = [s["scope_id"] for s in store.scopes_for_case(case_id)]
        rows = store.upcoming_limits(scope_ids, request["as_of"])
        upcoming += len(rows)
        effective_by_deadline += sum(r["effective_on"] <= request["decision_deadline"] for r in rows)
    assert totals == {"outcome_reports": 54, "secondary_reports": 71, "ad_limits": 116}
    assert (upcoming, effective_by_deadline) == (68, 0)


def test_no_method_returns_a_record_dated_after_as_of(store):
    for case_id in store.case_ids("all"):
        request = store.request(case_id)
        as_of = request["as_of"]
        scope_ids = [s["scope_id"] for s in store.scopes_for_case(case_id)]
        deliveries = store.deliveries_for_scopes(scope_ids, as_of)
        ids = [d["delivery_id"] for d in deliveries]
        peer = store.peer_context(request["campaign_id"], as_of)
        dates = [d["delivery_date"] for d in deliveries + peer["deliveries"]]
        for groups in (store.outcomes(ids, as_of), store.secondaries(ids, as_of), peer["outcomes"], peer["secondaries"]):
            dates += [r["reported_on"] for g in groups.values() for r in g["history"]]
        dates += [r[f] for g in store.ad_limits(scope_ids, as_of).values() for r in g["history"]
                  for f in ("reported_on", "effective_on")]
        dates += [r["reported_on"] for r in store.upcoming_limits(scope_ids, as_of)]
        dates += [t["reported_on"] for t in store.ab_tests(ids, as_of)]
        dates += [r["reported_on"] for r in store.video_segments(ids, as_of)]
        assert all(value <= as_of for value in dates), case_id


def test_lists_are_ordered_by_numeric_id(store):
    for case_id in store.case_ids("all")[:50]:
        request = store.request(case_id)
        scope_ids = [s["scope_id"] for s in store.scopes_for_case(case_id)]
        delivery_ids = [d["delivery_id"] for d in store.deliveries_for_scopes(scope_ids, request["as_of"])]
        assert scope_ids == sorted(scope_ids, key=num)
        assert delivery_ids == sorted(delivery_ids, key=num)


def test_returned_rows_are_copies(store):
    store.delivery("delivery_01", "2026-06-05")["spend_usd"] = -1
    assert store.delivery("delivery_01", "2026-06-05")["spend_usd"] == 72
    assert store.delivery("delivery_01", "2000-01-01") is None


def test_trace_records_tool_args_and_ids(store):
    trace = []
    store.secondaries(["delivery_04"], "2026-06-05", trace=trace)
    assert trace == [{
        "tool": "secondaries",
        "args": {"delivery_ids": ["delivery_04"], "as_of": "2026-06-05"},
        "returned_ids": ["secondary-report_04"],
    }]


@pytest.mark.parametrize("newline", ["\r\n", "\n"])
def test_reader_accepts_crlf_and_lf(tmp_path, newline):
    path = tmp_path / "rows.csv"
    path.write_bytes(newline.join(['a,b', '1,"x', 'y"', '']).encode("utf-8"))
    assert read_csv(path) == (["a", "b"], [{"a": "1", "b": "x\ny"}])


def test_store_opens_databases_read_only(dataset_dir):
    before = sorted(p.name for p in dataset_dir.iterdir())
    EvidenceStore(dataset_dir)
    assert sorted(p.name for p in dataset_dir.iterdir()) == before


def test_peer_context_trace_lists_every_returned_report(store):
    trace = []
    context = store.peer_context("campaign_03", "2026-12-31", trace=trace)
    reports = {r["report_id"] for key in ("outcomes", "secondaries") for g in context[key].values() for r in g["history"]}
    assert reports and reports <= set(trace[-1]["returned_ids"])


def test_every_public_method_takes_a_trace():
    public = [name for name in vars(EvidenceStore) if not name.startswith("_")]
    assert public and not [n for n in public if "trace" not in inspect.signature(getattr(EvidenceStore, n)).parameters]


ID_LIST_METHODS = ("deliveries_for_scopes", "outcomes", "secondaries", "ad_limits", "upcoming_limits",
                   "ab_tests", "video_segments")


@pytest.mark.parametrize("method", ID_LIST_METHODS)
def test_a_single_string_is_not_accepted_as_an_id_list(store, method):
    with pytest.raises(TypeError, match="collection of IDs"):
        getattr(store, method)("delivery_01", "2026-06-05")


@pytest.mark.parametrize("method", ID_LIST_METHODS)
def test_a_generator_of_ids_is_used_and_traced_in_full(store, method):
    wanted = "scope_" if method in ("deliveries_for_scopes", "ad_limits", "upcoming_limits") else "delivery_"
    ids = ["scope_29", "scope_110"] if wanted == "scope_" else ["delivery_01", "delivery_03"]
    trace = []
    assert getattr(store, method)((i for i in ids), "2026-06-05", trace=trace) == \
        getattr(store, method)(ids, "2026-06-05")
    key = "scope_ids" if wanted == "scope_" else "delivery_ids"
    assert trace[-1]["args"][key] == ids


@pytest.mark.parametrize("media_path", ["../code/.env", "media/../../secret.png", "C:/Windows/win.ini"])
def test_media_outside_the_dataset_is_refused(store, media_path):
    with pytest.raises(ValueError, match="outside the dataset"):
        store._with_media({"ad_id": "ad_x", "media_path": media_path})


def test_deliveries_and_segments_after_as_of_are_left_out(store):
    scopes = ["scope_29", "scope_110"]
    assert [d["delivery_id"] for d in store.deliveries_for_scopes(scopes, "2026-05-26")] == \
        ["delivery_01", "delivery_02"]
    assert store.video_segments(["delivery_03"], "2026-05-27") == []
    assert len(store.video_segments(["delivery_03"], "2026-05-28")) == 4


def test_every_public_method_records_its_call(store):
    calls = {
        "row_counts": lambda t: store.row_counts(trace=t),
        "request": lambda t: store.request("case_01", trace=t),
        "case_ids": lambda t: store.case_ids("sample", trace=t),
        "brief": lambda t: store.brief("campaign_03", trace=t),
        "scopes_for_case": lambda t: store.scopes_for_case("case_01", trace=t),
        "ad": lambda t: store.ad("ad_12", trace=t),
        "ads_for_campaign": lambda t: store.ads_for_campaign("campaign_03", trace=t),
        "missing_media": lambda t: store.missing_media(trace=t),
        "deliveries_for_scopes": lambda t: store.deliveries_for_scopes(["scope_29"], "2026-06-05", trace=t),
        "delivery": lambda t: store.delivery("delivery_01", "2026-06-05", trace=t),
        "outcomes": lambda t: store.outcomes(["delivery_01"], "2026-06-05", trace=t),
        "secondaries": lambda t: store.secondaries(["delivery_01"], "2026-06-05", trace=t),
        "ad_limits": lambda t: store.ad_limits(["scope_110"], "2026-06-05", trace=t),
        "upcoming_limits": lambda t: store.upcoming_limits(["scope_110"], "2026-06-05", trace=t),
        "ab_tests": lambda t: store.ab_tests(["delivery_01"], "2026-06-05", trace=t),
        "video_segments": lambda t: store.video_segments(["delivery_03"], "2026-06-05", trace=t),
        "peer_context": lambda t: store.peer_context("campaign_03", "2026-06-05", trace=t),
        "lookup": lambda t: store.lookup("ad_12", trace=t),
        "visible_at": lambda t: store.visible_at("ad_12", "2026-06-05", trace=t),
        "hidden_after_cutoff": lambda t: store.hidden_after_cutoff("case_01", trace=t),
    }
    public = [n for n, m in vars(EvidenceStore).items() if not n.startswith("_") and callable(m)]
    assert sorted(calls) == sorted(public)
    for name, call in calls.items():
        trace = []
        call(trace)
        assert [entry["tool"] for entry in trace] == [name]


def test_ties_are_broken_by_the_number_in_the_id_not_by_text():
    def row(report_id):
        return {"report_id": report_id, "reported_on": "2026-01-01", "event": "e", "count": 1}

    index = {"delivery_1": [row("outcome-report_10"), row("outcome-report_9")]}
    group = EvidenceStore._snapshots(index, ["delivery_1"], "2026-01-02", "event", "count")[("delivery_1", "e")]
    assert group["latest"]["report_id"] == "outcome-report_10"
    limits = [{"effective_on": "2026-01-01", "reported_on": "2026-01-01", "limit_id": i}
              for i in ("ad-limit_10", "ad-limit_9")]
    assert sorted(limits, key=EvidenceStore._limit_order)[-1]["limit_id"] == "ad-limit_10"
