"""The request read into constraints. A model proposes them; here they are typed, checked and bounded."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date

EXPLICIT_ID = re.compile(r"\b(?:delivery|ad|scope)_\d+\b")
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
FLAGS = ("rollout_allowed", "comparison_wanted", "test_wanted", "creative_wanted", "needs_vision", "per_dollar_ranking")
COUNTS = ("max_bookings", "min_confirmed_outcomes")
ID_LISTS = ("scope_include", "scope_exclude", "ad_include", "ad_exclude")


@dataclass(frozen=True)
class Spec:
    deliverables: tuple = ()
    rollout_allowed: bool = True
    max_bookings: int | None = None
    scope_include: tuple = ()
    scope_exclude: tuple = ()
    ad_include: tuple = ()
    ad_exclude: tuple = ()
    min_confirmed_outcomes: int | None = None
    comparison_wanted: bool = False
    test_wanted: bool = False
    result_deadline: str | None = None
    creative_wanted: bool = False
    needs_vision: bool = False
    per_dollar_ranking: bool = False
    explicit_ids: tuple = ()
    ambiguities: tuple = ()


def client_ads(dossier: dict) -> set:
    campaign = dossier["request"]["campaign_id"]
    return {a["ad_id"] for a in dossier["ads"] if a["ad_source"] == "campaign" and a["campaign_id"] == campaign}


def _is_date(value: str) -> bool:
    if not ISO_DATE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _text_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def parse_spec(raw, dossier: dict) -> Spec:
    """Never raises: a field the model got wrong keeps its safe default and is noted."""
    notes: list[str] = []
    if not isinstance(raw, dict):
        notes.append("the request reading was not an object")
        raw = {}
    fields: dict = {}

    def bad(name):
        notes.append(f"{name} ignored: wrong type or value {raw[name]!r:.60}")

    for name in FLAGS:
        if raw.get(name) is not None:
            fields[name] = raw[name] if isinstance(raw[name], bool) else bad(name)
    for name in COUNTS:
        value = raw.get(name)
        if value is not None:
            if type(value) is int and value >= 0:
                fields[name] = value
            else:
                bad(name)
    deadline = raw.get("result_deadline")
    if deadline is not None:
        if isinstance(deadline, str) and _is_date(deadline):
            fields["result_deadline"] = deadline
        else:
            bad("result_deadline")
    if raw.get("deliverables") is not None:
        if _text_list(raw["deliverables"]):
            fields["deliverables"] = tuple(raw["deliverables"])
        else:
            bad("deliverables")

    known_scopes = {s["scope_id"] for s in dossier["scopes"]}
    known_ads = client_ads(dossier)
    for name in ID_LISTS:
        value = raw.get(name)
        if value is None:
            continue
        if not _text_list(value):
            bad(name)
            continue
        known = known_scopes if name.startswith("scope") else known_ads
        notes += [f"{name}: {v} is not in this case" for v in value if v not in known]
        fields[name] = tuple(v for v in value if v in known)

    if _text_list(raw.get("ambiguities")):
        notes += raw["ambiguities"]
    question = dossier["request"]["question"] or ""
    fields = {k: v for k, v in fields.items() if v is not None}
    return Spec(**fields, explicit_ids=tuple(dict.fromkeys(EXPLICIT_ID.findall(question))), ambiguities=tuple(notes))


def build_messages(dossier: dict, prompt: str) -> list[dict]:
    """What the model reads to extract constraints. No results and no metrics: it reads the request only."""
    request = dossier["request"]
    keys = ("objective", "budget_usd", "as_of", "decision_deadline", "success_event", "secondary_metric",
            "secondary_operator", "secondary_limit_pct", "outcome_value_usd", "incentive_cost_usd")
    payload = {
        "case_id": dossier["case_id"],
        "request": {k: request[k] for k in keys},
        "question": request["question"],
        "notes": [{"id": g["current"]["limit_id"], "scope_id": g["scope_id"], "ad_id": g["ad_id"],
                   "max_spend_usd": g["current"]["max_spend_usd"],
                   "remaining_capacity": g["current"]["remaining_capacity"], "text": g["current"]["reason"]}
                  for g in dossier["ad_limits"]],
        "scopes": [{"id": s["scope_id"], "eligible": s["eligible"] == 1,
                    "label": " / ".join(str(s[k]) for k in ("country", "region", "platform", "channel") if s.get(k))}
                   for s in dossier["scopes"]],
        "ads": [{"id": a["ad_id"], "copy": a["ad_copy"], "cta": a["cta"], "media": a["media_type"]}
                for a in dossier["ads"] if a["ad_id"] in client_ads(dossier)],
        "comparisons": [t["comparison_id"] for t in dossier["ab_tests"]],
    }
    return [{"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}]
