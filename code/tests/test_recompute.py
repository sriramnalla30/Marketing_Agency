"""Phase 2: L4 recomputes every decision metric from the store, and mutations prove it bites."""
import json
from collections import Counter

import pytest

from campaign_agent.data.store import read_csv
from evaluation.contract import OutputRow
from evaluation.main import evaluate, main, summarise
from evaluation.mutations import MUTATIONS, build_mutation, serialise
from evaluation.recompute import check_recompute

NEW = [m for m in MUTATIONS if m.expected in ("L4", "I9")]  # none of the first eleven expects either


@pytest.fixture(scope="module")
def sample(dataset_dir):
    """(header, rows) of the worked outputs, and their requests."""
    return (*read_csv(dataset_dir / "sample_output.csv"),
            read_csv(dataset_dir / "sample_marketing_requests.csv")[1])


@pytest.fixture(scope="module")
def reference(sample):
    return {r["case_id"]: json.loads(r["decision_metrics_json"]) for r in sample[1]}


@pytest.fixture
def l4(store, dataset_dir, sample):
    open_rows = read_csv(dataset_dir / "marketing_requests.csv")[1]
    requests = {r["case_id"]: r for r in sample[2] + open_rows}

    def run(case_id, entries):
        row = OutputRow(case_id, {}, {"decision_metrics_json": entries})
        return check_recompute(store, [row], [requests[case_id]])

    return run


def error_checks(findings):
    return {f.check for f in findings if f.severity == "error"}


def edited(reference, block, key, value):
    entries = json.loads(json.dumps(reference["case_01"]))
    entry = entries[1]  # ad_12 in scope_110: $72, 8 outcomes, 4% uninstalls
    (entry[block] if block else entry)[key] = value
    return entries


def test_samples_recompute_without_findings(l4, reference):
    assert [f for case_id, entries in reference.items() for f in l4(case_id, entries)] == []


@pytest.mark.parametrize("block, key, value", [
    ("primary", "name", "net_value"), ("primary", "unit", "count"), ("primary", "value", 9.02),
    ("primary", "value", None), ("primary", "status", "pending"), ("secondary", "name", "other_rate"),
    ("secondary", "unit", "ratio"), ("secondary", "value", 4.02), ("secondary", "status", "partial_window"),
    ("secondary", "meets_limit", False), ("secondary", "meets_limit", None),
    (None, "spend_usd", 73), (None, "qualifying_outcomes", 9)])
def test_each_wrong_field_is_an_error(l4, reference, block, key, value):
    findings = l4("case_01", edited(reference, block, key, value))
    assert {(f.case_id, f.check, f.severity) for f in findings} == {("case_01", "L4_recompute", "error")}


@pytest.mark.parametrize("block, key, value", [
    ("primary", "value", 9.005), (None, "spend_usd", 72), (None, "qualifying_outcomes", 8),
    ("secondary", "operator", ">="), ("secondary", "limit", 50)])  # the rule itself belongs to I7
def test_what_l4_accepts(l4, reference, block, key, value):
    assert l4("case_01", edited(reference, block, key, value)) == []


def test_pair_without_history_is_an_error_even_when_it_claims_nothing(l4, reference):
    nothing = {"value": None, "status": "unavailable"}
    ghost = {"ad_variant_id": "ad_14", "scope": {"scope_id": "scope_110"},
             "primary": {"name": "cost_per_outcome", "unit": "USD", **nothing},
             "secondary": {"name": "seven_day_uninstall_rate", "unit": "percent", "operator": "<=", "limit": 10,
                           "meets_limit": None, **nothing}}
    assert error_checks(l4("case_01", reference["case_01"] + [ghost])) == {"L4_recompute"}


@pytest.mark.parametrize("entry", [
    {}, {"ad_variant_id": "ad_12", "scope": None, "primary": [], "secondary": {"value": "4"}},
    {"ad_variant_id": ["ad_12"], "scope": {"scope_id": 5}}])
def test_malformed_entries_are_reported_not_raised(l4, entry):
    assert error_checks(l4("case_01", [entry])) == {"L4_recompute"}


def test_omitted_eligible_pairs_are_warnings(l4, reference):
    findings = l4("case_01", reference["case_01"][:1] + reference["case_01"][2:])
    assert [(f.check, f.severity) for f in findings] == [("L4b_completeness", "warning")]
    named = f"{findings[0].message} {findings[0].refs}"
    assert "ad_12" in named and "scope_110" in named
    # case_08: two of its four scopes are closed, so only the pairs of scope_24 and scope_119 are owed
    assert Counter((f.check, f.severity) for f in l4("case_08", [])) == {("L4b_completeness", "warning"): 10}


def net_entry(ad_id, scope_id, value, metric, rate, limit, inputs=None):
    """A net_value entry whose outcome value was read from text, named in `inputs` as (amount, source_id)."""
    entry = {"ad_variant_id": ad_id, "scope": {"scope_id": scope_id},
             "primary": {"name": "net_value", "value": value, "unit": "USD",
                         "status": "unavailable" if value is None else "confirmed"},
             "secondary": {"name": metric, "value": rate, "unit": "percent", "status": "confirmed",
                           "operator": "<=", "limit": limit, "meets_limit": True}}
    if inputs:
        entry["inputs"] = {"outcome_value_usd": inputs[0], "source_id": inputs[1]}
    return entry


def booked(value, inputs=None):
    """case_59, ad_101: 160 outcomes, $1024.20, $0.55 incentive, and no outcome value in the request."""
    return net_entry("ad_101", "scope_340", value, "paid_pickup_cancellation_rate", 6.19, 8, inputs)


@pytest.mark.parametrize("value, inputs", [(359.8, (9.2, "ad-limit_737")), (None, None)])
def test_value_from_a_limit_reason_or_none_at_all_is_accepted(l4, value, inputs):
    assert error_checks(l4("case_59", [booked(value, inputs)])) == set()


@pytest.mark.parametrize("value, inputs", [
    (359.8, None),                          # nothing to compute it from
    (400.0, (9.2, "ad-limit_737")),         # right source, wrong arithmetic
    (327.8, (9.0, "ad-limit_737")),         # the reason says 9.20, not 9
    (-104.2, (6.3, "ad-limit_739")),        # the other ad's limit
    (719.8, (11.45, "ad-limit_738")),       # a revision published after as_of
    (359.8, (9.2, "case_59")),              # the question states no such amount
    (359.8, (9.2, "outcome-report_1668")),  # not a source of prices
    (359.8, ("9.2", None))])
def test_value_without_a_valid_source_is_an_error(l4, value, inputs):
    assert error_checks(l4("case_59", [booked(value, inputs)])) == {"L4_recompute"}


@pytest.mark.parametrize("amount, value, source, errors", [
    (22, 4819.36, "case_36", set()),
    (2, -780.64, "case_36", {"L4_recompute"}),     # "$22" does not state 2
    (22, 4819.36, "case_44", {"L4_recompute"})])   # another case's question, even though it says $22
def test_value_quoted_from_the_question(l4, amount, value, source, errors):
    entry = net_entry("ad_09", "scope_1379", value, "late_gift_fulfillment_rate", 3.61, 6, (amount, source))
    assert error_checks(l4("case_36", [entry])) == errors


def test_evaluate_includes_l4(store, sample, reference, tmp_path):
    header, rows, requests = sample
    metrics = json.loads(json.dumps(reference["case_01"][:3]))  # drops one pair
    metrics[1]["primary"]["value"] = 7
    changed = {**rows[0], "decision_metrics_json": json.dumps(metrics, separators=(",", ":"))}
    path = tmp_path / "output.csv"
    path.write_bytes(serialise(header, [changed, *rows[1:]]))
    checks = summarise(evaluate(store, path, requests, "reference"), requests)["checks"]
    assert checks["L4_recompute"]["error"] >= 1 and checks["L4b_completeness"]["warning"] == 1


def test_there_are_fifteen_mutations():
    assert len(MUTATIONS) == 15
    assert Counter(m.expected for m in NEW) == {"L4": 3, "I9": 1}


@pytest.mark.parametrize("mutation", NEW, ids=lambda m: m.name)
def test_new_mutation_is_caught_by_its_own_check_alone(mutation, store, dataset_dir, sample, tmp_path):
    path = build_mutation(mutation, dataset_dir / "sample_output.csv", store, tmp_path)
    findings = evaluate(store, path, sample[2], mutation.profile)
    assert {f.check.split("_")[0] for f in findings if f.severity == "error"} == {mutation.expected}


def leaves(value, path=()):
    if not isinstance(value, (dict, list)):
        return {path: value}
    children = value.items() if isinstance(value, dict) else enumerate(value)
    return {p: v for key, child in children for p, v in leaves(child, (*path, key)).items()}


def test_new_mutations_break_the_four_things_asked_for(store, dataset_dir, sample, tmp_path):
    broken = []
    for mutation in NEW:
        mutated = read_csv(build_mutation(mutation, dataset_dir / "sample_output.csv", store, tmp_path))[1]
        [(column, before, after)] = [(c, json.loads(a[c]), json.loads(b[c]))
                                     for a, b in zip(sample[1], mutated) for c in a if a[c] != b[c]]
        if column == "comparisons_json":
            assert any(b["status"] == "analyzed" and len(a["arms"]) == len(b["arms"]) - 1
                       for b, a in zip(before, after))
            broken.append("comparison arm")
            continue
        [(index, block, key)] = [p for p, v in leaves(before).items() if leaves(after)[p] != v]
        broken.append(f"{block}.{key}")
        if key == "meets_limit":
            secondary = after[index]["secondary"]
            assert (secondary["status"], secondary["value"], secondary["meets_limit"]) == ("pending", None, True)
    assert sorted(broken) == ["comparison arm", "primary.status", "primary.value", "secondary.meets_limit"]


def test_self_test_catches_all_fifteen(dataset_dir, capsys):
    assert main(["--self-test", "--dataset-dir", str(dataset_dir)]) == 0
    assert "15/15 mutations caught" in capsys.readouterr().out


# ---- a quoted amount must be this ad's value, not just some figure in the text ----

def test_the_requests_own_value_cannot_be_overridden(l4, reference):
    """case_12 states outcome_value_usd=26; $125 is the budget written in its question."""
    entry = next(e for e in reference["case_12"] if e["primary"]["value"] is not None)
    value = round(entry["qualifying_outcomes"] * 125 - entry["spend_usd"], 2)
    forged = {**entry, "primary": {**entry["primary"], "value": value},
              "inputs": {"outcome_value_usd": 125, "source_id": "case_12"}}
    assert error_checks(l4("case_12", [forged])) == {"L4_recompute"}


@pytest.mark.parametrize("amount", [25, 125])  # the other ad's value, then the booking budget
def test_another_amount_in_the_question_is_refused(l4, amount):
    entry = net_entry("ad_09", "scope_1379", round(24 * amount - 73, 2), "late_gift_fulfillment_rate", 3.61, 6,
                      (amount, "case_36"))
    messages = [f.message for f in l4("case_36", [entry]) if f.severity == "error"]
    assert any("does not state" in m for m in messages)


def test_a_booking_price_in_a_limit_reason_is_not_a_value(l4):
    messages = [f.message for f in l4("case_59", [booked(round(160 * 134.45 - 1024.2, 2), (135, "ad-limit_737"))])
                if f.severity == "error"]
    assert any("does not state" in m for m in messages)
