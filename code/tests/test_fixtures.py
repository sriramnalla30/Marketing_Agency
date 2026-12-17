"""Rules stated only in words, on real open requests. Expected amounts were worked out by hand from the data."""
import json
from pathlib import Path

import pytest

from tests.test_pipeline import errors, funded, run

FIXTURES = sorted((Path(__file__).parent / "fixtures" / "families").glob("*.json"))


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_a_stated_rule_moves_the_money_as_worked_out_by_hand(store, dataset_dir, tmp_path, path):
    fixture = json.loads(path.read_text(encoding="utf-8"))
    result, _ = run(store, fixture["case_id"], spec={"terms": fixture["terms"]})
    stale = [r for r in result.trace["rejected_terms"] if not r["reason"].startswith("superseded")]
    assert stale == []
    expected = fixture["expected"]
    assert {f"{ad}|{scope}": usd for (ad, scope), usd in funded(result).items()} == expected["allocations"]
    assert result.row["unallocated_budget_usd"] == expected["unallocated"]
    assert errors(store, dataset_dir, tmp_path, result, "marketing_requests.csv") == []


def test_there_are_fixtures():
    assert len(FIXTURES) >= 7
