"""Which of several reports of the same thing counts: the more authoritative one, then the newer one."""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..data.store import id_number

SIGNED = re.compile(r"^(signed|final|reconciled|audited)\b", re.IGNORECASE)
WEAK = re.compile(
    r"dashboard|rolling|still open|planning|provisional|partial export|incomplete|pending|awaiting|preliminary|estimate",
    re.IGNORECASE,
)
RANK = {"A": 0, "B": 1, "C": 2}


def authority_tier(definition: str | None) -> str:
    """A: signed or final. C: says itself that it is not final. B: everything else."""
    text = (definition or "").strip()
    if SIGNED.search(text):
        return "A"
    return "C" if WEAK.search(text) else "B"


@dataclass(frozen=True)
class SnapshotChoice:
    chosen: dict
    rejected: tuple
    tier: str
    conflict: bool  # a report as new or newer, with a different count, was set aside


def choose(history: list[dict]) -> SnapshotChoice:
    def tier(row):
        return authority_tier(row.get("measurement_definition"))

    def age(row):
        return (row["reported_on"], id_number(row["report_id"]))

    chosen = max(history, key=lambda r: (-RANK[tier(r)], *age(r)))
    rejected = tuple(r for r in history if r is not chosen)
    conflict = any(r["reported_on"] >= chosen["reported_on"] and r.get("count") != chosen.get("count") for r in rejected)
    return SnapshotChoice(chosen, rejected, tier(chosen), conflict)
