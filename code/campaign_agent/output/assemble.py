"""Builds the eight output cells. Every number in them comes from the engine or the allocations."""
from __future__ import annotations

import json
from typing import Mapping

from ..metrics.types import Candidate, MetricBundle


def decision_metrics(bundle: MetricBundle, value_sources: Mapping[str, str] | None = None) -> list[dict]:
    """One entry per eligible pair. `value_sources` is {ad_id: source_id} for values read from text."""
    return [_entry(c, (value_sources or {}).get(c.ad_id)) for c in bundle.reportable()]


def _entry(candidate: Candidate, source_id: str | None) -> dict:
    result = candidate.result
    primary, secondary = result.primary, result.secondary
    entry = {"ad_variant_id": candidate.ad_id, "scope": {"scope_id": candidate.scope_id}}
    if result.spend_usd is not None:
        entry["spend_usd"] = result.spend_usd
    if result.outcomes is not None:
        entry["qualifying_outcomes"] = result.outcomes
    entry["primary"] = {"name": primary.name, "unit": primary.unit, "value": primary.value, "status": primary.status}
    entry["secondary"] = {
        "name": secondary.name, "unit": secondary.unit, "value": secondary.value, "status": secondary.status,
        "operator": secondary.operator, "limit": secondary.limit, "meets_limit": secondary.meets_limit,
    }
    if source_id and result.value_usd is not None:
        entry["inputs"] = {"outcome_value_usd": result.value_usd, "source_id": source_id}
    return entry


def build_row(case_id: str, budget: float, allocations: list, metrics: list, creative: list, comparisons: list,
              refs: list, rationale: str) -> dict:
    unallocated = round(budget - sum(a["allocation_usd"] for a in allocations), 2)
    return {
        "case_id": case_id,
        "allocations_json": _cell(allocations),
        "unallocated_budget_usd": _amount(max(unallocated, 0)),
        "decision_metrics_json": _cell(metrics),
        "creative_recommendations_json": _cell(creative),
        "comparisons_json": _cell(comparisons),
        "evidence_refs_json": _cell(refs),
        "rationale": " ".join(rationale.split()),
    }


def _cell(value: list) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _amount(value: float) -> str:
    return str(int(value)) if value == int(value) else f"{value:.2f}"
