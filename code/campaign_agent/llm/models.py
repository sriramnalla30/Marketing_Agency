"""What each model accepts and costs. Prices: GET /v1/models on 2026-12-13, USD per 1M tokens."""
from __future__ import annotations

import re

from .env import Settings

PRICES = {
    "openai/gpt-6-luna": (0.1, 0.5),
    "openai/gpt-4.1-mini": (0.4, 1.6),
    "openai/gpt-5.4-mini": (0.75, 4.5),
    "openai/gpt-6.1-terra": (1.0, 5.0),
}
REASONING = re.compile(r"^(openai/)?(gpt-5|gpt-6|o1|o3|o4)")
# Hidden reasoning is billed as output and counts against the limit, so leave room for it.
REASONING_ROOM = 4000


def params_for(model: str, temperature: float, max_tokens: int) -> dict:
    if REASONING.match(model):
        return {"max_completion_tokens": max_tokens + REASONING_ROOM, "reasoning_effort": "low"}
    return {"max_tokens": max_tokens, "temperature": temperature}


def price_for(model: str, settings: Settings) -> tuple[float, float] | None:
    if settings.price_input is not None and settings.price_output is not None:
        return settings.price_input, settings.price_output
    return PRICES.get(model)
