"""One compact, cutoff-filtered bundle of evidence per case."""
from __future__ import annotations

import copy
import json
import re

from .store import EvidenceStore, id_number

DELIVERY_MENTION = re.compile(r"\bdelivery_\d+\b")
AD_MENTION = re.compile(r"\bad_\d+\b")
# No absolute paths: the dossier must be identical on every machine and safe to send to a model.
AD_FIELDS = ("ad_id", "campaign_id", "ad_source", "brand", "ad_copy", "cta", "media_type", "media_paths")


def _mentions(pattern: re.Pattern, text: str) -> list[str]:
    return sorted(set(pattern.findall(text or "")), key=id_number)


def _ad_record(ad: dict) -> dict:
    record = {field: ad[field] for field in AD_FIELDS}
    record["media_path"] = ad["media_paths"][0] if ad["media_paths"] else None
    return record


def _delivery_records(deliveries: list, outcomes: dict, secondaries: dict, segments: list) -> list[dict]:
    return [
        {
            **delivery,
            "outcomes": {event: g for (d, event), g in outcomes.items() if d == delivery["delivery_id"]},
            "secondaries": {metric: g for (d, metric), g in secondaries.items() if d == delivery["delivery_id"]},
            "video_segments": [s for s in segments if s["delivery_id"] == delivery["delivery_id"]],
        }
        for delivery in deliveries
    ]


def _with_evidence(store: EvidenceStore, deliveries: list, as_of: str, trace) -> list[dict]:
    ids = [d["delivery_id"] for d in deliveries]
    return _delivery_records(
        deliveries,
        store.outcomes(ids, as_of, trace),
        store.secondaries(ids, as_of, trace),
        store.video_segments(ids, as_of, trace),
    )


def build_dossier(store: EvidenceStore, case_id: str, trace: list | None = None) -> dict:
    request = store.request(case_id, trace)
    request.pop("split")
    as_of, campaign_id = request["as_of"], request["campaign_id"]
    brief = store.brief(campaign_id, trace)

    scopes = store.scopes_for_case(case_id, trace)
    scope_ids = [s["scope_id"] for s in scopes]
    deliveries = store.deliveries_for_scopes(scope_ids, as_of, trace)
    delivery_ids = [d["delivery_id"] for d in deliveries]
    limits = store.ad_limits(scope_ids, as_of, trace)
    upcoming = store.upcoming_limits(scope_ids, as_of, trace)

    ads = {a["ad_id"]: a for a in store.ads_for_campaign(campaign_id, "campaign", trace)}
    in_play = [d["ad_id"] for d in deliveries] + [ad for _, ad in limits] + [r["ad_id"] for r in upcoming]
    for ad_id in in_play:
        if ad_id not in ads:
            ads[ad_id] = store.ad(ad_id, trace)

    peer = store.peer_context(campaign_id, as_of, trace)
    peer_deliveries = _with_evidence(store, peer["deliveries"], as_of, trace)

    referenced_ids = {
        "deliveries": _mentions(DELIVERY_MENTION, request["question"]),
        "ads": _mentions(AD_MENTION, request["question"]),
    }
    outside = [store.delivery(i, as_of, trace) for i in referenced_ids["deliveries"] if i not in delivery_ids]
    outside_records = _with_evidence(store, [d for d in outside if d], as_of, trace)
    for record in outside_records:
        record["outside_case_scope"] = True
    known_ads = set(ads) | {a["ad_id"] for a in peer["ads"]}
    outside_ads = [store.ad(i, trace) for i in referenced_ids["ads"] if i not in known_ads]

    for record in peer_deliveries + outside_records:
        record["scope"] = store.lookup(record["scope_id"], trace)

    return {
        "case_id": case_id,
        "as_of": as_of,
        "request": request,
        "brief": {key: brief[key] for key in ("campaign_id", "title", "text")},
        "scopes": scopes,
        "ads": [_ad_record(ads[i]) for i in sorted(ads, key=id_number)],
        "deliveries": _with_evidence(store, deliveries, as_of, trace),
        "ad_limits": [{"scope_id": s, "ad_id": a, **group} for (s, a), group in limits.items()],
        "upcoming_limits": upcoming,
        "ab_tests": store.ab_tests(delivery_ids, as_of, trace),
        "referenced_ids": referenced_ids,
        "referenced": {"deliveries": outside_records, "ads": [_ad_record(a) for a in outside_ads if a]},
        "peer": {"ads": [_ad_record(a) for a in peer["ads"]], "deliveries": peer_deliveries},
        # No trace here: these records did not exist at as_of, so they were never retrieved as evidence.
        "audit": {"hidden_after_cutoff": store.hidden_after_cutoff(case_id)},
    }


def strip_audit(dossier: dict) -> dict:
    """The dossier a planner may see: `audit` names records that did not exist yet at as_of."""
    return {key: copy.deepcopy(value) for key, value in dossier.items() if key != "audit"}


def to_json(dossier: dict, indent: int | None = None) -> str:
    return json.dumps(dossier, sort_keys=True, ensure_ascii=False, indent=indent,
                      separators=None if indent else (",", ":"))
