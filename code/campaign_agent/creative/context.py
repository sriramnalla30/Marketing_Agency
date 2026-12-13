"""What the planner is shown about tests and creative, and the one rule that can refuse a test."""
from __future__ import annotations

from ..metrics.types import MetricBundle


def test_gate(terms, bundle: MetricBundle, wanted: bool, unread=()) -> tuple[bool, str]:
    """(is a test wanted, why none is allowed). A note may allow one only while an ad's count is a settled zero."""
    if any(u["kind"] == "conditional_test" for u in unread):
        return False, "No follow-up test: a condition on it could not be verified."
    for term in terms:
        if term.kind != "conditional_test":
            continue
        rows = [c for c in bundle.candidates if c.ad_id == term.ad_id]
        counts = [c.result.outcomes for c in [c for c in rows if c.eligible] or rows]
        if counts and all(count == 0 for count in counts):
            wanted = True
            continue
        settled = counts and None not in counts
        state = f"it is {sum(counts)}" if settled else "its count has not settled"
        return False, f"No follow-up test: the note allows one only at a settled count of zero for {term.ad_id}, and {state}."
    return wanted, ""


def comparisons_wanted(dossier: dict, comparison: bool, test: bool) -> bool:
    question = dossier["request"]["question"] or ""
    return comparison or test or any(t["comparison_id"] in question for t in dossier["ab_tests"])


def segment_rows(bundle: MetricBundle) -> list:
    """Each played stretch of video. Code marks the one that drew the most clicks for each ad."""
    best: dict = {}
    for s in bundle.segments:
        rate = s.cta_per_100_starts
        if rate is not None and (s.ad_id not in best or rate > best[s.ad_id].cta_per_100_starts):
            best[s.ad_id] = s
    rows = []
    for s in bundle.segments:
        row = {"segment_id": s.segment_report_id, "ad_id": s.ad_id, "scope_id": s.scope_id, "timestamp": s.timestamp,
               "starts": s.starts, "ends": s.ends, "cta_clicks": s.cta_clicks,
               "cta_clicks_per_100_starts": s.cta_per_100_starts, "retention": s.retention}
        if best.get(s.ad_id) is s:
            row["best_cta"] = True
        rows.append(row)
    return rows


def peer_ads(dossier: dict) -> list:
    """Other brands' ads, only when the question speaks of peers or names one of their brands."""
    question = (dossier["request"]["question"] or "").lower()
    peers = dossier["peer"]["ads"]
    asked = "peer" in question or any(a["brand"] and a["brand"].lower() in question for a in peers)
    return list(peers) if asked else []


def media_ads(dossier: dict, bundle: MetricBundle) -> list:
    """Whose media to look at first: ads the question names, then the placements in play, then peers if asked."""
    named = list(dossier["referenced_ids"]["ads"])
    in_play = [c.ad_id for c in bundle.reportable()]
    peers = [a["ad_id"] for a in peer_ads(dossier)]
    return list(dict.fromkeys([*named, *peers, *in_play]))
