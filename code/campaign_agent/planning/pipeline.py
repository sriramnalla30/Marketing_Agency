"""One case, from its dossier to its output row and trace."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from .. import prompts
from ..data.dossier import build_dossier, strip_audit
from ..metrics.engine import compute
from ..metrics.types import Overrides
from ..output.assemble import build_row, decision_metrics
from ..output.rationale import compose
from ..output.refs import evidence_refs
from .constrain import constrain
from .draft import fill
from .extract import extract
from .guards import check
from .payload import build_payload
from .planner import review


@dataclass(frozen=True)
class CaseResult:
    row: dict
    trace: dict


def stated_values(terms, request: dict) -> tuple[dict, dict]:
    """(value per outcome, source ID) by ad, for requests that give no value of their own."""
    if request["outcome_value_usd"] is not None:
        return {}, {}
    found = [t for t in terms if t.kind == "outcome_value"]
    return {t.ad_id: t.value for t in found}, {t.ad_id: t.source_id for t in found}


def binding_terms(terms) -> list:
    """A creative condition forbids a booking only when a booking note states it."""
    return [t for t in terms if t.kind != "creative_condition" or t.source_id.startswith("ad-limit_")]


def run_case(store, case_id: str, client) -> CaseResult:
    usage: list = []
    dossier = strip_audit(build_dossier(store, case_id))
    request = dossier["request"]

    reading = extract(dossier, client, usage=usage)
    values, value_sources = stated_values(reading.terms, request)
    bundle = compute(dossier, Overrides(values))
    terms = binding_terms(reading.terms)
    constraints = constrain(bundle, request, reading.binding, terms)
    draft = fill(constraints)

    payload = build_payload(dossier, bundle, reading, constraints, draft)
    reviewed = review(payload, constraints, client, usage=usage)
    plan, stage = reviewed.plan, reviewed.stage
    warnings = list(reviewed.warnings)

    allocations = fill(constraints, list(plan.fund)) if plan else draft
    broken = check(allocations, constraints)
    if broken:  # fill never breaks a rule; if it ever does, nothing is funded
        warnings += [f"allocation withdrawn: {v.message}" for v in broken]
        allocations, stage = [], "fallback"

    comparisons: list = []
    creative: list = []
    metrics = decision_metrics(bundle, value_sources)
    refs = evidence_refs(dossier, bundle, terms, comparisons, [], list(plan.extra_refs) if plan else [],
                         json.dumps(payload, ensure_ascii=False))
    rationale = compose(allocations, constraints, bundle, plan.rationale if plan else "")
    row = build_row(case_id, request["budget_usd"], allocations, metrics, creative, comparisons, refs, rationale)

    trace = {
        "case_id": case_id,
        "request": request,
        "spec": asdict(reading.spec),
        "binding": asdict(reading.binding),
        "terms": [asdict(t) for t in reading.terms],
        "rejected_terms": list(reading.rejected),
        "prompt_versions": {name: f"{name}.v{number}" for name, number in prompts.VERSIONS.items()},
        "placements": payload.get("placements", []),
        "arms": [asdict(a) for a in bundle.arms],
        "segments": [asdict(s) for s in bundle.segments],
        "draft": draft,
        "plan": asdict(plan) if plan else None,
        "plan_stage": stage,
        "violations": [asdict(v) for v in reviewed.violations],
        "warnings": warnings,
        "llm_calls": [asdict(u) for u in usage],
        "final_row": row,
    }
    return CaseResult(row, trace)
