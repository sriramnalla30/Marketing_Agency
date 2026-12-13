"""One row for every model reply and every cache hit. The usage report is built from these only."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class UsageRow:
    purpose: str
    model: str
    prompt_version: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    latency_ms: int
    cached: bool
    attempt: int


def summarise(rows) -> dict:
    return {
        "calls": len(rows),
        "cached_calls": sum(r.cached for r in rows),
        "input_tokens": sum(r.input_tokens for r in rows),
        "output_tokens": sum(r.output_tokens for r in rows),
        "cost_usd": sum(r.cost_usd for r in rows if r.cost_usd is not None),
    }
