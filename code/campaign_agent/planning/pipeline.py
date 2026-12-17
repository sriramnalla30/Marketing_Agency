"""One case, from its dossier to its output row and trace."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace

from .. import prompts
from ..creative.compare import analyzed_comparisons, facts, proposed_comparison
from ..creative.context import comparisons_wanted, media_ads, segment_rows, test_gate
from ..creative.recommend import recommendations
from ..creative.test_cost import feasibility
from ..creative.vision import check_conditions, describe_media
from ..data.dossier import build_dossier, strip_audit
from ..llm.client import LLMError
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
from .spec import client_ads

NOT_PRICED = "No price for the test could be established, so its cost was not checked."
NOT_DESIGNED = "No follow-up test design was produced."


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


def _spent(allocations: list) -> float:
    return sum(a["allocation_usd"] for a in allocations)


def binding_terms(terms) -> list:
    """A creative condition forbids a booking only when a booking note states it."""
    return [t for t in terms if t.kind != "creative_condition" or t.source_id.startswith("ad-limit_")]


def unvalued(bundle, request: dict, values: dict) -> list[str]:
    """Eligible ads whose net value cannot be worked out because nothing states what an outcome is worth."""
    if request["outcome_value_usd"] is not None or request["objective"] != "net_value":
        return []
    return sorted({c.ad_id for c in bundle.candidates if c.eligible and c.ad_id not in values})


def narrowed(binding, dossier: dict, only: dict):
    """The user's "only here" as more exclusions, so that an empty choice funds nothing rather than everything."""
    changes = {}
    if only.get("scope_ids") is not None:
        others = [s["scope_id"] for s in dossier["scopes"] if s["scope_id"] not in only["scope_ids"]]
        changes["scope_exclude"] = tuple(dict.fromkeys([*binding.scope_exclude, *others]))
    if only.get("ad_ids") is not None:
        others = sorted(client_ads(dossier) - set(only["ad_ids"]))
        changes["ad_exclude"] = tuple(dict.fromkeys([*binding.ad_exclude, *others]))
    return replace(binding, **changes)


def outside(allocations: list, only: dict) -> list[dict]:
    """Bookings that fall outside the user's "only here"."""
    scopes, ads = only.get("scope_ids"), only.get("ad_ids")
    return [a for a in allocations if (scopes is not None and a["scope"]["scope_id"] not in scopes)
            or (ads is not None and a["ad_variant_id"] not in ads)]


def stricter(rules, terms) -> tuple:
    """The rules that add something: a plan-wide rule the request already states as strictly is not said twice."""
    return tuple(r for r in rules if not any(
        t.kind == r.kind and t.ad_id is None and t.scope_id is None and (t.count or 0) >= (r.count or 0)
        for t in terms))


def run_case(store, case_id: str, client, *, media=None, usage: list | None = None,
             only: dict | None = None, rules: tuple = ()) -> CaseResult:
    """`media` is a MediaLibrary; without one no picture or frame is looked at. `usage` collects the model calls,
    so that a caller still has them when the case fails. `only` is a user's "only here" for a conversation:
    {"scope_ids": set, "ad_ids": set}, either part optional; it can take bookings away, never add one. `rules` are
    booking rules a user states in a conversation; like "only here", they can only take bookings away."""
    usage = [] if usage is None else usage
    dossier = strip_audit(build_dossier(store, case_id))
    request = dossier["request"]

    reading = extract(dossier, client, usage=usage)
    if reading.never_read:  # planning without the booking rules could fund what they forbid
        raise LLMError("the booking rules were never read: neither reply listed any terms")
    if only:
        reading = replace(reading, binding=narrowed(reading.binding, dossier, only))
    if rules:
        reading = replace(reading, terms=(*reading.terms, *stricter(rules, reading.terms)))
    spec = reading.spec
    values, value_sources = stated_values(reading.terms, request)
    bundle = compute(dossier, Overrides(values))
    terms = binding_terms(reading.terms)

    # A booking note's creative condition is only worth checking where nothing else withholds the placement.
    unchecked = [(o.ad_id, o.scope_id)
                 for o in constrain(bundle, request, reading.binding, terms, unread=reading.unread).options
                 if o.blocked == ("creative_unverified",)]
    conditions, checks = check_conditions(dossier, unchecked, terms, media, client, usage=usage)
    constraints = constrain(bundle, request, reading.binding, terms, conditions, reading.unread)
    draft = fill(constraints)

    test_wanted, no_test = test_gate(terms, bundle, spec.test_wanted, reading.unread)
    creative_wanted = spec.creative_wanted or test_wanted
    compared = facts(dossier, bundle) if comparisons_wanted(dossier, spec.comparison_wanted, test_wanted) else []
    described, media_warnings = [], []
    if spec.needs_vision or spec.creative_wanted:
        described, media_warnings = describe_media(dossier, media_ads(dossier, bundle), media, client, usage=usage)
    deadline = reading.binding.result_deadline
    expected = feasibility(terms, constraints.budget - _spent(draft), 2, deadline, None) if test_wanted else None

    payload = build_payload(dossier, bundle, reading, constraints, draft, {
        "wanted": {"comparison": spec.comparison_wanted, "proposed_test": test_wanted, "creative": creative_wanted},
        "comparisons": compared,
        "segments": segment_rows(bundle) if creative_wanted or spec.needs_vision else [],
        "media": described,
        "media_checks": checks,
        "test_cost": {"label": expected.label, **expected.fields} if expected else None,
        "test_not_allowed": no_test or None,
    })
    reviewed = review(payload, constraints, client, usage=usage)
    plan, stage = reviewed.plan, reviewed.stage
    warnings = [*reviewed.warnings, *media_warnings]
    warnings += [f"reading the request: {r['reason']}" for r in reading.rejected if r.get("term") is None]
    warnings += [f"a {u['kind']} rule of {u['source_id']} was refused and never read: {u['reason']}"
                 for u in reading.unread]
    warnings += [f"creative condition of {c['ad_id']} in {c['scope_id']} is unverified: "
                 f"{c['evidence'] or 'no verdict was given'}" for c in checks if c["meets"] is None]
    missing = unvalued(bundle, request, values)
    if missing:
        warnings.append(f"no value per outcome is written for {', '.join(missing)}")

    allocations = fill(constraints, list(plan.fund)) if plan else draft
    broken = check(allocations, constraints)
    if broken:  # fill never breaks a rule; if it ever does, nothing is funded
        warnings += [f"allocation withdrawn: {v.message}" for v in broken]
        allocations, stage = [], "fallback"
    if only and outside(allocations, only):  # the exclusions above already block these
        warnings.append("allocation withdrawn: it fell outside the places or ads asked for")
        allocations, stage = [], "fallback"

    comparisons = analyzed_comparisons(dossier, bundle, plan.findings if plan else {}) if compared else []
    cost_sentence = ""
    if test_wanted:
        test = plan.test if plan else None
        cost = feasibility(terms, constraints.budget - _spent(allocations), len(test["arms"]) if test else 2,
                           deadline, test["test_option_label"] if test else None)
        proposed = proposed_comparison(test, request, cost.fields if cost else {}) if test else None
        if proposed:
            comparisons.append(proposed)
            cost_sentence = cost.sentence if cost else NOT_PRICED
        else:  # say so: a price on its own would read as a proposal that is not there
            warnings.append("a test was wanted but no usable test design came back")
            cost_sentence = " ".join(part for part in (NOT_DESIGNED, cost.sentence if cost else "") if part)
    dropped: list = []
    creative = recommendations(plan.creative, dossier, bundle, dropped) if plan and creative_wanted else []
    warnings += dropped
    if creative_wanted and not creative:
        warnings.append("a creative change was wanted and none was usable")

    metrics = decision_metrics(bundle, value_sources)
    cited = [i for item in creative for i in (item["ad_variant_id"], item.get("source_id")) if i]
    refs = evidence_refs(dossier, bundle, terms, comparisons, cited, list(plan.extra_refs) if plan else [],
                         json.dumps(payload, ensure_ascii=False))
    decided = compose(allocations, constraints, bundle, plan.rationale if plan else "")
    rationale = " ".join(part for part in (decided, no_test, cost_sentence) if part)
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
        "media_checks": checks,
        "media": described,
        "test_not_allowed": no_test or None,
        "draft": draft,
        "plan": asdict(plan) if plan else None,
        "plan_stage": stage,
        "violations": [asdict(v) for v in reviewed.violations],
        "warnings": warnings,
        "llm_calls": [asdict(u) for u in usage],
        "final_row": row,
    }
    return CaseResult(row, trace)
