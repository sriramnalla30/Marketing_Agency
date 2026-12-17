"""The one picture of an answer, built by code from the facts the writer pointed at."""
from __future__ import annotations

from ..application.contracts import Bar, Visual
from .types import FactLedger

TYPES = ("bar", "bar_with_limit", "timeline", "allocation", "segments", "table")
TITLES = {"cost": "Cost per outcome", "rate": "Guardrail rate", "allocation": "Where the budget goes",
          "segment": "Button clicks per 100 playbacks", "format": "Ads by format", "rank": "Total budget",
          "outcomes": "Outcomes", "spend": "Spend"}
MOST_BARS = 8


def _short(label: str) -> str:
    if label.startswith("Planned for "):
        return label.removeprefix("Planned for ")
    for mark in (", ", " of "):
        if mark in label:
            return label.split(mark, 1)[1]
    return label


def _bar(fact) -> Bar:
    return Bar(label=_short(fact.label), value=float(fact.value), display=fact.display, note=fact.formula,
               fact_id=fact.id, status=fact.status)


def _numeric(fact) -> bool:
    return isinstance(fact.value, (int, float)) and not isinstance(fact.value, bool)


def _allocation(ledger: FactLedger) -> Visual | None:
    facts = ledger.all()
    start = max((n for n, f in enumerate(facts) if f.group == "budget"), default=0)  # the last plan only
    found = [f for f in facts[start:] if f.group in ("allocation", "unallocated")]
    if not found:
        return None
    bars = tuple(_bar(f) for f in found[:-1] if f.group == "allocation")
    held = [f for f in found if f.group == "unallocated"][-1:]
    bars += tuple(_bar(f).model_copy(update={"label": "Held back"}) for f in held)
    return Visual(type="allocation", title=TITLES["allocation"], unit="usd_cents", bars=bars)


def build(spec, ledger: FactLedger) -> Visual | None:
    """`spec` is what the writer asked for: {"type", "fact_ids"}. None: nothing worth drawing."""
    spec = spec if isinstance(spec, dict) else {}
    kind = spec.get("type")
    if any(f.group == "allocation" for f in ledger.all()) or kind == "allocation":
        return _allocation(ledger)
    if kind not in TYPES:
        return None
    ids = spec.get("fact_ids")
    named = [ledger.get(str(i)) for i in ids] if isinstance(ids, list) else []
    values = [f for f in named if f and _numeric(f) and f.group != "limit"]
    if not values:
        return None
    unit = values[0].unit
    values = [f for f in values if f.unit == unit][:MOST_BARS]
    limit = next((f for f in ledger.all() if f.group == "limit" and f.unit == unit and _numeric(f)), None)
    if kind == "bar_with_limit" and limit is None:
        kind = "bar"
    if kind == "bar" and limit is not None and values[0].group == "rate":
        kind = "bar_with_limit"
    if len(values) < 2 and kind != "bar_with_limit":
        return None
    return Visual(type=kind, title=TITLES.get(values[0].group or "", ""), unit=unit,
                  bars=tuple(map(_bar, values)), limit=float(limit.value) if kind == "bar_with_limit" else None,
                  limit_display=limit.display if kind == "bar_with_limit" else "")
