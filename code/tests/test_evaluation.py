"""The evaluator: contract (L1) and hard-limit (L2) checks, recomputed from the store."""
import json

import pytest

from campaign_agent.data.dossier import build_dossier
from campaign_agent.data.store import read_csv
from evaluation.contract import HEADER, OutputRow
from evaluation.invariants import check_invariants
from evaluation.main import evaluate, main
from evaluation.mutations import MUTATIONS, build_mutation, serialise

UNINSTALL = "seven_day_uninstall_rate"


@pytest.fixture(scope="module")
def sample_output(dataset_dir):
    return dataset_dir / "sample_output.csv"


@pytest.fixture(scope="module")
def sample_requests(dataset_dir):
    return read_csv(dataset_dir / "sample_marketing_requests.csv")[1]


@pytest.fixture(scope="module")
def request_rows(dataset_dir):
    rows = {}
    for name in ("marketing_requests.csv", "sample_marketing_requests.csv"):
        rows.update({r["case_id"]: r for r in read_csv(dataset_dir / name)[1]})
    return rows


def found(findings, severity="error"):
    return {f.check.split("_")[0] for f in findings if f.severity == severity}


def plan(store, case_id, **overrides):
    """A minimal valid record: nothing funded, everything unallocated."""
    row = {
        "case_id": case_id,
        "allocations_json": [],
        "unallocated_budget_usd": store.request(case_id)["budget_usd"],
        "decision_metrics_json": [],
        "creative_recommendations_json": [],
        "comparisons_json": [],
        "evidence_refs_json": [{"source_id": case_id, "detail": "the request"}],
        "rationale": "test plan",
    }
    row.update(overrides)
    return {k: json.dumps(v, separators=(",", ":")) if isinstance(v, list) else str(v) for k, v in row.items()}


@pytest.fixture
def judge(store, request_rows, tmp_path):
    def run(*rows, profile="submission", case_ids=None):
        path = tmp_path / "output.csv"
        path.write_bytes(serialise(HEADER, list(rows)))
        ids = case_ids or list(dict.fromkeys(r["case_id"] for r in rows))
        findings = evaluate(store, path, [request_rows[c] for c in ids], profile)
        # These records carry empty or invented metrics on purpose; recompute (L4) has its own tests.
        return [f for f in findings if not f.check.startswith("L4")]

    return run


def funding(ad_id, scope_id, amount):
    return {"ad_variant_id": ad_id, "scope": {"scope_id": scope_id}, "allocation_usd": amount}


def metric(value, meets_limit, status="confirmed", ad_id="ad_13", scope_id="scope_110"):
    return {
        "ad_variant_id": ad_id,
        "scope": {"scope_id": scope_id},
        "primary": {"name": "cost_per_outcome", "value": 6, "unit": "USD", "status": "confirmed"},
        "secondary": {"name": UNINSTALL, "value": value, "unit": "percent", "status": status,
                      "operator": "<=", "limit": 10, "meets_limit": meets_limit},
    }


# ---- samples and mutations ------------------------------------------------

def test_samples_have_no_errors(store, sample_output, sample_requests):
    findings = evaluate(store, sample_output, sample_requests, "reference")
    assert [f for f in findings if f.severity == "error"] == []


def test_lf_rewrite_of_samples_is_clean_for_submission(store, sample_output, sample_requests, tmp_path):
    path = build_mutation(None, sample_output, store, tmp_path)
    assert not found(evaluate(store, path, sample_requests, "submission"))


def test_the_first_eleven_mutations():
    assert [m.expected for m in MUTATIONS[:11]] == ["C1", "C2", "C3", "C4", "C5", "I3", "I1", "I4", "I6", "I7", "I8"]


# A flipped verdict is also a number that does not match the records, so L4 reports it too.
ALSO_CAUGHT_BY = {"I8": {"L4"}}


@pytest.mark.parametrize("mutation", MUTATIONS[:11], ids=lambda m: m.expected)
def test_mutation_is_caught(mutation, store, sample_output, sample_requests, tmp_path):
    path = build_mutation(mutation, sample_output, store, tmp_path)
    expected = {mutation.expected} | ALSO_CAUGHT_BY.get(mutation.expected, set())
    assert found(evaluate(store, path, sample_requests, mutation.profile)) == expected


def test_blank_template_reports_every_record_missing(store, dataset_dir, sample_requests):
    findings = evaluate(store, dataset_dir / "output.csv", sample_requests, "reference")
    assert sum(f.check == "C2_rows" and f.severity == "error" for f in findings) == 37


# ---- amendments -----------------------------------------------------------

def test_null_verdict_next_to_a_value_is_a_warning(store, judge):
    findings = judge(plan(store, "case_01", decision_metrics_json=[metric(12, None, "partial_window")]))
    assert not found(findings)
    assert "I8" in found(findings, "warning")


@pytest.mark.parametrize("value, verdict", [(12, True), (4, False)])
def test_contradicting_verdict_is_an_error(store, judge, value, verdict):
    assert found(judge(plan(store, "case_01", decision_metrics_json=[metric(value, verdict)]))) == {"I8"}


def test_empty_evidence_is_a_warning(store, judge):
    findings = judge(plan(store, "case_01", evidence_refs_json=[]))
    assert not found(findings)
    assert "C12" in found(findings, "warning")


def test_upcoming_limit_may_be_cited(store, judge):
    refs = [{"source_id": "ad-limit_139", "detail": "next release on 2026-10-11"}]
    assert not found(judge(plan(store, "case_62", evidence_refs_json=refs)))


def test_unreported_limit_is_leakage(store, judge):
    refs = [{"source_id": "ad-limit_11", "detail": "not published yet"}]
    assert found(judge(plan(store, "case_50", evidence_refs_json=refs))) == {"I6"}


def test_zero_budget_plan_passes(store, judge):
    findings = judge(plan(store, "case_34"))
    assert not found(findings) and not found(findings, "warning")


def test_fulfillment_capacity_is_recorded_as_info(store, judge):
    row = plan(store, "case_01", allocations_json=[funding("ad_12", "scope_110", 55)], unallocated_budget_usd=125,
               decision_metrics_json=[metric(4, True, ad_id="ad_12")])
    findings = judge(row)
    assert not found(findings) and not found(findings, "warning")
    info = [f for f in findings if f.check == "I12_capacity"]
    assert len(info) == 1 and "12" in info[0].message and info[0].refs == ("ad-limit_01",)


# ---- hard limits ----------------------------------------------------------

def test_scope_cap_counts_all_ads_in_the_scope(store, judge):
    row = plan(store, "case_01", unallocated_budget_usd=60,
               allocations_json=[funding("ad_13", "scope_29", 60), funding("ad_12", "scope_29", 60)])
    assert found(judge(row)) == {"I2"}


def test_scope_of_another_case_and_unknown_ad(store, judge):
    row = plan(store, "case_34", unallocated_budget_usd=0, allocations_json=[funding("ad_999999", "scope_29", 1)])
    assert {"I1", "I4", "C5"} <= found(judge(row))


def test_citing_another_case_or_an_unknown_record(store, judge):
    refs = [{"source_id": "case_02", "detail": "x"}, {"source_id": "outcome-report_999999", "detail": "x"}]
    findings = judge(plan(store, "case_01", evidence_refs_json=refs))
    assert sum(f.check == "I5_citation" for f in findings) == 2


def test_citing_a_scope_of_another_case_is_a_warning(store, judge):
    other = store.scopes_for_case("case_02")[0]["scope_id"]
    findings = judge(plan(store, "case_01", evidence_refs_json=[{"source_id": other, "detail": "x"}]))
    assert not found(findings) and found(findings, "warning") == {"I11"}


@pytest.mark.parametrize("source_id", [
    "outcome-report_89",      # case_04, same campaign
    "secondary-report_50",    # case_04, same campaign
    "video-segment_03",       # case_04, same campaign
    "ad-limit_77",            # case_87, same campaign
    "ad-limit_04",            # case_17, another campaign
    "ab-test_219",            # case_219, same campaign
    "ab-test_219/arm_01",
    "outcome-report_10",      # case_02, another campaign
])
def test_citing_a_record_of_another_case_is_a_warning(store, judge, source_id):
    findings = judge(plan(store, "case_01", evidence_refs_json=[{"source_id": source_id, "detail": "x"}]))
    assert not found(findings)
    assert [f.refs for f in findings if f.severity == "warning"] == [(source_id,)]
    assert found(findings, "warning") == {"I11"}


def test_own_and_peer_records_are_not_foreign(store, judge):
    own = ["outcome-report_01", "secondary-report_01", "video-segment_01", "ad-limit_01",
           "ab-test_01", "ab-test_01/arm_01", "delivery_01", "outcome-report_1050"]  # the last is a peer report
    refs = [{"source_id": source_id, "detail": "x"} for source_id in own]
    findings = judge(plan(store, "case_01", evidence_refs_json=refs))
    assert not found(findings) and not found(findings, "warning")


def test_analyzed_comparison_of_another_case_is_a_warning(store, judge):
    comparison = {"status": "analyzed", "comparison_id": "ab-test_219", "arms": ["arm_01", "arm_02"],
                  "varied": ["video"], "held_fixed": ["copy"], "finding": "x"}
    findings = judge(plan(store, "case_01", comparisons_json=[comparison]))
    assert not found(findings) and found(findings, "warning") == {"I11"}


def test_every_record_a_dossier_offers_may_be_cited(store):
    """The evaluator must never call the agent's own retrieved evidence foreign."""
    flagged = []
    for case_id in store.case_ids("all"):
        dossier = build_dossier(store, case_id)
        deliveries = [*dossier["deliveries"], *dossier["referenced"]["deliveries"], *dossier["peer"]["deliveries"]]
        offered = {c["comparison_id"] for c in dossier["ab_tests"]}
        offered |= {group["current"]["limit_id"] for group in dossier["ad_limits"]}
        offered |= {limit["limit_id"] for limit in dossier["upcoming_limits"]}
        for delivery in deliveries:
            offered |= {delivery["delivery_id"], delivery["scope_id"]}
            offered |= {s["segment_report_id"] for s in delivery["video_segments"]}
            for block in ("outcomes", "secondaries"):
                offered |= {group["latest"]["report_id"] for group in delivery[block].values()}
        row = OutputRow(case_id, {}, {"evidence_refs_json": [{"source_id": i} for i in sorted(offered)]})
        flagged += [(case_id, f.refs) for f in check_invariants(store, [row], [{"case_id": case_id}])
                    if f.check == "I11_foreign_ref"]
    assert flagged == []


def test_samples_have_no_warnings(store, sample_output, sample_requests):
    findings = evaluate(store, sample_output, sample_requests, "reference")
    assert [f for f in findings if f.severity == "warning"] == []


def test_analyzed_comparison_needs_its_own_arms(store, judge):
    comparison = {"status": "analyzed", "comparison_id": "ab-test_01", "arms": ["arm_01", "arm_09"],
                  "varied": ["video"], "held_fixed": ["copy"], "finding": "x"}
    assert found(judge(plan(store, "case_01", comparisons_json=[comparison]))) == {"I9"}


def test_funding_a_failing_ad_is_a_warning(store, judge):
    row = plan(store, "case_01", allocations_json=[funding("ad_13", "scope_110", 60)], unallocated_budget_usd=120,
               decision_metrics_json=[metric(12, False)])
    findings = judge(row)
    assert not found(findings) and found(findings, "warning") == {"I10"}


# ---- malformed input never crashes the evaluator --------------------------

@pytest.mark.parametrize("cell", ["[{", "{}", "[1]", '[{"allocation_usd":NaN}]', ""])
def test_broken_json_cell(store, judge, cell):
    row = plan(store, "case_01")
    row["allocations_json"] = cell
    assert "C4" in found(judge(row))


def test_wrong_field_types(store, judge):
    row = plan(
        store, "case_01",
        allocations_json=[{"ad_variant_id": 5, "scope": "scope_1", "allocation_usd": "55"}, {"allocation_usd": True}],
        decision_metrics_json=[{"ad_variant_id": "ad_12", "scope": None, "primary": [], "secondary": {"value": "4"}}],
        comparisons_json=[{"status": "maybe", "arms": "arm_01", "fits_budget": "yes"}],
        creative_recommendations_json=[{"element": ""}],
        evidence_refs_json=[{"source_id": 7}],
    )
    row["unallocated_budget_usd"] = "1_80"
    row["rationale"] = "  "
    assert {"C5", "C6", "C7", "C9", "C10", "C11", "C12", "C13"} <= found(judge(row))


def test_duplicate_and_unrequested_case_ids(store, judge):
    findings = judge(plan(store, "case_01"), plan(store, "case_01"), plan(store, "case_02"), case_ids=["case_01"])
    assert sum(f.check == "C2_rows" for f in findings) == 2


@pytest.mark.parametrize("data, check", [
    (b"", "C1"),
    ("case_id\ncase_01 \xe9\n".encode("latin-1"), "C3"),
    (b"\xef\xbb\xbf" + serialise(HEADER, []), "C1"),
])
def test_unreadable_files(store, request_rows, tmp_path, data, check):
    path = tmp_path / "output.csv"
    path.write_bytes(data)
    assert check in found(evaluate(store, path, [request_rows["case_01"]], "submission"))


# ---- command line ---------------------------------------------------------

def cli(dataset_dir, tmp_path, output, *extra):
    return main(["--dataset-dir", str(dataset_dir), "--runs-dir", str(tmp_path), "--output", str(output), *extra])


def test_cli_exit_code_and_json(store, dataset_dir, sample_output, tmp_path):
    requests = str(dataset_dir / "sample_marketing_requests.csv")
    report = tmp_path / "report.json"
    assert cli(dataset_dir, tmp_path, sample_output, "--requests", requests, "--profile", "reference",
               "--json", str(report)) == 0
    saved = json.loads(report.read_text(encoding="utf-8"))
    assert saved["summary"]["cases_passing"] == saved["summary"]["cases"] == 37
    broken = build_mutation(MUTATIONS[1], sample_output, store, tmp_path)
    assert cli(dataset_dir, tmp_path, broken, "--requests", requests) == 1


def test_cli_missing_output_is_explained(dataset_dir, tmp_path, capsys):
    assert cli(dataset_dir, tmp_path, tmp_path / "nope.csv") == 2
    assert "nope.csv" in capsys.readouterr().err


def test_cli_self_test(dataset_dir, capsys):
    assert main(["--self-test", "--dataset-dir", str(dataset_dir)]) == 0
    assert "15/15 mutations caught" in capsys.readouterr().out


def test_absurdly_large_number_is_reported_not_raised(store, judge):
    row = plan(store, "case_01")
    huge = "1" + "0" * 400
    row["allocations_json"] = '[{"ad_variant_id":"ad_12","scope":{"scope_id":"scope_110"},"allocation_usd":' + huge + "}]"
    assert "C6" in found(judge(row))


def test_status_and_value_that_disagree_are_warnings(store, judge):
    findings = judge(plan(store, "case_01", decision_metrics_json=[metric(12, None, "pending"), metric(None, True)]))
    assert not found(findings)
    assert [f.severity for f in findings if f.check == "C8_status_value"] == ["warning", "warning"]


def test_a_broken_character_in_the_output_is_reported_not_raised(store, dataset_dir, tmp_path):
    """A model can emit half of an emoji; the evaluator must survive printing and saving it."""
    row = plan(store, "case_01")
    row["evidence_refs_json"] = '[{"source_id":"\\ud83d","detail":"x"}]'
    path = tmp_path / "output.csv"
    path.write_bytes(serialise(HEADER, [row]))
    requests = str(dataset_dir / "sample_marketing_requests.csv")
    assert cli(dataset_dir, tmp_path, path, "--requests", requests) == 1
    assert "\\ud83d" in (tmp_path / "eval" / "results.json").read_text(encoding="utf-8")


# ---- one bad record per rule, so that no rule can be dropped unnoticed ------

def comparison(**overrides):
    item = {"status": "analyzed", "comparison_id": "ab-test_01", "arms": ["arm_01", "arm_02"],
            "varied": ["video"], "held_fixed": ["copy"], "finding": "x"}
    item.update(overrides)
    return item


def refs_to(source_id):
    return [{"source_id": source_id, "detail": "x"}]


@pytest.mark.parametrize("overrides, expected", [
    ({"allocations_json": [funding("ad_12", "scope_110", 10), funding("ad_12", "scope_110", 10)],
      "unallocated_budget_usd": 160}, "C6"),                                      # same pair twice
    ({"allocations_json": [funding("ad_01", "scope_29", 10)], "unallocated_budget_usd": 170}, "I4"),
    ({"evidence_refs_json": refs_to("campaign_01")}, "I5"),
    ({"decision_metrics_json": [{**metric(4, True), "secondary": {**metric(4, True)["secondary"], "operator": ">="}}]},
     "I7"),
    ({"comparisons_json": [comparison(comparison_id="ab-test_999999")]}, "I9"),
    ({"comparisons_json": [comparison(arms=[])]}, "I9"),                          # ignores both arms
    ({"comparisons_json": [comparison(arms=["arm_01"])]}, "I9"),                  # ignores one arm
    ({"comparisons_json": [comparison(finding="")]}, "C9"),
    ({"comparisons_json": [comparison(status="proposed", decision_rule="switch if cheaper")]}, "C9"),
    ({"comparisons_json": [comparison(status="proposed", comparison_id=None)]}, "C9"),
])
def test_each_rule_catches_its_own_bad_record(store, judge, overrides, expected):
    assert found(judge(plan(store, "case_01", **overrides))) == {expected}


def test_a_comparison_reported_after_the_cutoff_is_leakage(store, judge):
    late = comparison(comparison_id="ab-test_128")  # reported 2026-12-17, case_01 is as of 2026-06-05
    assert found(judge(plan(store, "case_01", comparisons_json=[late]))) == {"I6"}


def test_negative_unallocated_is_refused_even_when_the_sum_adds_up(store, judge):
    row = plan(store, "case_01", allocations_json=[funding("ad_12", "scope_110", 185)], unallocated_budget_usd=-5)
    assert any("must be a number >= 0" in f.message for f in judge(row) if f.check == "C5_budget")


def test_funding_without_metrics_is_a_warning(store, judge):
    row = plan(store, "case_01", allocations_json=[funding("ad_12", "scope_110", 55)], unallocated_budget_usd=125)
    assert found(judge(row), "warning") == {"I10"}


def test_citing_another_campaigns_ad_is_a_warning(store, judge):
    findings = judge(plan(store, "case_01", evidence_refs_json=refs_to("ad_01")))
    assert not found(findings) and found(findings, "warning") == {"I11"}


@pytest.mark.parametrize("case_id, ad_id, scope_id, check", [
    ("case_17", "ad_72", "scope_63", "I3"),   # ad-limit_04 allows 0
    ("case_08", "ad_12", "scope_24", "I2"),   # the scope allows 0
])
def test_a_single_cent_over_a_zero_cap_is_an_error(store, judge, case_id, ad_id, scope_id, check):
    budget = store.request(case_id)["budget_usd"]
    row = plan(store, case_id, allocations_json=[funding(ad_id, scope_id, 0.01)],
               unallocated_budget_usd=round(budget - 0.01, 2))
    assert check in found(judge(row))


def test_a_single_cent_of_a_zero_budget_is_an_error(store, judge):
    row = plan(store, "case_34", allocations_json=[funding("ad_13", "scope_29", 0.01)], unallocated_budget_usd=0)
    assert "C5" in found(judge(row))


@pytest.mark.parametrize("rationale, damage", [
    ("ends inside quotes, with a comma", lambda data: data[:-12]),
    ("test plan", lambda data: data.replace(b"test plan", b'"the "cheap" ad"')),  # quotes not doubled
], ids=["truncated", "bare-quotes"])
def test_broken_quoting_is_reported(store, request_rows, tmp_path, rationale, damage):
    path = tmp_path / "output.csv"
    path.write_bytes(damage(serialise(HEADER, [plan(store, "case_01", rationale=rationale)])))
    assert "C3" in found(evaluate(store, path, [request_rows["case_01"]], "submission"))
