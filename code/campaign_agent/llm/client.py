"""One way to ask a model for a JSON object: retries, fallbacks, caching and usage in one place."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass

from .cache import DiskCache
from .env import ConfigError, Settings
from .models import params_for, price_for
from .usage import UsageRow

BACKOFF = (1, 3, 9)
# Set by the test suite and inherited by what it starts: a test must never be able to spend money.
OFFLINE = "CAMPAIGN_AGENT_OFFLINE"
SURROGATES = re.compile("[\ud800-\udfff]")


class LLMError(Exception):
    pass


class FatalLLMError(LLMError):
    """No point trying other cases: the key or the credit is the problem."""


class BackendError(Exception):
    def __init__(self, status: int | None, message: str):
        super().__init__(message)
        self.status = status  # None: no HTTP answer (connection or timeout)
        self.message = message


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON as the model wrote it


@dataclass(frozen=True)
class Reply:
    text: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None = None
    tool_calls: tuple = ()


# A scripted reply under this key asks for tools: [(name, arguments), ...]
FAKE_CALLS = "__tool_calls__"


class FakeBackend:
    """Answers from a list, for tests and dry runs. A callable is asked instead."""

    def __init__(self, replies):
        self.replies = replies if callable(replies) else list(replies)
        self.calls: list = []
        self._lock = threading.Lock()

    def complete(self, model: str, messages: list, params: dict) -> Reply:
        with self._lock:
            self.calls.append((model, messages, dict(params)))
            item = self.replies(model, messages, params) if callable(self.replies) else self.replies.pop(0)
        if isinstance(item, BackendError):
            raise item
        if isinstance(item, dict) and FAKE_CALLS in item:
            calls = tuple(ToolCall(f"call_{len(self.calls)}_{n}", name, json.dumps(arguments))
                          for n, (name, arguments) in enumerate(item[FAKE_CALLS]))
            return Reply("", len(json.dumps(messages)) // 4, 20 * len(calls), None, calls)
        text = item if isinstance(item, str) else json.dumps(item)
        return Reply(text, len(json.dumps(messages)) // 4, len(text) // 4)


class OpenAIBackend:
    """Any OpenAI-compatible endpoint; here AIRouter."""

    def __init__(self, settings: Settings):
        if os.environ.get(OFFLINE):
            raise ConfigError(f"live model calls are switched off ({OFFLINE} is set); run with --dry-run")
        from openai import OpenAI  # imported here so tests and dry runs need no network library

        self._secret = settings.api_key
        self._client = OpenAI(api_key=settings.api_key, base_url=settings.base_url, timeout=settings.timeout_s,
                              max_retries=0)

    def complete(self, model: str, messages: list, params: dict) -> Reply:
        import openai

        try:
            response = self._client.chat.completions.create(model=model, messages=messages, **params)
        except openai.APIStatusError as error:
            raise BackendError(error.status_code, self._clean(error)) from None
        except openai.APIConnectionError as error:  # includes timeouts
            raise BackendError(None, self._clean(error)) from None
        usage = response.usage
        cost = None
        for holder in (usage, response):
            found = (getattr(holder, "model_extra", None) or {}).get("total_cost")
            if isinstance(found, (int, float)):
                cost = float(found)
                break
        message = response.choices[0].message if response.choices else None
        text = (message.content if message else None) or ""
        calls = tuple(ToolCall(c.id, c.function.name, c.function.arguments or "{}")
                      for c in (getattr(message, "tool_calls", None) or ()) if getattr(c, "function", None))
        return Reply(text, getattr(usage, "prompt_tokens", 0) or 0, getattr(usage, "completion_tokens", 0) or 0, cost,
                     calls)

    def _clean(self, error: Exception) -> str:
        text = str(error)
        return (text.replace(self._secret, "***") if self._secret else text)[:300]


def parse_object(text: str) -> dict | None:
    """The first JSON object in the reply, or None. Neither a cut-off object nor an array is replaced by its parts."""
    start = text.find("{")
    if start < 0 or text.lstrip().startswith("[") or text[:start].rstrip().endswith("["):
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(text, start)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _clean(value):
    """Drop half characters, which cannot be written to a UTF-8 file."""
    if isinstance(value, str):
        return SURROGATES.sub("", value)
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, dict):
        return {_clean(k): _clean(v) for k, v in value.items()}
    return value


def _with_images(messages: list, images: list) -> list:
    index = max(i for i, m in enumerate(messages) if m["role"] == "user")
    parts = [{"type": "text", "text": messages[index]["content"]}]
    for image in images:
        url = "data:image/jpeg;base64," + base64.b64encode(image).decode("ascii")
        parts.append({"type": "image_url", "image_url": {"url": url, "detail": "low"}})
    return [*messages[:index], {**messages[index], "content": parts}, *messages[index + 1:]]


class LLMClient:
    def __init__(self, backend, settings: Settings, cache: DiskCache | None = None, read_cache: bool = True,
                 sleep=time.sleep):
        self.backend, self.settings, self.cache = backend, settings, cache
        self.read_cache, self.sleep = read_cache, sleep
        self._no_format: set = set()  # models that refused response_format

    def chat_json(self, purpose: str, messages: list, *, usage: list, model: str | None = None,
                  prompt_version: str = "v1", images: list | None = None, max_tokens: int = 1500) -> dict:
        model = model or self.settings.model_text
        key = None
        if self.cache:
            hashes = [hashlib.sha256(i).hexdigest() for i in images or []]
            shaping = [self.settings.base_url, self.settings.temperature, max_tokens]
            key = self.cache.key(model, prompt_version, messages, hashes, shaping)
            hit = self.cache.get(key) if self.read_cache else None
            if hit and isinstance(hit.get("data"), dict) and hit.get("replies"):
                usage.extend(UsageRow(purpose, model, prompt_version, r["input_tokens"], r["output_tokens"],
                                      r["cost_usd"], 0, True, n) for n, r in enumerate(hit["replies"], 1))
                return hit["data"]
        sent = _with_images(messages, images) if images else messages
        rows: list = []
        try:
            data = self._ask(purpose, model, prompt_version, sent, rows, max_tokens)
        finally:
            usage.extend(rows)  # a failed call was still paid for
        if self.cache:
            self.cache.put(key, {"data": data, "replies": [
                {"input_tokens": r.input_tokens, "output_tokens": r.output_tokens, "cost_usd": r.cost_usd}
                for r in rows]})
        return data

    def chat_tools(self, purpose: str, messages: list, tools: list, *, usage: list, model: str | None = None,
                   prompt_version: str = "v1", effort: str = "low", tool_choice="auto",
                   max_tokens: int = 2000) -> Reply:
        """One step of a tool-calling conversation: the reply holds either tool calls or text. Never cached."""
        model = model or self.settings.model_text
        params = params_for(model, self.settings.temperature, max_tokens)
        if "reasoning_effort" in params:
            params["reasoning_effort"] = effort
        params.update(tools=tools, tool_choice=tool_choice, parallel_tool_calls=True)
        retries = attempt = 0
        while True:
            attempt += 1
            started = time.monotonic()
            try:
                reply = self.backend.complete(model, messages, params)
            except BackendError as error:
                if error.status in (401, 402, 403):
                    reason = "out of AIRouter credits" if error.status == 402 else "the API key was refused"
                    raise FatalLLMError(f"{error.status}: {reason}") from None
                optional = next((p for p in ("parallel_tool_calls", "reasoning_effort") if p in params), None)
                if error.status == 400 and optional:
                    params.pop(optional)
                    continue
                transient = error.status is None or error.status == 429 or error.status >= 500
                if not transient or retries >= len(BACKOFF):
                    raise LLMError(f"model call failed ({error.status}): {error.message}") from None
                self.sleep(BACKOFF[retries])
                retries += 1
                continue
            usage.append(self._row(purpose, model, prompt_version, reply, started, attempt))
            return reply

    def _ask(self, purpose, model, prompt_version, messages, usage, max_tokens):
        use_format = model not in self._no_format
        effort_allowed = True
        attempt = retries = unreadable = 0
        while True:
            params = params_for(model, self.settings.temperature, max_tokens)
            if use_format:
                params["response_format"] = {"type": "json_object"}
            if not effort_allowed:
                params.pop("reasoning_effort", None)
            attempt += 1
            started = time.monotonic()
            try:
                reply = self.backend.complete(model, messages, params)
            except BackendError as error:
                if error.status in (401, 402, 403):
                    reason = "out of AIRouter credits" if error.status == 402 else "the API key was refused"
                    raise FatalLLMError(f"{error.status}: {reason}") from None
                if error.status == 400 and use_format:
                    use_format = False
                    continue
                if error.status == 400 and effort_allowed and "reasoning_effort" in params:
                    effort_allowed = False
                    continue
                transient = error.status is None or error.status == 429 or error.status >= 500
                if not transient or retries >= len(BACKOFF):
                    raise LLMError(f"model call failed ({error.status}): {error.message}") from None
                self.sleep(BACKOFF[retries])
                retries += 1
                continue
            row = self._row(purpose, model, prompt_version, reply, started, attempt)
            usage.append(row)
            data = parse_object(reply.text)
            if data is not None:
                if not use_format and effort_allowed:  # dropping the format alone is what made it work
                    self._no_format.add(model)
                return _clean(data)
            unreadable += 1
            if unreadable > 1:
                raise LLMError("the model did not return a JSON object, twice")
            max_tokens *= 2  # an empty or cut-off reply usually means the limit was too low

    def _row(self, purpose, model, prompt_version, reply, started, attempt) -> UsageRow:
        cost = reply.cost_usd
        price = price_for(model, self.settings)
        if cost is None and price:
            cost = (reply.input_tokens * price[0] + reply.output_tokens * price[1]) / 1e6
        return UsageRow(purpose, model, prompt_version, reply.input_tokens, reply.output_tokens, cost,
                        int((time.monotonic() - started) * 1000), False, attempt)
