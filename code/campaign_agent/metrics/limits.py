"""Every limit row visible at the cutoff, marked with whether it applies. Reasons carry rules in words."""
from __future__ import annotations

from ..data.store import id_number


def limit_rows(dossier: dict) -> dict:
    """{scope_id: rows}, each a copy with `state`: in_force, superseded or upcoming."""
    rows: dict[str, list] = {}
    for group in dossier["ad_limits"]:
        current = group["current"]["limit_id"]
        for row in group["history"]:
            state = "in_force" if row["limit_id"] == current else "superseded"
            rows.setdefault(row["scope_id"], []).append({**row, "state": state})
    for row in dossier["upcoming_limits"]:
        rows.setdefault(row["scope_id"], []).append({**row, "state": "upcoming"})
    return {scope: tuple(sorted(found, key=lambda r: id_number(r["limit_id"]))) for scope, found in rows.items()}
