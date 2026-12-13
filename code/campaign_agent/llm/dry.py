"""Stands in for the model in a dry run: reads no rules and accepts the drafted plan. No network, no key."""
from __future__ import annotations

import json

from .client import FakeBackend, LLMClient
from .env import Settings

SETTINGS = Settings(api_key="", base_url="", model_text="dry/text", model_vision="dry/vision",
                    model_escalate="dry/escalate", max_concurrency=1, timeout_s=0.0, temperature=0.0,
                    price_input=0.0, price_output=0.0)


def _reply(model: str, messages: list, params: dict) -> dict:
    system, content = messages[0]["content"], messages[1]["content"]
    if system.startswith("You check one advertisement"):
        return {"meets": None, "evidence": "", "shows": ""}
    if system.startswith("You read one advertising budget request"):
        return {"terms": []}
    payload = json.loads(content[0]["text"] if isinstance(content, list) else content)
    fund = [{"ad_id": f["ad_id"], "scope_id": f["scope_id"]} for f in payload.get("draft", {}).get("fund", [])]
    return {"fund": fund, "rationale": "Dry run: the drafted plan, not reviewed by a model."}


def dry_client() -> LLMClient:
    return LLMClient(FakeBackend(_reply), SETTINGS)
