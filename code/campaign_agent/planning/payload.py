"""What the planner reads: compact rows of computed figures. It never gets the store or anything after as_of."""
from __future__ import annotations

from ..creative.context import peer_ads
from ..metrics.engine import result_of
from ..metrics.types import MetricBundle
from .constrain import Constraints
from .spec import client_ads

REQUEST_KEYS = ("objective", "budget_usd", "as_of", "decision_deadline", "success_event", "secondary_metric",
                "secondary_operator", "secondary_limit_pct", "outcome_value_usd", "incentive_cost_usd")
BRIEF_LIMIT = 1500
PEER_LIMIT = 6


def build_payload(dossier: dict, bundle: MetricBundle, reading, constraints: Constraints, draft: list,
                  extras: dict | None = None) -> dict:
    request, spec = dossier["request"], reading.spec
    scopes = {s["scope_id"]: s for s in dossier["scopes"]}
    rows = {(c.ad_id, c.scope_id): c for c in bundle.candidates}
    ads = client_ads(dossier)
    payload = {
        "case_id": dossier["case_id"],
        "question": request["question"],
        "request": {k: request[k] for k in REQUEST_KEYS},
        "rules": [_term(t) for t in reading.terms],
        "advice": {"deliverables": list(spec.deliverables), "rollout_allowed": spec.rollout_allowed,
                   "max_bookings": spec.max_bookings, "min_confirmed_outcomes": spec.min_confirmed_outcomes,
                   "per_dollar_ranking": spec.per_dollar_ranking, "ambiguities": list(spec.ambiguities)},
        "wanted": {"comparison": spec.comparison_wanted, "proposed_test": spec.test_wanted,
                   "creative": spec.creative_wanted},
        "scopes": [{"scope_id": i, "label": _label(s), "eligible": s["eligible"] == 1, "cap_usd": s["max_spend_usd"]}
                   for i, s in scopes.items()],
        "placements": [_placement(option, rows[(option.ad_id, option.scope_id)]) for option in constraints.options],
        "draft": {"fund": [{"ad_id": a["ad_variant_id"], "scope_id": a["scope"]["scope_id"],
                            "allocation_usd": a["allocation_usd"]} for a in draft],
                  "unallocated_usd": round(constraints.budget - sum(a["allocation_usd"] for a in draft), 2)},
        "ads": [{"id": a["ad_id"], "copy": a["ad_copy"], "cta": a["cta"], "media": a["media_type"]}
                for a in dossier["ads"] if a["ad_id"] in ads],
        "peer_ads": [{"id": a["ad_id"], "brand": a["brand"], "copy": a["ad_copy"], "cta": a["cta"], "media": a["media_type"]}
                     for a in peer_ads(dossier)[:PEER_LIMIT]],
        "brief": dossier["brief"]["text"][:BRIEF_LIMIT],
        "upcoming_limits": dossier["upcoming_limits"],
        "peers_context_only": list(bundle.peers[:PEER_LIMIT]),
        "referenced_deliveries": [_referenced(d, request) for d in dossier["referenced"]["deliveries"]],
        "conflicting_reports": _conflicts(dossier, bundle),
    }
    payload.update(extras or {})
    return _plain_numbers({key: value for key, value in payload.items() if value not in ([], None)})


def _plain_numbers(value):
    """10.0 is shown as 10: the model writes numbers the way it reads them."""
    if isinstance(value, dict):
        return {key: _plain_numbers(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_numbers(item) for item in value]
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _term(term) -> dict:
    stated = {"kind": term.kind, "source_id": term.source_id, "quote": term.quote, "ad_id": term.ad_id,
              "ad_ids": list(term.ad_ids) or None, "scope_id": term.scope_id, "value": term.value,
              "count": term.count, "text": term.text, "fields": term.fields or None}
    return {key: value for key, value in stated.items() if value is not None}


def _label(scope: dict) -> str:
    return " / ".join(str(scope[k]) for k in ("country", "region", "audience", "platform", "channel")
                      if scope.get(k))


def _metrics(result) -> dict:
    secondary = result.secondary
    block = {"value": secondary.value, "status": secondary.status, "meets_limit": secondary.meets_limit,
             "settles_on": secondary.settles_on, "numerator": secondary.numerator,
             "denominator": secondary.denominator, "with_one_more_bad_event": one_more(secondary)}
    return {
        "spend_usd": result.spend_usd, "outcomes": result.outcomes,
        "primary": {"value": result.primary.value, "status": result.primary.status},
        "secondary": {k: v for k, v in block.items() if v is not None},
        "deliveries": list(result.delivery_ids),
    }


def one_more(secondary) -> dict | None:
    """The rate after one more bad event in the same sample: the "what if" a question may ask, worked out by code."""
    if secondary.numerator is None or not secondary.denominator:
        return None
    worse = secondary.numerator + (1 if secondary.operator == "<=" else -1)
    if not 0 <= worse <= secondary.denominator:
        return None
    value = round(100 * worse / secondary.denominator, 2)
    meets = value <= secondary.limit if secondary.operator == "<=" else value >= secondary.limit
    return {"value": value, "meets_limit": meets}


def _placement(option, candidate) -> dict:
    row = {"ad_id": option.ad_id, "scope_id": option.scope_id, **_metrics(candidate.result),
           "cap_usd": option.cap_usd, "blocked": list(option.blocked),
           "per_dollar": {k: v for k, v in candidate.per_dollar.items() if v is not None}}
    if candidate.ad_limit:
        row["booking_limit"] = {k: candidate.ad_limit[k] for k in
                                ("limit_id", "max_spend_usd", "remaining_capacity", "reason")}
    for name in ("booking_price", "projected_outcomes", "projected_net_usd"):
        if getattr(option, name) is not None:
            row[name] = getattr(option, name)
    return row


def _referenced(delivery: dict, request: dict) -> dict:
    """A delivery the question names that lies outside this case's scopes."""
    scope = delivery.get("scope") or {}
    result = result_of([delivery], request, request["outcome_value_usd"])
    return {"delivery_id": delivery["delivery_id"], "ad_id": delivery["ad_id"], "scope_id": delivery["scope_id"],
            "scope": _label(scope), **_metrics(result)}


def _conflicts(dossier: dict, bundle: MetricBundle) -> list:
    wanted = {i for c in bundle.candidates if c.result.snapshot_conflict for i in c.result.delivery_ids}
    event = dossier["request"]["success_event"]
    return [{"delivery_id": d["delivery_id"],
             "reports": [{k: r[k] for k in ("report_id", "count", "reported_on", "measurement_definition")}
                         for r in d["outcomes"][event]["history"]]}
            for d in dossier["deliveries"] if d["delivery_id"] in wanted and event in d["outcomes"]]
