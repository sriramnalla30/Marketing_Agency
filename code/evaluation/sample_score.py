"""L5: our plans for the worked samples against the reference plans. A report, not a pass or fail."""
from __future__ import annotations

import json

from campaign_agent.data.store import read_csv

from .contract import is_number, scope_id_of

AMOUNT_TOLERANCE = 1.0  # dollars


def _items(row: dict, column: str) -> list:
    try:
        value = json.loads(row.get(column) or "[]")
    except ValueError:
        return []
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _funded(row: dict) -> dict:
    """{(ad, scope): amount}. An entry that is not a positive amount for a named pair funds nothing."""
    return {(a["ad_variant_id"], scope_id_of(a)): a["allocation_usd"] for a in _items(row, "allocations_json")
            if isinstance(a.get("ad_variant_id"), str) and isinstance(scope_id_of(a), str)
            and is_number(a.get("allocation_usd")) and a["allocation_usd"] > 0}


def _comparisons(row: dict) -> list:
    return sorted((str(c.get("status")), str(c.get("comparison_id"))) for c in _items(row, "comparisons_json"))


def _timestamps(row: dict) -> list:
    return sorted({str(c.get("reference")) for c in _items(row, "creative_recommendations_json")
                   if ":" in str(c.get("reference"))})


def _number(text) -> float:
    try:
        return float(text)
    except (TypeError, ValueError):
        return 0.0


def _rate(hit: int, out_of: int) -> float | None:
    """None when there was nothing to compare: that is not agreement."""
    return hit / out_of if out_of else None


def score(store, ours_path, reference_path) -> dict:
    """{cases, pair_precision, pair_recall, amount_match, unallocated_match, funded_set_exact,
    comparison_status_match, timestamp_match, disagreements}. Pairs and amounts are counted over all cases, the
    other rates per case; timestamps only where either plan cites one."""
    ours = {r["case_id"]: r for r in read_csv(ours_path)[1]}
    reference = {r["case_id"]: r for r in read_csv(reference_path)[1]}
    counts = dict.fromkeys(("ours", "ref", "both", "close", "unallocated", "exact", "comparisons", "stamped",
                            "stamps"), 0)
    disagreements = []

    def differs(case_id, what, mine, theirs):
        disagreements.append({"case_id": case_id, "what": what, "ours": mine, "reference": theirs})

    for case_id, wanted in reference.items():
        row = ours.get(case_id)
        if row is None:  # a plan that is not there agrees with nothing
            counts["ref"] += len(_funded(wanted))
            counts["stamped"] += bool(_timestamps(wanted))
            differs(case_id, "no plan of ours", None, None)
            continue
        mine, theirs = _funded(row), _funded(wanted)
        shared = set(mine) & set(theirs)
        counts["ours"] += len(mine)
        counts["ref"] += len(theirs)
        counts["both"] += len(shared)
        close = [p for p in shared if abs(mine[p] - theirs[p]) <= AMOUNT_TOLERANCE]
        counts["close"] += len(close)
        if set(mine) == set(theirs):
            counts["exact"] += 1
        else:
            differs(case_id, "funded placements", sorted(map(list, mine)), sorted(map(list, theirs)))
        for pair in shared - set(close):
            differs(case_id, f"amount of {pair[0]} in {pair[1]}", mine[pair], theirs[pair])
        left, expected = (_number(r.get("unallocated_budget_usd")) for r in (row, wanted))
        if abs(left - expected) <= AMOUNT_TOLERANCE:
            counts["unallocated"] += 1
        else:
            differs(case_id, "unallocated budget", left, expected)
        if _comparisons(row) == _comparisons(wanted):
            counts["comparisons"] += 1
        else:
            differs(case_id, "comparisons", _comparisons(row), _comparisons(wanted))
        stamps, expected_stamps = _timestamps(row), _timestamps(wanted)
        if stamps or expected_stamps:
            counts["stamped"] += 1
            if stamps == expected_stamps:
                counts["stamps"] += 1
            else:
                differs(case_id, "video timestamps", stamps, expected_stamps)

    total = len(reference)
    return {
        "cases": total,
        "pair_precision": _rate(counts["both"], counts["ours"]),
        "pair_recall": _rate(counts["both"], counts["ref"]),
        "amount_match": _rate(counts["close"], counts["both"]),
        "unallocated_match": _rate(counts["unallocated"], total),
        "funded_set_exact": _rate(counts["exact"], total),
        "comparison_status_match": _rate(counts["comparisons"], total),
        "timestamp_match": _rate(counts["stamps"], counts["stamped"]),
        "disagreements": disagreements,
    }
