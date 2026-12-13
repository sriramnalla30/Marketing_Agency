"""The model's creative suggestions, kept only where they point at real ads and records."""
from __future__ import annotations

from ..metrics.types import MetricBundle
from ..planning.spec import client_ads


def _known_ids(dossier: dict) -> set:
    groups = (dossier["deliveries"], dossier["referenced"]["deliveries"], dossier["peer"]["deliveries"])
    ads = (dossier["ads"], dossier["referenced"]["ads"], dossier["peer"]["ads"])
    deliveries = [d for group in groups for d in group]
    reports = {row["report_id"] for d in deliveries
               for series in (*d["outcomes"].values(), *d["secondaries"].values()) for row in series["history"]}
    return ({dossier["case_id"]} | {a["ad_id"] for group in ads for a in group}
            | {d["delivery_id"] for d in deliveries} | reports
            | {s["scope_id"] for s in dossier["scopes"]} | {t["comparison_id"] for t in dossier["ab_tests"]}
            | {g["current"]["limit_id"] for g in dossier["ad_limits"]})


def recommendations(items, dossier: dict, bundle: MetricBundle, dropped: list | None = None) -> list:
    """A timestamp is taken from the segment report it cites, never from the model. `dropped` collects why a
    suggestion was not kept."""
    ads, segments = client_ads(dossier), {s.segment_report_id: s for s in bundle.segments}
    known, kept = _known_ids(dossier), []
    dropped = [] if dropped is None else dropped
    for item in items:
        ad_id = item.get("ad_variant_id")
        if ad_id is not None and ad_id not in ads:
            dropped.append(f"a creative suggestion was dropped: {ad_id} is not an ad of this campaign")
            continue
        if not item.get("element") or not item.get("proposed_change"):
            dropped.append(f"a creative suggestion for {ad_id} was dropped: it names no element or no change")
            continue
        source_id, reference = item.get("source_id"), item.get("reference")
        if source_id in segments:
            reference = segments[source_id].timestamp
        elif source_id not in known:
            source_id = ad_id or dossier["case_id"]
        entry = {"ad_variant_id": ad_id, "element": item["element"], "proposed_change": item["proposed_change"],
                 "reference": reference, "reason": item.get("reason"), "source_id": source_id}
        kept.append({k: v for k, v in entry.items() if v or k == "ad_variant_id"})
    return kept
