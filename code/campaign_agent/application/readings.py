"""The model's reading of a request's booking rules, saved by an earlier run, and a stand-in model that says it
again. Offline planning works from this: the quotes are checked against the records once more, and without a saved
reading nothing is booked."""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..config import CODE_DIR
from ..llm.client import FakeBackend, LLMClient
from ..llm.dry import SETTINGS
from ..planning.verify_terms import sources

SCENARIO_ID = re.compile(r"[A-Za-z0-9_\-]+")  # it names a file
DEFAULT_FOLDERS = (CODE_DIR / "traces", CODE_DIR / "runs" / "sample_marketing_requests" / "cases")
SPEC_PROMPT = "You read one advertising budget request"
CHECK_PROMPT = "You check one advertisement"


class TraceReadings:
    def __init__(self, folders):
        self.folders = tuple(Path(folder) for folder in folders)

    @classmethod
    def default(cls) -> "TraceReadings":
        return cls(DEFAULT_FOLDERS)

    def reading_for(self, scenario_id: str) -> dict | None:
        if not SCENARIO_ID.fullmatch(scenario_id or ""):
            return None
        for folder in self.folders:
            try:
                trace = json.loads((folder / f"{scenario_id}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            # A case that failed has no reading; its trace must not pass for one with no rules.
            if isinstance(trace, dict) and isinstance(trace.get("spec"), dict) and isinstance(trace.get("terms"), list):
                request = trace.get("request") if isinstance(trace.get("request"), dict) else {}
                return {"terms": trace["terms"], "spec": trace["spec"],
                        "rejected_terms": trace.get("rejected_terms") or [], "question": request.get("question"),
                        **_review(trace)}
        return None


def _review(trace: dict) -> dict:
    """What the run's review changed: `declined` are the [ad_id, scope_id] bookings code drafted and it did not make,
    `withheld` says it spent less than the draft, not merely the same money elsewhere. Its reasons are often ones no
    rule in code can restate, such as what an image shows."""
    def pairs(items) -> list:
        return [[a["ad_variant_id"], a["scope"]["scope_id"]] for a in items]

    try:
        kept, drafted = json.loads(trace["final_row"]["allocations_json"]), trace["draft"]
        made = pairs(kept)
        withheld = sum(a["allocation_usd"] for a in kept) < sum(a["allocation_usd"] for a in drafted)
        return {"declined": [pair for pair in pairs(drafted) if pair not in made], "withheld": withheld}
    except (KeyError, TypeError, ValueError):
        return {"declined": [], "withheld": False}


def visible_reading(reading: dict, dossier: dict) -> dict:
    """The reading without rules from records that do not exist at this cutoff: a note not yet written does not
    apply, and must not count as a rule that could not be read."""
    known = sources(dossier)

    def here(term) -> bool:
        return isinstance(term, dict) and term.get("source_id") in known

    return {"terms": [t for t in reading.get("terms") or [] if here(t)], "spec": reading.get("spec") or {},
            "rejected_terms": [r for r in reading.get("rejected_terms") or [] if here(r.get("term"))]}


def unread_notes(dossier: dict, saved_at: dict) -> list[str]:
    """Booking notes in force here that the saved reading, made from `saved_at`, was never shown."""
    shown = {group["current"]["limit_id"] for group in saved_at["ad_limits"]}
    return [g["current"]["limit_id"] for g in dossier["ad_limits"]
            if g["current"]["limit_id"] not in shown and (g["current"]["reason"] or "").strip()]


def replay_client(reading: dict) -> LLMClient:
    """Says the saved reading again, judges no picture, and accepts the plan code drafted. No model, no cost."""
    spec = {k: v for k, v in (reading.get("spec") or {}).items() if k != "explicit_ids"}
    # Refused rules go back too, so that a restriction which could not be read still holds its booking.
    refused = [r["term"] for r in reading.get("rejected_terms") or [] if isinstance(r.get("term"), dict)]
    said = {**spec, "terms": [*(reading.get("terms") or []), *refused]}

    def reply(model: str, messages: list, params: dict) -> dict:
        system, content = messages[0]["content"], messages[1]["content"]
        if system.startswith(SPEC_PROMPT):
            return said
        if system.startswith(CHECK_PROMPT):
            return {"meets": None, "evidence": "", "shows": ""}
        payload = json.loads(content[0]["text"] if isinstance(content, list) else content)
        fund = [{"ad_id": f["ad_id"], "scope_id": f["scope_id"]} for f in payload.get("draft", {}).get("fund", [])]
        return {"fund": fund, "rationale": ""}

    return LLMClient(FakeBackend(reply), SETTINGS)
