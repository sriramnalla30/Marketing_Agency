"""Completed tests reported from the records, and the wording of a proposed one. The model adds interpretation only."""
from __future__ import annotations

import re

from ..data.store import id_number
from ..metrics.types import MetricBundle, Result
from ..output.rationale import dollars

NOT_RANDOM = re.compile(r"\b(?:no|not|without|never|non)\b[\s-]*(?:\w+\s+){0,2}randomi"
                        r"|randomi[sz]\w*\s+(?:\w+\s+){0,2}(?:failed|broke|was not|were not)", re.IGNORECASE)
SENTENCES = re.compile(r"(?<=[.!?])\s+")


def words(name: str) -> str:
    return name.replace("_", " ")


def _deliveries(dossier: dict) -> dict:
    groups = (dossier["peer"]["deliveries"], dossier["referenced"]["deliveries"], dossier["deliveries"])
    return {d["delivery_id"]: d for group in groups for d in group}


def _result(result: Result, request: dict) -> str:
    primary, secondary = result.primary, result.secondary
    facts = []
    if result.spend_usd is not None:
        facts.append(f"{dollars(result.spend_usd)} spent")
    if result.outcomes is not None:
        facts.append(f"{result.outcomes} outcomes")
    if primary.value is None:
        facts.append(f"{words(primary.name)} {primary.status}")
    elif primary.name == "cost_per_outcome":
        facts.append(f"{dollars(primary.value)} per outcome")
    elif primary.name == "net_value":
        sign = "-" if primary.value < 0 else ""
        facts.append(f"net value {sign}{dollars(abs(primary.value))}")
    text = ", ".join(facts)
    metric = words(secondary.name)
    if secondary.value is None:
        until = f" until {secondary.settles_on}" if secondary.settles_on else ""
        return f"{text}; {metric} {secondary.status}{until}"
    verdict = "meets" if secondary.meets_limit else "misses"
    counts = f" ({secondary.numerator:g} of {secondary.denominator:g})" if secondary.denominator else ""
    return f"{text}; {metric} {secondary.value:g}%{counts}, {verdict} the {secondary.limit:g}% limit"


def _arm_sentence(arm, records: dict, request: dict) -> str:
    named = ", ".join(f"{i}: {records[i]['ad_id']}" if i in records else i for i in arm.delivery_ids)
    if arm.result is not None:
        return f"{arm.arm_id} ({named}) - {_result(arm.result, request)}."
    parts = "; ".join(f"{p.delivery_ids[0]}: {_result(p, request)}" for p in arm.parts)
    reason = words(arm.pooling_blocked_reason or "no records")
    return f"{arm.arm_id} ({named}) - not pooled because of {reason}. {parts}."


def _differences(dossier: dict, arms: list, records: dict) -> list:
    """What differs between the arms, taken over every delivery of each, from the ad catalogue and the reports."""
    ads = {a["ad_id"]: a for a in [*dossier["peer"]["ads"], *dossier["referenced"]["ads"], *dossier["ads"]]}
    sides = [[records.get(i) for i in a.delivery_ids] for a in arms if a.delivery_ids]
    if len(sides) < 2 or any(d is None or d["ad_id"] not in ads for side in sides for d in side):
        return []

    def differs(value) -> bool:
        return len({frozenset(value(d) for d in side) for side in sides}) > 1

    def of_ad(field):
        return lambda d: ads[d["ad_id"]][field]

    found = [label for field, label in (("ad_copy", "ad copy"), ("cta", "call to action")) if differs(of_ad(field))]
    formats = [" and ".join(sorted({ads[d["ad_id"]]["media_type"] or "text only" for d in side})) for side in sides]
    if len(set(formats)) > 1:
        found.append(f"creative format ({' vs '.join(formats)})")
    elif differs(of_ad("media_path")):
        found.append("creative file")
    windows = [sorted({(s["segment_start_ms"], s["segment_end_ms"]) for d in side for s in d["video_segments"]})
               for side in sides]
    played = [", ".join(f"{start / 1000:g}-{end / 1000:g}s" for start, end in side) for side in windows]
    if len({ads[d["ad_id"]]["media_path"] for side in sides for d in side}) == 1 and len(set(played)) > 1:
        found.append(f"section of the video played ({' vs '.join(p or 'none' for p in played)})")
    totals = {None if any(d["spend_usd"] is None for d in side) else round(sum(d["spend_usd"] for d in side), 2)
              for side in sides}
    if len(totals) > 1:
        found.append("spend")
    if differs(lambda d: d["scope_id"]):
        found.append("placement scope")
    return found


def _assignment(arms: list) -> str:
    text = " ".join(a.assignment_method or "" for a in arms)
    if "randomi" in text.lower() and not NOT_RANDOM.search(text):
        return "The arms were randomised."
    return "Delivery was not recorded as randomised, so the difference is not proof of cause."


def _shared(texts: list) -> list:
    """The sentences every arm's note agrees on; the whole notes when they share none."""
    split = [SENTENCES.split(text) for text in texts]
    common = [s for s in split[0] if all(s in other for other in split[1:])] if split else []
    return [" ".join(common)] if common else texts


def facts(dossier: dict, bundle: MetricBundle) -> list:
    """Each completed test as code sees it: its id, arms, what differs and what was held fixed."""
    request, records, found = dossier["request"], _deliveries(dossier), []
    for test in sorted(dossier["ab_tests"], key=lambda t: id_number(t["comparison_id"])):
        arms = [a for a in bundle.arms if a.comparison_id == test["comparison_id"]]
        if not arms:
            continue
        stated = lambda name: list(dict.fromkeys(getattr(a, name) for a in arms if getattr(a, name)))
        found.append({
            "comparison_id": test["comparison_id"],
            "arms": [a.arm_id for a in arms],
            "varied": _differences(dossier, arms, records) or stated("changed_element") or ["not recorded"],
            "held_fixed": _shared(stated("held_fixed")) or ["not recorded"],
            "results": [_arm_sentence(a, records, request) for a in arms],
            "assignment": _assignment(arms),
            "recorded_change": stated("changed_element"),
        })
    return found


def analyzed_comparisons(dossier: dict, bundle: MetricBundle, findings: dict) -> list:
    return [{
        "status": "analyzed", "comparison_id": f["comparison_id"], "arms": f["arms"], "varied": f["varied"],
        "held_fixed": f["held_fixed"],
        "finding": " ".join(part for part in (*f["results"], f["assignment"], findings.get(f["comparison_id"], ""))
                            if part),
    } for f in facts(dossier, bundle)]


def proposed_comparison(test: dict, request: dict, fields: dict) -> dict | None:
    """None when the design lacks two arms, a change and a rule."""
    if len(test["arms"]) < 2 or not test["varied"] or not test["decision_rule"]:
        return None
    rule = test["decision_rule"]
    number = f"{request['secondary_limit_pct']:g}"
    limit = f"{number}%"
    if not re.search(rf"(?<![\d.]){re.escape(number)}(?:\.0+)?\s*%", rule):
        rule = (f"{rule.rstrip('.')}. Both arms must keep {words(request['secondary_metric'])} "
                f"{request['secondary_operator']} {limit}.")
    return {"status": "proposed", "comparison_id": None, "arms": test["arms"], "varied": test["varied"],
            "held_fixed": test["held_fixed"], "decision_rule": rule, **fields}
