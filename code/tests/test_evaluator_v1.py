"""Evaluator v1: grounding (L3), comparison and test-money recomputes (L4), the terms audit (T1), the sample
score (L5) and the two report files. No model is called: the runs behind the reports are dry runs."""
import importlib
import json
import re
import shutil
from collections import Counter
from dataclasses import asdict

import pytest

from campaign_agent.config import CODE_DIR
from campaign_agent.creative.compare import analyzed_comparisons
from campaign_agent.data.dossier import build_dossier, strip_audit
from campaign_agent.data.store import read_csv
from campaign_agent.llm import env
from campaign_agent.llm.client import OpenAIBackend
from campaign_agent.metrics.engine import compute
from campaign_agent.output.assemble import decision_metrics
from campaign_agent.planning.terms import Term
from evaluation.contract import HEADER, load_output
from evaluation.mutations import serialise
from evaluation.recompute import check_recompute

DASH = "–"
SCORE_RATES = ("pair_precision", "pair_recall", "amount_match", "unallocated_match", "funded_set_exact",
               "comparison_status_match", "timestamp_match")
SHIPPED_REPORTS = tuple(CODE_DIR / "evaluation" / name for name in ("evaluation.md", "usage_report.md"))


def v1(name):
    """Imported inside each test, so a module that does not exist yet fails its own tests and no collection."""
    return importlib.import_module(f"evaluation.{name}")


def compact(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def allocation(ad_id, scope_id, amount):
    return {"ad_variant_id": ad_id, "scope": {"scope_id": scope_id}, "allocation_usd": amount}


def cited(*source_ids, **details):
    plain = [{"source_id": i, "detail": "Used in the plan."} for i in source_ids]
    return plain + [{"source_id": i.replace("__", "-"), "detail": text} for i, text in details.items()]


def record(case_id, **columns):
    """One output record as text cells. Lists are written as compact JSON."""
    cells = {column: "[]" for column in HEADER}
    cells.update({"case_id": case_id, "unallocated_budget_usd": "0", "rationale": "Nothing is funded."})
    cells.update({k: compact(v) if isinstance(v, list) else str(v) for k, v in columns.items()})
    return cells


def rows_of(tmp_path, *records):
    path = tmp_path / "rows.csv"
    path.write_bytes(serialise(HEADER, list(records)))
    return load_output(path).rows


@pytest.fixture(scope="module")
def requests_by_id(dataset_dir):
    return {r["case_id"]: r for name in ("marketing_requests.csv", "sample_marketing_requests.csv")
            for r in read_csv(dataset_dir / name)[1]}


def dossier_of(store, case_id):
    dossier = strip_audit(build_dossier(store, case_id))
    return dossier, compute(dossier)


# ---- L3 grounding ------------------------------------------------------------

def proposed(**fields):
    return {"status": "proposed", "comparison_id": None, "arms": ["current opening", "order ahead first"],
            "varied": ["opening scene"], "held_fixed": ["copy"],
            "decision_rule": "Switch if cost per order falls and uninstalls stay at or below 10%.", **fields}


def grounded_case_01(store):
    """case_01 with every number and ID backed: by the request, a record visible at as_of or the row itself."""
    dossier, bundle = dossier_of(store, "case_01")
    creative = {
        "ad_variant_id": "ad_13", "element": "video opening", "reference": f"00:03{DASH}00:04",
        "proposed_change": f"Open with the phone shot shown at 00:03{DASH}00:04.",
        "reason": "Boston video uninstalls of 12% are above the 10% limit.", "source_id": "video-segment_02",
    }
    refs = cited(
        "case_01", "scope_29", "scope_110", "ab-test_01", "delivery_01", "delivery_02", "delivery_03",
        "video-segment_02", "secondary-report_04", "ad_12", "ad_13",
        ad__limit_01="Boston operations cleared up to $55 of additional spend.",
        secondary__report_01="ad_13 in scope_110: seven_day_uninstall_rate 3 of 25.",
    )
    return {
        "allocations_json": [allocation("ad_13", "scope_29", 110), allocation("ad_12", "scope_110", 55)],
        "unallocated_budget_usd": "15",
        "decision_metrics_json": decision_metrics(bundle),
        "creative_recommendations_json": [creative],
        "comparisons_json": analyzed_comparisons(dossier, bundle, {}),
        "evidence_refs_json": refs,
        "rationale": "Fund $110 for ad_13 in scope_29 and $55 for ad_12 in scope_110; $15 of the $180 stays "
                     "unallocated. The Boston video had 6,400 impressions, 168 clicks and 3 uninstalls of 25. "
                     "The Seattle text report settles 2026-06-08 and the Seattle video stands at 3.33%.",
    }


def grounding_of(store, tmp_path, requests_by_id, case_id, columns):
    findings = v1("grounding").check_grounding(
        store, rows_of(tmp_path, record(case_id, **columns)), [requests_by_id[case_id]])
    assert all(f.severity == "warning" and f.case_id == case_id for f in findings), findings
    return findings


def mentions(findings, check, text):
    return [f for f in findings if f.check == check and text in f"{f.message} {f.refs}"]


def test_grounding_accepts_what_the_records_the_request_and_the_row_back(store, tmp_path, requests_by_id):
    assert v1("grounding").CHECKS == ("L3_grounding", "L3_evidence", "L3_claim")
    assert grounding_of(store, tmp_path, requests_by_id, "case_01", grounded_case_01(store)) == []


@pytest.mark.parametrize("column, key", [
    ("rationale", None), ("comparisons_json", "finding"), ("creative_recommendations_json", "reason"),
    ("creative_recommendations_json", "proposed_change"), ("evidence_refs_json", "detail")])
def test_grounding_flags_an_invented_number_in_every_text(store, tmp_path, requests_by_id, column, key):
    columns = grounded_case_01(store)
    if key:
        columns[column][0][key] += " It converts 4747 orders."
    else:
        columns[column] += " It converts 4747 orders."
    findings = grounding_of(store, tmp_path, requests_by_id, "case_01", columns)
    assert mentions(findings, "L3_grounding", "4747")


def test_grounding_derives_only_the_per_arm_cost_and_the_shortfall(store, tmp_path, requests_by_id):
    columns = grounded_case_01(store)
    columns["comparisons_json"].append(
        proposed(estimated_cost_usd=4747, available_for_test_usd=15, fits_budget=False))
    columns["rationale"] += (" A 2-arm test needs $4,747 ($2,373.50 per arm); $15 remains after the rollout, "
                             "$4,732 short.")
    assert grounding_of(store, tmp_path, requests_by_id, "case_01", columns) == []

    columns["rationale"] += " Another $2,400 would cover it."
    findings = grounding_of(store, tmp_path, requests_by_id, "case_01", columns)
    assert mentions(findings, "L3_grounding", "2,400") or mentions(findings, "L3_grounding", "2400")


def test_grounding_does_not_accept_a_number_published_after_as_of(store, tmp_path, requests_by_id):
    hidden = store.lookup("outcome-report_2146")  # 198, reported the day after case_291's cutoff
    assert hidden["count"] == 198 and hidden["reported_on"] > store.request("case_291")["as_of"]
    columns = {"evidence_refs_json": cited("case_291"), "rationale": "The next report counts 198 orders."}
    findings = grounding_of(store, tmp_path, requests_by_id, "case_291", columns)
    assert mentions(findings, "L3_grounding", "198")


@pytest.mark.parametrize("named, also_cited", [
    ("outcome-report_06", False),  # visible, but the row does not cite it
    ("secondary-report_05", True),  # cited, but published after as_of
    ("delivery_99999", False)])  # no such record
def test_grounding_flags_an_id_that_is_uncited_or_not_visible(store, tmp_path, requests_by_id, named, also_cited):
    columns = grounded_case_01(store)
    columns["rationale"] += f" See {named}."
    if also_cited:
        columns["evidence_refs_json"] += cited(named)
    findings = grounding_of(store, tmp_path, requests_by_id, "case_01", columns)
    assert mentions(findings, "L3_grounding", named)


def test_grounding_derives_the_rate_after_one_more_bad_event(store, tmp_path, requests_by_id):
    columns = grounded_case_01(store)  # ad_13 in scope_29: 1 uninstall of 30, so one more makes 6.67%
    columns["rationale"] += " One more uninstall would take ad_13 in scope_29 to 6.67%."
    assert grounding_of(store, tmp_path, requests_by_id, "case_01", columns) == []

    columns["rationale"] += " Two more would take it to 6.99%."
    assert mentions(grounding_of(store, tmp_path, requests_by_id, "case_01", columns), "L3_grounding", "6.99")


@pytest.mark.parametrize("sentence, flagged", [
    (" Ad 13 beats ad 12.", None), (" Ads 12 and 13 both ran.", None),
    (" Ad 99999 beats ad 12.", "ad_99999"), (" Ads 12 and 99999 both ran.", "ad_99999")])
def test_grounding_reads_an_ad_number_in_prose_as_the_ad(store, tmp_path, requests_by_id, sentence, flagged):
    columns = grounded_case_01(store)
    columns["rationale"] += sentence
    findings = grounding_of(store, tmp_path, requests_by_id, "case_01", columns)
    assert mentions(findings, "L3_grounding", flagged) if flagged else findings == []


@pytest.mark.parametrize("sentence, flagged", [
    (" It had the most clicks per 100 starts.", None), (" It cost more per 1,000 views.", None),
    (" Delivery 1 ran it.", None), (" Delivery 99999 ran it.", "delivery_99999"),
    (" Outcomes rose 100 percent.", "100")])
def test_grounding_tells_units_and_delivery_names_from_figures(store, tmp_path, requests_by_id, sentence, flagged):
    columns = grounded_case_01(store)
    columns["rationale"] += sentence
    findings = grounding_of(store, tmp_path, requests_by_id, "case_01", columns)
    assert mentions(findings, "L3_grounding", flagged) if flagged else findings == []


def test_grounding_takes_a_loss_written_as_its_size():
    assert v1("grounding")._backed("35.25", {-35.25})
    assert not v1("grounding")._backed("35.26", {-35.25})


@pytest.mark.parametrize("stamp, flagged", [("00:07.5", False), ("09:59", True)])
def test_grounding_lets_a_recommendation_point_into_the_video_of_its_ad(store, tmp_path, requests_by_id,
                                                                        stamp, flagged):
    """ad_41 never ran in case_618, so no delivery segment covers its video; the file itself does."""
    creative = {"ad_variant_id": "ad_41", "element": "video opening", "reference": stamp,
                "proposed_change": "Show the workflow earlier.", "reason": "To test it.", "source_id": "ad_41"}
    columns = {"evidence_refs_json": cited("case_618", "ad_41"), "creative_recommendations_json": [creative]}
    findings = grounding_of(store, tmp_path, requests_by_id, "case_618", columns)
    assert bool(mentions(findings, "L3_grounding", "stretch of video")) is flagged


def test_grounding_recomputes_the_forecast_from_the_accepted_booking_price(store, tmp_path, requests_by_id):
    """ad_128 in scope_475: floor(160 x 242 / 1059.52) = 36 orders; 36 x (7.55 - 0.65) - 160 = 88.40."""
    def term(kind, value):
        return {"kind": kind, "ad_id": "ad_128", "scope_id": "scope_475", "value": value}

    traces = {"case_291": {"terms": [term("booking_price", 160), term("outcome_value", 7.55)]}}
    columns = {"evidence_refs_json": cited("case_291"),
               "rationale": "The forecast nets $88.40 on this booking; its history returned 0.576 per dollar."}
    rows = rows_of(tmp_path, record("case_291", **columns))
    requests = [requests_by_id["case_291"]]

    def flagged(**given):
        return mentions(v1("grounding").check_grounding(store, rows, requests, **given), "L3_grounding", "88.40")

    assert flagged()
    assert not flagged(traces=traces)
    assert not mentions(v1("grounding").check_grounding(store, rows, requests, traces=traces), "L3_grounding", "0.576")


@pytest.mark.parametrize("sentence, randomised, flagged", [
    (" The new opening caused the extra orders.", False, True),
    (" The phone shot drove more orders.", False, True),
    (" The phone shot drove more orders.", True, False),
    (" The records do not show that the opening caused the difference.", False, False),
    (" A split test would show which edit drove the gain.", False, False),
    (" It projects 15 attended drives.", False, False)])
def test_a_causal_claim_needs_a_randomised_comparison(store, tmp_path, requests_by_id, sentence, randomised, flagged):
    columns = grounded_case_01(store)  # its analyzed comparison is the randomised ab-test_01
    columns["rationale"] += sentence
    if not randomised:
        columns["comparisons_json"] = []
    findings = grounding_of(store, tmp_path, requests_by_id, "case_01", columns)
    assert bool([f for f in findings if f.check == "L3_claim"]) is flagged


def test_evidence_needs_a_delivery_of_every_funded_placement(store, tmp_path, requests_by_id):
    columns = {
        "allocations_json": [allocation("ad_13", "scope_29", 110)], "unallocated_budget_usd": "70",
        # delivery_01 is the same ad in the other scope, so it does not support this placement
        "evidence_refs_json": cited("case_01", "scope_29", "delivery_01", "outcome-report_06"),
    }
    findings = grounding_of(store, tmp_path, requests_by_id, "case_01", columns)
    named = [f"{f.message} {f.refs}" for f in findings if f.check == "L3_evidence"]
    assert len(named) == 1 and "ad_13" in named[0] and "scope_29" in named[0]

    columns["evidence_refs_json"] += cited("delivery_03")
    assert grounding_of(store, tmp_path, requests_by_id, "case_01", columns) == []


@pytest.mark.parametrize("left_out", ["ab-test_01", "delivery_02"])
def test_evidence_needs_the_comparison_and_a_delivery_of_each_arm(store, tmp_path, requests_by_id, left_out):
    dossier, bundle = dossier_of(store, "case_01")
    complete = ["case_01", "ab-test_01", "delivery_01", "delivery_02", "ad_12", "ad_13"]
    columns = {"comparisons_json": analyzed_comparisons(dossier, bundle, {}),
               "evidence_refs_json": cited(*complete)}
    assert grounding_of(store, tmp_path, requests_by_id, "case_01", columns) == []

    columns["evidence_refs_json"] = cited(*(i for i in complete if i != left_out))
    findings = grounding_of(store, tmp_path, requests_by_id, "case_01", columns)
    assert mentions(findings, "L3_evidence", "ab-test_01")


# ---- L4: what a comparison says ----------------------------------------------

def recompute_errors(store, tmp_path, requests_by_id, *records):
    rows = rows_of(tmp_path, *records)
    findings = check_recompute(store, rows, [requests_by_id[r.case_id] for r in rows])
    return [f for f in findings if f.check == "L4_recompute" and f.severity == "error"]


def test_every_comparison_code_writes_recomputes_cleanly(store, tmp_path, requests_by_id):
    written = {}
    for case_id in store.case_ids("all"):
        dossier, bundle = dossier_of(store, case_id)
        if dossier["ab_tests"]:
            written[case_id] = analyzed_comparisons(dossier, bundle, {})
    assert len(written) > 50 and any("not pooled" in c["finding"] for items in written.values() for c in items)
    records = [record(case_id, comparisons_json=items) for case_id, items in written.items()]
    assert recompute_errors(store, tmp_path, requests_by_id, *records) == []

    # case_52, arm_02 is not pooled: what it says about one of its deliveries is checked too
    text = written["case_52"][0]["finding"]
    assert "delivery_622: $211.32 spent, 24 outcomes" in text
    written["case_52"][0]["finding"] = text.replace("24 outcomes", "25 outcomes")
    errors = recompute_errors(store, tmp_path, requests_by_id,
                              record("case_52", comparisons_json=written["case_52"]))
    assert errors


@pytest.mark.parametrize("before, after", [
    ("$72 spent, 12 outcomes", "$73 spent, 12 outcomes"),  # spend
    ("$72 spent, 8 outcomes", "$72 spent, 12 outcomes"),  # arm_02 given arm_01's count
    ("rate 12% (3 of 25)", "rate 14% (3 of 25)"),  # secondary percent
    ("misses the 10% limit", "meets the 10% limit"),  # verdict
    (None, None),  # arm_02 left out of the finding
], ids=["spend", "outcomes", "percent", "verdict", "arm-omitted"])
def test_a_wrong_or_missing_arm_in_a_finding_is_an_error(store, tmp_path, requests_by_id, before, after):
    dossier, bundle = dossier_of(store, "case_01")
    [comparison] = analyzed_comparisons(dossier, bundle, {})
    finding = comparison["finding"]
    if before:
        assert before in finding
        changed = finding.replace(before, after, 1)
    else:
        changed = finding.split(" arm_02 ")[0] + " The arms were randomised."
    errors = recompute_errors(store, tmp_path, requests_by_id,
                              record("case_01", comparisons_json=[{**comparison, "finding": changed}]))
    assert errors and all("arm" in f"{f.message} {f.refs}" for f in errors)


@pytest.mark.parametrize("cost, available, fits, wrong", [
    (10, 15, True, False), (40, 15, False, False), (15, 15, True, False),
    (10, 180, True, True),  # ignores the $165 rollout
    (40, 15, True, True), (10, 15, False, True)])
def test_test_money_is_recomputed_from_the_allocations(store, tmp_path, requests_by_id, cost, available, fits,
                                                      wrong):
    test = proposed(estimated_cost_usd=cost, available_for_test_usd=available, fits_budget=fits)
    funded = [allocation("ad_13", "scope_29", 110), allocation("ad_12", "scope_110", 55)]
    errors = recompute_errors(store, tmp_path, requests_by_id, record(
        "case_01", allocations_json=funded, unallocated_budget_usd="15", comparisons_json=[test]))
    assert bool(errors) is wrong, errors


@pytest.mark.parametrize("rule, wrong", [
    ("Switch if uninstalls stay at or below 10%.", False),
    ("Switch if uninstalls stay at or below 10.0 %.", False),
    ("Switch if cost per order falls.", True),
    ("Switch after 10 days if cost per order falls.", True),
    ("Switch if uninstalls stay below 110%.", True)])
def test_a_decision_rule_must_state_the_secondary_limit(store, tmp_path, requests_by_id, rule, wrong):
    errors = recompute_errors(store, tmp_path, requests_by_id,
                              record("case_01", comparisons_json=[proposed(decision_rule=rule)]))
    assert bool(errors) is wrong, errors


# ---- T1: the booking terms ---------------------------------------------------

def term(kind, **fields):
    """As a trace file holds it."""
    fields.setdefault("source_id", "ad-limit_01")
    return json.loads(json.dumps(asdict(Term(kind=kind, quote="as written", **fields))))


BOTH_FUNDED = [allocation("ad_13", "scope_29", 110), allocation("ad_12", "scope_110", 55)]
PAIR = {"ad_id": "ad_13", "scope_id": "scope_29"}


def audit(tmp_path, requests_by_id, terms, funded=BOTH_FUNDED, media_checks=()):
    rows = rows_of(tmp_path, record("case_01", allocations_json=funded))
    traces = {"case_01": {"case_id": "case_01", "terms": terms, "media_checks": list(media_checks)}}
    findings = v1("terms_audit").check_terms(rows, [requests_by_id["case_01"]], traces)
    assert all((f.case_id, f.check, f.severity) == ("case_01", "T1_terms", "error") for f in findings), findings
    return findings


@pytest.mark.parametrize("terms, funded, broken", [
    ([term("booking_price", value=100, **PAIR)], BOTH_FUNDED, True),
    ([term("booking_price", value=110, **PAIR)], BOTH_FUNDED, False),
    ([term("booking_price", value=70, scope_id="scope_29"), term("booking_price", value=110, **PAIR)],
     BOTH_FUNDED, False),  # the price stated for the pair is the one that binds
    ([term("shared_cap", ad_ids=("ad_12", "ad_13"), value=150)], BOTH_FUNDED, True),
    ([term("shared_cap", ad_ids=("ad_12", "ad_13"), value=165)], BOTH_FUNDED, False),
    ([term("max_bookings", count=1)], BOTH_FUNDED, True),
    ([term("max_bookings", count=2)], BOTH_FUNDED, False),
    ([term("max_bookings", count=1, **PAIR)], BOTH_FUNDED, False),  # about one booking, not the plan
    ([term("no_rollout", source_id="case_01")], BOTH_FUNDED, True),
    ([term("no_rollout", source_id="case_01")], [], False),
], ids=["price-broken", "price-kept", "price-specific", "cap-broken", "cap-kept", "count-broken", "count-kept",
        "count-one-pair", "no-rollout-broken", "no-rollout-kept"])
def test_a_plan_that_breaks_a_term_is_an_error(tmp_path, requests_by_id, terms, funded, broken):
    assert v1("terms_audit").CHECKS == ("T1_terms",)
    assert bool(audit(tmp_path, requests_by_id, terms, funded)) is broken


@pytest.mark.parametrize("checks, broken", [
    ([], True),
    ([{**PAIR, "meets": None}], True),
    ([{**PAIR, "meets": False}], True),
    ([{"ad_id": "ad_13", "scope_id": "scope_110", "meets": True}], True),  # another placement's check
    ([{**PAIR, "meets": True}], False),
], ids=["no-check", "unknown", "failed", "other-scope", "passed"])
def test_a_creative_condition_needs_a_passed_media_check(tmp_path, requests_by_id, checks, broken):
    condition = term("creative_condition", text="the cup is visible", **PAIR)
    assert bool(audit(tmp_path, requests_by_id, [condition], media_checks=checks)) is broken


def test_a_case_without_a_trace_is_one_warning(tmp_path, requests_by_id):
    rows = rows_of(tmp_path, record("case_01", allocations_json=BOTH_FUNDED))
    findings = v1("terms_audit").check_terms(rows, [requests_by_id["case_01"]], {})
    assert [(f.case_id, f.check, f.severity) for f in findings] == [("case_01", "T1_terms", "warning")]


# ---- L5: the sample score ----------------------------------------------------

def scored(store, dataset_dir, tmp_path, edit=None):
    """The reference against an LF copy of itself, after `edit` has changed it."""
    reference = dataset_dir / "sample_output.csv"
    header, rows = read_csv(reference)
    if edit:
        edit({r["case_id"]: r for r in rows})
    ours = tmp_path / "ours.csv"
    ours.write_bytes(serialise(header, rows))
    return v1("sample_score").score(store, ours, reference)


def change(row, column, edit):
    data = json.loads(row[column])
    edit(data)
    row[column] = compact(data)


def test_the_reference_scored_against_itself_is_perfect(store, dataset_dir, tmp_path):
    reference = dataset_dir / "sample_output.csv"
    assert b"\r\n" in reference.read_bytes()
    itself = v1("sample_score").score(store, reference, reference)
    assert set(itself) == {"cases", "disagreements", *SCORE_RATES}
    assert itself["cases"] == 37 and itself["disagreements"] == []
    assert [itself[name] for name in SCORE_RATES] == [1.0] * len(SCORE_RATES)
    assert scored(store, dataset_dir, tmp_path) == itself  # line endings are not a difference


def another_amount(rows):
    change(rows["case_01"], "allocations_json", lambda a: a[0].update(allocation_usd=40))
    rows["case_01"]["unallocated_budget_usd"] = "30"


def a_missing_pair(rows):
    change(rows["case_07"], "allocations_json", lambda a: a.pop())


def an_extra_pair(rows):
    change(rows["case_03"], "allocations_json", lambda a: a.append(allocation("ad_99", "scope_999", 10)))


def a_lost_comparison(rows):
    rows["case_32"]["comparisons_json"] = "[]"


def another_timestamp(rows):
    before = f"00:03{DASH}00:04"
    assert before in rows["case_01"]["creative_recommendations_json"]
    for column, cell in rows["case_01"].items():
        rows["case_01"][column] = cell.replace(before, f"00:05{DASH}00:07")


@pytest.mark.parametrize("edit, case_id, lower, unchanged", [
    (another_amount, "case_01", ("amount_match", "unallocated_match"),
     ("pair_precision", "pair_recall", "funded_set_exact", "comparison_status_match", "timestamp_match")),
    (a_missing_pair, "case_07", ("pair_recall", "funded_set_exact"),
     ("pair_precision", "unallocated_match", "comparison_status_match", "timestamp_match")),
    (an_extra_pair, "case_03", ("pair_precision", "funded_set_exact"),
     ("pair_recall", "unallocated_match", "comparison_status_match", "timestamp_match")),
    (a_lost_comparison, "case_32", ("comparison_status_match",),
     ("pair_precision", "pair_recall", "amount_match", "unallocated_match", "funded_set_exact", "timestamp_match")),
    (another_timestamp, "case_01", ("timestamp_match",),
     ("pair_precision", "pair_recall", "amount_match", "unallocated_match", "funded_set_exact",
      "comparison_status_match")),
], ids=["amount", "missing-pair", "extra-pair", "comparison", "timestamp"])
def test_a_difference_lowers_its_own_rate_and_is_listed(store, dataset_dir, tmp_path, edit, case_id, lower,
                                                        unchanged):
    result = scored(store, dataset_dir, tmp_path, edit)
    assert all(0 <= result[name] < 1 for name in lower), result
    assert all(result[name] == 1.0 for name in unchanged), result
    assert {d["case_id"] for d in result["disagreements"]} == {case_id}
    assert all(set(d) == {"case_id", "what", "ours", "reference"} for d in result["disagreements"])


def test_an_amount_within_a_dollar_still_matches(store, dataset_dir, tmp_path):
    def cents(rows):
        change(rows["case_01"], "allocations_json", lambda a: a[0].update(allocation_usd=55.5))
        rows["case_01"]["unallocated_budget_usd"] = "14.5"

    result = scored(store, dataset_dir, tmp_path, cents)
    assert [result[name] for name in SCORE_RATES] == [1.0] * len(SCORE_RATES) and result["disagreements"] == []


# ---- the report files --------------------------------------------------------

def refuse_live_client(*args, **kwargs):
    raise AssertionError("a test built a live model client")


def dry_run(dataset_dir, runs_dir, run_id, *flags):
    from main import main as agent

    with pytest.MonkeyPatch.context() as patch:  # module fixtures run outside the suite's offline fixture
        patch.setenv("CAMPAIGN_AGENT_OFFLINE", "1")
        for name in ("OUTPUT_PATH", "RUNS_DIR"):
            patch.delenv(name, raising=False)
        patch.setattr(env, "_read_env_file", lambda path: {})
        patch.setattr(OpenAIBackend, "__init__", refuse_live_client)
        assert agent(["--dry-run", "--dataset-dir", str(dataset_dir), "--runs-dir", str(runs_dir),
                      "--run-id", run_id, *flags]) == 0
    return runs_dir / run_id


@pytest.fixture(scope="module")
def sample_run(dataset_dir, tmp_path_factory):
    requests = dataset_dir / "sample_marketing_requests.csv"
    return dry_run(dataset_dir, tmp_path_factory.mktemp("runs"), "samples", "--requests", str(requests))


@pytest.fixture
def shipped_reports_untouched():
    def contents():
        return [p.read_bytes() if p.is_file() else None for p in SHIPPED_REPORTS]

    before = contents()
    yield
    assert contents() == before, "a test wrote into code/evaluation"


def build_report(dataset_dir, tmp_path, run_dir, requests):
    """(exit code, evaluation.md, usage_report.md) for the run's own output.csv."""
    from evaluation.main import main as evaluator

    target = tmp_path / "report"
    code = evaluator(["--dataset-dir", str(dataset_dir), "--runs-dir", str(tmp_path / "eval-runs"),
                      "--output", str(run_dir / "output.csv"), "--requests", str(requests),
                      "--report", "--traces", str(run_dir), "--report-dir", str(target)])
    return (code, (target / "evaluation.md").read_text(encoding="utf-8"),
            (target / "usage_report.md").read_text(encoding="utf-8"))


def case_table(text):
    """{case_id: (verdict, checks failed, note, steps)}, one entry per table row."""
    found = []
    for line in text.splitlines():
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
        if len(cells) == 5 and re.fullmatch(r"case_\d+", cells[0]) and cells[1] in ("PASS", "WARN", "FAIL"):
            found.append(cells)
    assert len(found) == len({c[0] for c in found}), "a case has two rows"
    return {c[0]: tuple(c[1:]) for c in found}


def trace_path(run_dir, case_id):
    return run_dir / "cases" / f"{case_id}.json"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def test_report_gives_one_verdict_per_case_with_the_checks_that_failed(
        dataset_dir, tmp_path, sample_run, shipped_reports_untouched):
    requests = dataset_dir / "sample_marketing_requests.csv"
    run_dir = shutil.copytree(sample_run, tmp_path / "run")
    header, rows = read_csv(run_dir / "output.csv")
    by_case = {r["case_id"]: r for r in rows}
    budgets = {r["case_id"]: r["budget_usd"] for r in read_csv(requests)[1]}
    for case_id in ("case_02", "case_03", "case_05"):  # nothing funded and no record named in any text
        by_case[case_id].update(allocations_json="[]", unallocated_budget_usd=budgets[case_id],
                                evidence_refs_json=compact(cited(case_id)), rationale="Nothing is funded.")
    by_case["case_03"]["rationale"] = "It converts 4747 orders."
    by_case["case_04"]["comparisons_json"] = compact([{
        "status": "analyzed", "comparison_id": "ab-test|01", "arms": [], "varied": [], "held_fixed": [],
        "finding": "No such test."}])
    (run_dir / "output.csv").write_bytes(serialise(header, rows))

    assert by_case["case_01"]["allocations_json"] != "[]"
    for case_id, edited in by_case.items():
        trace = read_json(trace_path(run_dir, case_id))
        trace["final_row"] = edited
        write_json(trace_path(run_dir, case_id), trace)
    funded = read_json(trace_path(run_dir, "case_01"))
    funded["terms"] = [term("no_rollout", source_id="case_01")]
    write_json(trace_path(run_dir, "case_01"), funded)
    trace_path(run_dir, "case_05").unlink()

    code, text, _ = build_report(dataset_dir, tmp_path, run_dir, requests)
    table = case_table(text)
    assert code == 1 and sorted(table) == sorted(budgets)
    assert table["case_02"][0] == "PASS"
    assert table["case_03"][0] == "WARN" and "L3_grounding" in table["case_03"][1]
    assert table["case_05"][0] == "WARN" and "T1_terms" in table["case_05"][1]
    assert table["case_01"][0] == "FAIL" and "T1_terms" in table["case_01"][1]
    assert table["case_04"][0] == "FAIL" and "I9_comparison_ref" in table["case_04"][1]
    steps = table["case_02"][3]
    assert "draft" in steps and re.search(r"spec|planner|\b2\b", steps), steps

    head = text[:re.search(r"^\|\s*case_\d+", text, re.MULTILINE).start()]
    verdicts = Counter(row[0] for row in table.values())
    for verdict in ("PASS", "WARN", "FAIL"):
        assert verdict in head and re.search(rf"(?<![\w.]){verdicts[verdict]}(?![\w])", head), (verdict, head)
    assert re.search(r"^#+\s*Known limitations", text, re.MULTILINE | re.IGNORECASE)


def test_usage_report_adds_up_the_traces_and_summary(dataset_dir, tmp_path, sample_run, shipped_reports_untouched):
    """The dry run's calls are replaced by priced ones, so that every figure can only come from the run folder."""
    requests = dataset_dir / "sample_marketing_requests.csv"
    run_dir = shutil.copytree(sample_run, tmp_path / "run")
    case_ids = [r["case_id"] for r in read_csv(requests)[1]]

    def call(purpose, model, tokens_in, tokens_out, cost, cached=False):
        return {"purpose": purpose, "model": model, "prompt_version": f"{purpose}.v1", "input_tokens": tokens_in,
                "output_tokens": tokens_out, "cost_usd": cost, "latency_ms": 5, "cached": cached, "attempt": 1}

    for index, case_id in enumerate(case_ids):
        trace = read_json(trace_path(run_dir, case_id))
        trace["llm_calls"] = [call("spec", "dry/text", 1000, 10, 0.005),
                              call("planner", "dry/text", 2000, 20, 0.015, cached=index == 10)]
        if index < 3:  # three dear cases: 34 cost $0.02 and 3 cost $0.39, so mean $0.05 and p95 $0.39
            trace["llm_calls"].append(call("media_check", "dry/vision", 500, 5, 0.37))
        write_json(trace_path(run_dir, case_id), trace)
    summary = read_json(run_dir / "summary.json")
    summary.update(calls=77, calls_by_purpose={"spec": 37, "planner": 37, "media_check": 3},
                   calls_by_model={"dry/text": 74, "dry/vision": 3}, cached_calls=1, vision_calls=3,
                   input_tokens=112500, output_tokens=1125, cost_usd=1.85, wall_seconds=4321.0)
    write_json(run_dir / "summary.json", summary)

    _, _, usage = build_report(dataset_dir, tmp_path, run_dir, requests)
    plain = usage.replace(",", "")

    def stated(number, label=""):
        lines = [line for line in plain.splitlines() if label.lower() in line.lower()]
        return any(re.search(rf"(?<![\w.]){number}(?!\.?\d)", line) for line in lines)

    assert "dry/text" in usage and "dry/vision" in usage
    assert stated(37, "spec") and stated(37, "planner") and stated(3, "media_check")
    assert stated(112500) and stated(1125)
    assert stated(r"1\.850*") and stated(r"0\.050*") and stated(r"0\.390*"), usage  # total, mean, p95
    assert stated(1, "cache") and stated(3, "vision") and stated(r"4321(?:\.0+)?"), usage


def test_report_renders_all_500_rows_of_a_dry_run(dataset_dir, tmp_path, shipped_reports_untouched):
    run_dir = dry_run(dataset_dir, tmp_path / "runs", "full")
    requests = dataset_dir / "marketing_requests.csv"
    code, text, usage = build_report(dataset_dir, tmp_path, run_dir, requests)
    wanted = [r["case_id"] for r in read_csv(requests)[1]]
    table = case_table(text)
    assert code == 0 and len(wanted) == 500 and sorted(table) == sorted(wanted)
    assert not [case_id for case_id, row in table.items() if row[0] == "FAIL"]
    assert "Known limitations" in text and "dry/text" in usage


# ---- silent passes found by review ------------------------------------------

def test_a_trace_that_did_not_write_the_row_is_an_error(tmp_path, requests_by_id):
    rows = rows_of(tmp_path, record("case_01", allocations_json=BOTH_FUNDED, unallocated_budget_usd="15"))
    same = {"case_id": "case_01", "final_row": dict(rows[0].cells), "terms": []}
    other = {**same, "final_row": {**rows[0].cells, "unallocated_budget_usd": "180"}}
    check = v1("terms_audit").check_terms
    assert check(rows, [requests_by_id["case_01"]], {"case_01": same}) == []
    findings = check(rows, [requests_by_id["case_01"]], {"case_01": other})
    assert [(f.check, f.severity) for f in findings] == [("T1_terms", "error")]


@pytest.mark.parametrize("count, broken", [(20, True), (8, False)])
def test_a_funded_placement_must_have_the_outcomes_a_term_asks_for(tmp_path, requests_by_id, count, broken):
    metrics = [{"ad_variant_id": "ad_13", "scope": {"scope_id": "scope_29"}, "qualifying_outcomes": 15}]
    rows = rows_of(tmp_path, record("case_01", allocations_json=[allocation("ad_13", "scope_29", 110)],
                                    decision_metrics_json=metrics))
    traces = {"case_01": {"case_id": "case_01", "terms": [term("min_confirmed_outcomes", count=count)]}}
    findings = v1("terms_audit").check_terms(rows, [requests_by_id["case_01"]], traces)
    assert [f.severity for f in findings] == (["error"] if broken else [])


@pytest.mark.parametrize("sentence, assignment, flagged", [
    (" The phone shot drove more orders.", "Customers were not randomised between the two.", True),
    (" The phone shot drove more orders, which is why it is funded.", None, True),
    (" It is unclear which edit drove the gain.", None, False)])
def test_a_causal_claim_is_excused_only_by_a_randomised_test(store, tmp_path, requests_by_id, sentence,
                                                             assignment, flagged):
    columns = grounded_case_01(store)
    columns["rationale"] += sentence
    if assignment is None:
        if "unclear" in sentence or "which is why" in sentence:
            columns["comparisons_json"] = []
    findings = v1("grounding")._check_claims(
        rows_of(tmp_path, record("case_01", **columns))[0],
        {"ab_tests": [{"comparison_id": "ab-test_01",
                       "arms": [{"arm_id": "arm_01", "assignment_method": assignment or "Drawn at random."},
                                {"arm_id": "arm_02", "assignment_method": assignment or "Drawn at random."}]}]})
    assert bool(findings) is flagged


@pytest.mark.parametrize("sentence, flagged", [
    (" It ran again on June 6.", None), (" It ran again on 6 Jun 2026.", None),
    (" It costs $7 more.", "$7"), (" The rate rose 29%.", "29%")])
def test_a_date_part_or_a_count_does_not_back_money_or_a_rate(store, tmp_path, requests_by_id, sentence, flagged):
    columns = grounded_case_01(store)
    columns["rationale"] += sentence
    findings = grounding_of(store, tmp_path, requests_by_id, "case_01", columns)
    assert mentions(findings, "L3_grounding", flagged) if flagged else findings == []


def test_a_file_level_error_fails_every_case(store, dataset_dir, tmp_path, requests_by_id):
    from evaluation.main import review, summarise

    path = tmp_path / "rows.csv"
    path.write_bytes(serialise(["case_id", "allocations"], [{"case_id": "case_01", "allocations": "[]"}]))
    requests = [requests_by_id["case_01"]]
    summary = summarise(review(store, path, requests), requests)
    assert summary["file_errors"] and summary["cases_passing"] == 0


def test_nothing_to_compare_is_not_agreement(store, dataset_dir, tmp_path):
    reference = dataset_dir / "sample_output.csv"
    empty = tmp_path / "ours.csv"
    empty.write_bytes(serialise(read_csv(reference)[0], []))
    result = v1("sample_score").score(store, empty, reference)
    assert result["pair_precision"] is None and result["amount_match"] is None
    assert result["comparison_status_match"] == 0 and result["funded_set_exact"] == 0


def test_a_named_sample_file_that_is_missing_stops_the_report(dataset_dir, tmp_path, capsys):
    from evaluation.main import main as evaluator

    code = evaluator(["--dataset-dir", str(dataset_dir), "--output", str(dataset_dir / "sample_output.csv"),
                      "--requests", str(dataset_dir / "sample_marketing_requests.csv"), "--profile", "reference",
                      "--runs-dir", str(tmp_path), "--samples", str(tmp_path / "nope.csv")])
    assert code == 2 and "nope.csv" in capsys.readouterr().err


def test_a_check_that_did_not_run_is_said_so(store, dataset_dir, tmp_path, capsys):
    from evaluation.main import main as evaluator

    evaluator(["--dataset-dir", str(dataset_dir), "--output", str(dataset_dir / "sample_output.csv"),
               "--requests", str(dataset_dir / "sample_marketing_requests.csv"), "--profile", "reference",
               "--runs-dir", str(tmp_path)])
    printed = capsys.readouterr().out
    assert re.search(r"T1_terms\s+not run", printed) and re.search(r"L3_grounding\s+not run", printed)


def test_the_usage_report_says_what_was_answered_from_the_cache(tmp_path):
    report = v1("report")
    call = {"purpose": "spec", "model": "openai/x", "input_tokens": 10, "output_tokens": 5, "cost_usd": 0.5}
    traces = {"case_01": {"llm_calls": [{**call, "cached": True}, {**call, "cached": False}]}}
    text = report._usage(traces, [{"case_id": "case_01"}], {})
    assert "--no-cache" not in text and "wall time: not recorded" in text
    assert "cache hits): 1" in text and "billed by this run: $0.5000" in text

    text = report._usage({"case_01": {"llm_calls": [{**call, "cached": False}]}}, [{"case_id": "case_01"}],
                         {"wall_seconds": 3})
    assert "No call was answered from the cache" in text and "wall time: 3 s" in text


@pytest.mark.parametrize("before, after", [("arm_01 (", "arm_01 ("), ("arm_01 (", "arm_01: ("),
                                           ("arm_01 (", "Arm one (")])
def test_arm_figures_that_cannot_be_read_are_not_called_verified(store, tmp_path, requests_by_id, before, after):
    dossier, bundle = dossier_of(store, "case_01")
    items = analyzed_comparisons(dossier, bundle, {})
    items[0]["finding"] = items[0]["finding"].replace(before, after).replace("arm_02 (", "arm_02: (" if after != before
                                                                             else "arm_02 (")
    rows = rows_of(tmp_path, record("case_01", comparisons_json=items))
    found = [f for f in check_recompute(store, rows, [requests_by_id["case_01"]]) if f.check == "L4_recompute"]
    assert bool(found) is (before != after), found


def test_a_wrong_cost_per_outcome_in_a_finding_is_an_error(store, tmp_path, requests_by_id):
    dossier, bundle = dossier_of(store, "case_01")
    items = analyzed_comparisons(dossier, bundle, {})
    assert "$6 per outcome" in items[0]["finding"]
    items[0]["finding"] = items[0]["finding"].replace("$6 per outcome", "$9 per outcome", 1)
    errors = recompute_errors(store, tmp_path, requests_by_id, record("case_01", comparisons_json=items))
    assert any("9" in e.message and "arm_01" in e.message for e in errors), errors


def test_a_wrong_net_value_in_a_finding_is_an_error(store, tmp_path, requests_by_id):
    for case_id in store.case_ids("all"):
        dossier, bundle = dossier_of(store, case_id)
        request = dossier["request"]
        if not (dossier["ab_tests"] and request["objective"] == "net_value" and request["outcome_value_usd"]):
            continue
        items = analyzed_comparisons(dossier, bundle, {})
        stated = re.search(r"net value -?\$[\d,.]*\d", items[0]["finding"])
        if not stated:
            continue
        items[0]["finding"] = items[0]["finding"].replace(stated.group(), "net value $987654", 1)
        errors = recompute_errors(store, tmp_path, requests_by_id, record(case_id, comparisons_json=items))
        assert any("987654" in e.message for e in errors), errors
        return
    pytest.skip("no test of this kind states a net value")


@pytest.mark.parametrize("column, items", [
    ("comparisons_json", [{"status": "analyzed", "comparison_id": ["ab-test_01"], "arms": 2, "finding": "x"}]),
    ("comparisons_json", [{"status": "proposed", "arms": 2, "estimated_cost_usd": "5", "decision_rule": 7}]),
    ("creative_recommendations_json", [{"ad_variant_id": ["ad_13"], "source_id": {"a": 1}, "reference": 3}]),
    ("allocations_json", [{"ad_variant_id": ["ad_13"], "scope": {"scope_id": ["scope_29"]},
                           "allocation_usd": "55"}]),
    ("evidence_refs_json", [{"source_id": ["case_01"], "detail": 4}]),
    ("decision_metrics_json", [{"ad_variant_id": ["ad_13"], "scope": {"scope_id": ["scope_29"]}}]),
])
def test_a_malformed_row_is_reported_and_does_not_stop_the_evaluator(store, tmp_path, requests_by_id, column, items):
    from evaluation.main import review

    path = tmp_path / "rows.csv"
    path.write_bytes(serialise(HEADER, [record("case_01", **{column: items})]))
    traces = {"case_01": {"case_id": "case_01", "terms": []}}
    findings = review(store, path, [requests_by_id["case_01"]], traces=traces)
    assert any(f.severity == "error" for f in findings)


def test_a_number_after_a_list_of_ads_is_still_a_figure(store, tmp_path, requests_by_id):
    columns = grounded_case_01(store)
    columns["rationale"] += " For ads 12 and 13, 777 orders."
    findings = grounding_of(store, tmp_path, requests_by_id, "case_01", columns)
    assert mentions(findings, "L3_grounding", "777") and not mentions(findings, "L3_grounding", "ad_777")


def test_a_broken_trace_file_is_said_plainly(dataset_dir, tmp_path, capsys):
    from evaluation.main import main as evaluator

    run = tmp_path / "run"
    (run / "cases").mkdir(parents=True)
    (run / "cases" / "case_01.json").write_text('{"case_id": "case', encoding="utf-8")
    code = evaluator(["--dataset-dir", str(dataset_dir), "--output", str(dataset_dir / "sample_output.csv"),
                      "--requests", str(dataset_dir / "sample_marketing_requests.csv"), "--runs-dir", str(tmp_path),
                      "--traces", str(run)])
    assert code == 2 and "case_01.json" in capsys.readouterr().err


def test_a_trace_of_a_failed_case_cannot_vouch_for_its_terms(tmp_path, requests_by_id):
    rows = rows_of(tmp_path, record("case_01", allocations_json=BOTH_FUNDED))
    traces = {"case_01": {"case_id": "case_01", "error": "the planner failed"}}
    findings = v1("terms_audit").check_terms(rows, [requests_by_id["case_01"]], traces)
    assert [(f.check, f.severity) for f in findings] == [("T1_terms", "warning")]


def test_an_amount_that_is_not_a_number_does_not_stop_the_sample_score(store, dataset_dir, tmp_path):
    def text_amount(rows):
        change(rows["case_01"], "allocations_json", lambda a: a[0].update(allocation_usd="55"))

    assert scored(store, dataset_dir, tmp_path, text_amount)["pair_recall"] < 1
