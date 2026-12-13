"""Case dossier: compact, cutoff-safe, deterministic."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from campaign_agent.data.dossier import build_dossier, strip_audit, to_json

CODE_DIR = Path(__file__).resolve().parents[1]
INSPECT = CODE_DIR / "scripts" / "inspect_case.py"
ORDER_EVENT = "first_fulfilled_attributed_app_order"


@pytest.fixture(scope="module")
def all_dossiers(store):
    return {case_id: build_dossier(store, case_id) for case_id in store.case_ids("all")}


def test_case_01_numbers(store):
    dossier = build_dossier(store, "case_01")
    assert [s["scope_id"] for s in dossier["scopes"]] == ["scope_29", "scope_110"]
    deliveries = {d["delivery_id"]: d for d in dossier["deliveries"]}
    assert sorted(deliveries) == ["delivery_01", "delivery_02", "delivery_03", "delivery_04"]
    orders = [deliveries[f"delivery_0{i}"]["outcomes"][ORDER_EVENT]["latest"]["count"] for i in (1, 2, 3, 4)]
    assert orders == [12, 8, 15, 9]
    assert len(dossier["ab_tests"]) == 1 and len(dossier["ab_tests"][0]["arms"]) == 2
    assert len(deliveries["delivery_03"]["video_segments"]) == 4


def test_case_01_exposes_remaining_capacity(store):
    limit = build_dossier(store, "case_01")["ad_limits"][0]
    assert (limit["scope_id"], limit["ad_id"], limit["current"]["remaining_capacity"]) == ("scope_110", "ad_12", 12)


def test_audit_lists_hidden_records_and_can_be_stripped(store):
    dossier = build_dossier(store, "case_01")
    assert "secondary-report_05" in dossier["audit"]["hidden_after_cutoff"]["secondary_reports"]
    stripped = strip_audit(dossier)
    assert "audit" not in stripped and "audit" in dossier
    assert "secondary-report_05" not in to_json(stripped)


def test_upcoming_limit_is_shown_apart_from_the_enforced_one(store):
    dossier = build_dossier(store, "case_62")
    assert [r["limit_id"] for r in dossier["upcoming_limits"]] == ["ad-limit_139"]
    current = {(g["scope_id"], g["ad_id"]): g["current"]["limit_id"] for g in dossier["ad_limits"]}
    assert current[("scope_674", "ad_135")] == "ad-limit_138"
    assert "ad-limit_139" not in dossier["audit"]["hidden_after_cutoff"]["ad_limits"]


def test_zero_budget_case_builds(store):
    dossier = build_dossier(store, "case_34")
    assert dossier["request"]["budget_usd"] == 0.0
    assert json.loads(to_json(dossier))["case_id"] == "case_34"


def test_every_case_builds_the_same_bytes_twice(store, all_dossiers):
    assert len(all_dossiers) == 537
    for case_id, dossier in all_dossiers.items():
        assert dossier["scopes"], case_id
        assert to_json(dossier) == to_json(build_dossier(store, case_id)), case_id


def test_stripped_dossier_never_mentions_a_hidden_record(all_dossiers):
    for case_id, dossier in all_dossiers.items():
        text = to_json(strip_audit(dossier))
        for ids in dossier["audit"]["hidden_after_cutoff"].values():
            assert not [i for i in ids if f'"{i}"' in text], case_id


def test_peer_ads_only_appear_under_peer(all_dossiers):
    for case_id, dossier in all_dossiers.items():
        assert all(a["ad_source"] == "campaign" for a in dossier["ads"]), case_id
        assert all(a["ad_source"] == "peer" for a in dossier["peer"]["ads"]), case_id


def test_referenced_peer_delivery_is_flagged(store, all_dossiers):
    with_reference = [d for d in all_dossiers.values() if d["referenced"]["deliveries"]]
    assert with_reference
    for dossier in with_reference:
        own = {d["delivery_id"] for d in dossier["deliveries"]}
        for record in dossier["referenced"]["deliveries"]:
            assert record["outside_case_scope"] is True
            assert record["delivery_id"] not in own
            assert record["delivery_id"] in dossier["referenced_ids"]["deliveries"]


def strings_in(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings_in(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings_in(item)


def test_dossier_holds_no_local_paths(store, all_dossiers):
    root = str(store.dataset_dir)
    for case_id, dossier in all_dossiers.items():
        found = [s for s in strings_in(dossier) if root in s or s.startswith("media_abs")]
        assert not found, (case_id, found[:2])


def test_same_bytes_with_a_different_hash_seed(dataset_dir):
    script = (
        "import sys; sys.path.insert(0, sys.argv[1]);"
        "from campaign_agent.data.store import EvidenceStore;"
        "from campaign_agent.data.dossier import build_dossier, to_json;"
        "s = EvidenceStore(sys.argv[2]);"
        "sys.stdout.buffer.write(''.join(to_json(build_dossier(s, c)) for c in ['case_01','case_50','case_62']).encode('utf-8'))"
    )
    outputs = [
        subprocess.run([sys.executable, "-c", script, str(CODE_DIR), str(dataset_dir)],
                       env={**os.environ, "PYTHONHASHSEED": seed}, capture_output=True, check=True).stdout
        for seed in ("1", "2")
    ]
    assert outputs[0] and outputs[0] == outputs[1]


def inspect(dataset_dir, *args, **env):
    return subprocess.run([sys.executable, str(INSPECT), *args, "--dataset-dir", str(dataset_dir)],
                          env={**os.environ, **env}, capture_output=True, text=True, encoding="utf-8")


def test_inspect_summary(dataset_dir):
    result = inspect(dataset_dir, "case_01", "--summary")
    assert result.returncode == 0, result.stderr
    for line in ["scopes: 2", "deliveries: 4", "video_segments: 4", "ab_tests: 1", "secondary-report_05"]:
        assert line in result.stdout


def test_inspect_prints_non_ascii_on_any_console(dataset_dir, all_dossiers):
    case_id = next(c for c, d in all_dossiers.items() if not to_json(d).isascii())
    result = inspect(dataset_dir, case_id, PYTHONIOENCODING="ascii")
    assert result.returncode == 0, result.stderr


def test_inspect_save_and_output_env_is_not_overwritten(dataset_dir, tmp_path):
    victim = tmp_path / "output.csv"
    victim.write_text("keep me", encoding="utf-8")
    result = inspect(dataset_dir, "case_01", "--save", "--runs-dir", str(tmp_path), OUTPUT_PATH=str(victim))
    assert result.returncode == 0, result.stderr
    saved = json.loads((tmp_path / "dossiers" / "case_01.json").read_text(encoding="utf-8"))
    assert saved["case_id"] == "case_01"
    assert victim.read_text(encoding="utf-8") == "keep me"


def test_inspect_unknown_case_is_explained(dataset_dir):
    result = inspect(dataset_dir, "case_999999")
    assert result.returncode != 0
    assert "case_999999" in result.stderr and "Traceback" not in result.stderr


def test_trace_never_lists_a_record_dated_after_the_cutoff(store):
    """The trace is read as 'what was retrieved', so hidden records must not appear in it."""
    late = []
    for case_id in store.case_ids("all"):
        trace = []
        as_of = build_dossier(store, case_id, trace)["as_of"]
        returned = {i for entry in trace for i in entry["returned_ids"]}
        late += [(case_id, i) for i in returned if store.lookup(i) and not store.visible_at(i, as_of)]
    assert late == []


def record_dates(value):
    """Every report and delivery date anywhere inside a dossier."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("reported_on", "delivery_date"):
                yield item
            yield from record_dates(item)
    elif isinstance(value, list):
        for item in value:
            yield from record_dates(item)


def test_no_planner_visible_record_is_dated_after_the_cutoff(all_dossiers):
    """Covers peers, referenced deliveries and segments, not only the case's own hidden reports."""
    late = [(case_id, when) for case_id, dossier in all_dossiers.items()
            for when in record_dates(strip_audit(dossier)) if when > dossier["as_of"]]
    assert late == []
