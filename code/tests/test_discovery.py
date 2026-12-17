"""Discovery: what exists, and the numbers behind a comparison.

Assertions are about typed facts and membership, never about wording. The dataset is the real one; no model is called.
"""
from __future__ import annotations

import pytest

from campaign_agent.data.store import id_number
from campaign_agent.discovery.catalog import Catalog
from campaign_agent.discovery.compare import cite, comparison_rows

BOSTON_ADS = ["ad_12", "ad_13", "ad_14", "ad_15", "ad_16", "ad_146"]
METRIC_WORDS = ("spend", "outcomes", "rate", "cost", "numerator", "denominator")


@pytest.fixture(scope="session")
def catalog(store):
    return Catalog.build(store, "test")


def campaign_of(catalog: Catalog, brand: str) -> str:
    return next(row["campaign_id"] for row in catalog.brands() if row["brand"] == brand)


@pytest.fixture(scope="session")
def starbucks(catalog):
    return campaign_of(catalog, "Starbucks")


# ---- catalog -----------------------------------------------------------------

def test_the_catalog_holds_every_request_of_both_splits(catalog, store):
    assert set(catalog.scenarios) == set(store.case_ids("all"))
    assert {s.split for s in catalog.scenarios.values()} == {"sample", "open"}
    assert (catalog.data_version, catalog.workspace) == ("test", "local")


def test_the_cache_key_names_the_workspace_and_the_dataset_version(store):
    assert Catalog.build(store, "v2", workspace="other").key == ("other", "v2")


def test_a_scenario_keeps_the_requests_own_terms_in_cents_and_points(catalog):
    june = catalog.scenarios["case_01"]
    assert (june.as_of, june.deadline, june.budget_cents) == ("2026-06-05", "2026-06-07", 18000)
    assert (june.secondary_operator, june.limit_pct) == ("<=", 10.0)
    assert sorted(s.region for s in june.scopes) == ["Boston", "Seattle"]
    assert june.comparison_ids == ("ab-test_01",)


def test_delivered_ads_come_from_the_scenarios_own_scopes_at_its_own_cutoff(catalog, store):
    for scenario in catalog.scenarios.values():
        scope_ids = [s.scope_id for s in scenario.scopes]
        visible = store.deliveries_for_scopes(scope_ids, scenario.as_of)
        assert [d[2] for d in scenario.delivered] == [d["delivery_id"] for d in visible], scenario.scenario_id


def test_a_competitor_run_in_a_client_placement_is_not_the_clients_delivery(store):
    class WithPeerRun:
        def __getattr__(self, name):
            return getattr(store, name)

        def deliveries_for_scopes(self, scope_ids, as_of, trace=None):
            rows = store.deliveries_for_scopes(scope_ids, as_of)
            if "scope_110" in scope_ids:
                rows.append({"delivery_id": "delivery_x", "ad_id": "ad_17", "scope_id": "scope_110",
                             "delivery_date": as_of})
            return rows

    june = Catalog.build(WithPeerRun(), "test").scenarios["case_01"]
    assert "ad_17" not in {d[0] for d in june.delivered}


def test_the_catalog_never_reads_a_metric(store):
    class NoMetrics:
        def __getattr__(self, name):
            if name in ("outcomes", "secondaries", "video_segments", "peer_context"):
                raise AssertionError(f"the catalog read {name}")
            return getattr(store, name)

    assert Catalog.build(NoMetrics(), "test").scenarios


def test_brands_are_the_thirty_clients_and_no_competitor(catalog):
    brands = catalog.brands()
    assert len({b["campaign_id"] for b in brands}) == len(brands) == 30
    assert "Dunkin’" not in {b["brand"] for b in brands}
    assert all(b["title"] for b in brands)


def test_regions_are_those_of_the_campaigns_placements(catalog, starbucks):
    mine = catalog.regions(starbucks)
    assert {"Boston", "Seattle"} <= set(mine) and "Chicago" not in mine
    assert "Chicago" in catalog.regions()


def test_boston_inventory_lists_each_delivered_ad_once_as_history(catalog, starbucks):
    ads = catalog.inventory(starbucks, regions=("Boston",))
    assert [a.ad_id for a in ads] == BOSTON_ADS
    assert all(a.deliveries > 0 and a.scenarios > 0 and a.regions == ("Boston",) for a in ads)
    assert all("not eligibility" in a.note.lower() for a in ads)
    by_id = {a.ad_id: a for a in ads}
    assert (by_id["ad_12"].ad_label, by_id["ad_12"].format) == ("Text ad_12", "text")
    assert (by_id["ad_13"].ad_label, by_id["ad_13"].format) == ("Video ad_13", "video")


def test_inventory_filters_by_format_and_ad(catalog, starbucks):
    assert [a.ad_id for a in catalog.inventory(starbucks, ("Boston",), formats=("text",))] == ["ad_12"]
    assert [a.ad_id for a in catalog.inventory(starbucks, ad_ids=("ad_13",))] == ["ad_13"]
    assert catalog.inventory(starbucks, regions=("Chicago",)) == []


def test_a_competitor_ad_is_never_inventory(catalog, starbucks):
    assert catalog.ads["ad_17"].source == "peer"
    assert "ad_17" not in {a.ad_id for a in catalog.inventory(starbucks)}


def test_explore_describes_coverage_without_any_metric(catalog):
    explore = catalog.explore()
    assert explore["coverage"]["brands"] == 30 and explore["coverage"]["scenarios"] == len(catalog.scenarios)
    assert explore["coverage"]["ads"] == len({d[0] for s in catalog.scenarios.values() for d in s.delivered})
    assert explore["examples"] and all(e["label"] and e["message"] for e in explore["examples"])
    for brand in explore["brands"]:
        assert brand["scenarios"] == len(catalog.scenarios_of(brand["campaign_id"]))
        for ad in brand["ads"]:
            assert not [key for key in ad if any(word in key for word in METRIC_WORDS)]


def test_requests_list_every_saved_question(catalog):
    requests = catalog.requests()
    assert [r["id"] for r in requests] == sorted(catalog.scenarios, key=id_number)
    assert requests[0] == {"id": "case_01", "brand": "Starbucks", "as_of": "2026-06-05",
                           "question": catalog.scenarios["case_01"].question}


# ---- comparison rows ----------------------------------------------------------

class View:
    """A store whose one request has changed terms, as the service presents a new cutoff or limit."""

    def __init__(self, store, case_id, **changes):
        self._store, self._case_id, self._changes = store, case_id, changes

    def __getattr__(self, name):
        return getattr(self._store, name)

    def request(self, case_id, trace=None):
        row = self._store.request(case_id, trace)
        return {**row, **self._changes} if case_id == self._case_id else row


def by_ad(rows):
    return {row.ad_id: row for row in rows}


def everything_said(rows, citations):
    return str([r.model_dump() for r in rows]) + str([c.model_dump() for c in citations])


def test_boston_video_is_cheaper_and_only_the_text_passes(store):
    rows, citations = comparison_rows(store, "case_01", regions=("Boston",))
    assert [r.region for r in rows] == ["Boston", "Boston"]
    video, text = by_ad(rows)["ad_13"], by_ad(rows)["ad_12"]
    assert (video.ad_label, video.format, text.ad_label, text.format) == \
        ("Video ad_13", "video", "Text ad_12", "text")
    assert (video.spend_cents, video.outcomes, video.cost_per_outcome_cents, video.outcome_status) == \
        (7200, 12, 600, "confirmed")
    assert (video.rate_numerator, video.rate_denominator, video.rate_pct, video.meets_limit) == (3, 25, 12.0, False)
    assert (text.cost_per_outcome_cents, text.meets_limit) == (900, True)
    assert (text.rate_numerator, text.rate_denominator, text.rate_pct) == (1, 25, 4.0)
    assert (video.limit_pct, video.operator) == (10.0, "<=")
    assert (video.cap_cents, text.cap_cents) == (7000, 5500)
    assert video.eligible and video.blocked and text.eligible and not text.blocked
    assert {"delivery_01", "secondary-report_01", "scope_110"} <= set(video.sources)
    assert {"secondary-report_01", "ad-limit_01", "ab-test_01"} <= {c.id for c in citations}


def test_a_pending_rate_is_not_zero_and_the_later_report_is_absent(store):
    rows, citations = comparison_rows(store, "case_01", regions=("Seattle",), ad_ids=("ad_12",))
    (row,) = rows
    assert (row.rate_status, row.rate_pct, row.rate_numerator, row.meets_limit) == ("pending", None, None, None)
    assert row.blocked and "secondary-report_04" in row.sources
    assert "secondary-report_04" in {c.id for c in citations}
    assert "secondary-report_05" not in everything_said(rows, citations)


def test_an_earlier_cutoff_loses_the_later_cap_and_reports(store):
    rows, citations = comparison_rows(View(store, "case_01", as_of="2026-06-04"), "case_01")
    text = {r.region: r for r in rows if r.ad_id == "ad_12"}
    assert text["Boston"].cap_cents == 7000
    assert "ad-limit_01" not in everything_said(rows, citations)
    assert "secondary-report_04" not in everything_said(rows, citations)
    assert text["Seattle"].rate_status == "unavailable" and text["Seattle"].rate_pct is None
    assert all(store.visible_at(c.id, "2026-06-04") for c in citations if c.kind != "request")


def test_a_changed_limit_is_applied_at_equality(store):
    rows, _ = comparison_rows(View(store, "case_01", secondary_limit_pct=12.0), "case_01", regions=("Boston",))
    assert by_ad(rows)["ad_13"].meets_limit is True and by_ad(rows)["ad_13"].limit_pct == 12.0


def test_an_ineligible_placement_is_shown_and_labelled(store):
    rows, _ = comparison_rows(store, "case_249", regions=("Boston",))
    assert rows and all(not r.eligible and r.blocked for r in rows)


def test_every_number_is_cited_from_what_was_visible(store):
    rows, citations = comparison_rows(store, "case_01")
    ids = [c.id for c in citations]
    assert len(ids) == len(set(ids)) and {s for r in rows for s in r.sources} <= set(ids)
    assert all(c.excerpt and c.scenario and store.visible_at(c.id, "2026-06-05") for c in citations)


def test_cite_returns_only_visible_records_with_plain_excerpts(store):
    found = cite(store, ["secondary-report_01", "secondary-report_05", "report_nowhere", "secondary-report_01",
                         "ad-limit_01", "delivery_01", "outcome-report_02", "scope_110", "ab-test_01",
                         "video-segment_01", "ad_13", "case_01", "campaign_03"], "2026-06-05", scenario="June")
    by_id = {c.id: c for c in found}
    assert list(by_id) == ["secondary-report_01", "ad-limit_01", "delivery_01", "outcome-report_02", "scope_110",
                           "ab-test_01", "video-segment_01", "ad_13", "case_01", "campaign_03"]
    assert {c.scenario for c in found} == {"June"}
    assert "3 of 25" in by_id["secondary-report_01"].excerpt
    assert by_id["secondary-report_01"].visible_on == "2026-06-03"
    assert "$55" in by_id["ad-limit_01"].excerpt and "$72" in by_id["delivery_01"].excerpt
    assert "12" in by_id["outcome-report_02"].excerpt and "$70" in by_id["scope_110"].excerpt
    assert cite(store, ["ad-limit_01", "delivery_01"], "2026-05-26")[0].id == "delivery_01"


def test_one_ad_that_ran_twice_is_summed_not_averaged(store, catalog):
    for scenario in catalog.scenarios.values():
        pairs = [(d[0], d[1]) for d in scenario.delivered]
        twice = [p for p in set(pairs) if pairs.count(p) > 1]
        if not twice:
            continue
        rows, _ = comparison_rows(store, scenario.scenario_id)
        for row in (r for r in rows if (r.ad_id, r.scope_id) in twice and r.rate_denominator):
            assert row.rate_pct == round(100 * row.rate_numerator / row.rate_denominator, 2)
            assert sum(s.startswith("delivery_") for s in row.sources) > 1
            return
    pytest.fail("no ad ran twice in one placement with a settled rate")


def test_every_scenario_compares_only_its_own_clients_ads(store, catalog):
    covered = set()
    for scenario in catalog.scenarios.values():
        rows, citations = comparison_rows(store, scenario.scenario_id)
        mine = {d[2] for d in scenario.delivered}
        for row in rows:
            ad = catalog.ads[row.ad_id]
            assert (ad.campaign_id, ad.source) == (scenario.campaign_id, "campaign"), scenario.scenario_id
            assert {s for s in row.sources if s.startswith("delivery_")} <= mine
            if row.outcomes and row.spend_cents is not None:
                assert abs(row.cost_per_outcome_cents - row.spend_cents / row.outcomes) <= 0.5001
        assert all(store.visible_at(c.id, scenario.as_of) for c in citations), scenario.scenario_id
        assert {(r.ad_id, r.scope_id) for r in rows} == {(d[0], d[1]) for d in scenario.delivered}
        covered.add((scenario.campaign_id, scenario.objective))
    assert len({c for c, _ in covered}) == 30 and len({o for _, o in covered}) == 3
