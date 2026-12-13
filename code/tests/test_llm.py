"""LLM layer: settings, model parameters, disk cache, JSON client, usage. No network and no real .env."""
import base64
import dataclasses
from concurrent.futures import ThreadPoolExecutor

import pytest

from campaign_agent.llm.cache import DiskCache
from campaign_agent.llm.client import BackendError, FakeBackend, FatalLLMError, LLMClient, LLMError
from campaign_agent.llm.env import ConfigError, Settings, load_settings, require_live
from campaign_agent.llm.models import params_for, price_for
from campaign_agent.llm.usage import UsageRow, summarise

KEY, MSGS = "sk-test-SECRET-123", [{"role": "user", "content": "Reply in JSON."}]
PRICED = {"price_input": 1.0, "price_output": 2.0}
BASE = dict(api_key=KEY, base_url="http://fake.invalid/v1", model_text="test/text", model_vision="test/vision",
            model_escalate="test/big", max_concurrency=2, timeout_s=5.0, temperature=0.0,
            price_input=None, price_output=None)


def make_client(replies, **options):
    backend, sleeps = FakeBackend(replies), []
    client = LLMClient(backend, Settings(**{**BASE, **PRICED}), sleep=sleeps.append, **options)
    return client, backend, sleeps


def ask(client, usage=None, **kwargs):
    return client.chat_json("spec", MSGS, usage=[] if usage is None else usage, **kwargs)


def test_env_file_beats_environ_and_tolerates_syntax(tmp_path):
    env_file = tmp_path / "test.env"
    env_file.write_text('# comment\nexport OPENAI_API_KEY="from-file"\nLLM_MODEL_TEXT=\'file/text\'\n'
                        "OPENAI_BASE_URL=\n\nLLM_MAX_CONCURRENCY=3\n", encoding="utf-8")
    environ = {"OPENAI_API_KEY": "from-environ", "OPENAI_BASE_URL": "http://environ/v1", "LLM_TIMEOUT_S": "  ",
               "LLM_TEMPERATURE": "0.5", "PRICE_INPUT_PER_1M_USD": "1.5", "PRICE_OUTPUT_PER_1M_USD": "2"}
    s = load_settings(env_file, environ)
    assert (s.api_key, s.model_text, s.base_url) == ("from-file", "file/text", "http://environ/v1")
    assert (s.max_concurrency, s.timeout_s, s.temperature, s.price_input, s.price_output) == (3, 60, 0.5, 1.5, 2.0)
    assert s.model_vision == s.model_escalate == "file/text"


def test_env_defaults_explicit_models_and_bad_numbers():
    s = load_settings(None, {})
    assert (s.max_concurrency, s.timeout_s, s.temperature, s.price_input, s.price_output) == (6, 60, 0, None, None)
    assert not (s.api_key or s.base_url or s.model_text)
    s = load_settings(None, {"LLM_MODEL_TEXT": "a/t", "LLM_MODEL_VISION": "a/v", "LLM_MODEL_ESCALATE": "a/e"})
    assert (s.model_text, s.model_vision, s.model_escalate) == ("a/t", "a/v", "a/e")
    for name in ("LLM_MAX_CONCURRENCY", "LLM_TIMEOUT_S", "LLM_TEMPERATURE", "PRICE_INPUT_PER_1M_USD",
                 "PRICE_OUTPUT_PER_1M_USD"):
        with pytest.raises(ValueError) as err:
            load_settings(None, {name: "zzz-value"})
        assert name in str(err.value) and "zzz-value" not in str(err.value)


def test_settings_are_frozen_hide_the_key_and_report_what_is_missing():
    settings = Settings(**BASE)
    assert KEY not in repr(settings) and KEY not in str(settings)
    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.api_key = "x"
    require_live(settings)
    needed = {"api_key": "OPENAI_API_KEY", "base_url": "OPENAI_BASE_URL", "model_text": "LLM_MODEL_TEXT"}
    for field, name in needed.items():
        with pytest.raises(ConfigError) as err:
            require_live(Settings(**{**BASE, field: ""}))
        assert name in str(err.value) and KEY not in str(err.value)


def test_params_and_prices_per_model():
    for model in ("openai/gpt-5-mini", "openai/gpt-6-luna", "openai/o1", "openai/o3-mini", "openai/o4-mini"):
        params = params_for(model, 0.2, 500)
        assert params["max_completion_tokens"] > 500 and params["reasoning_effort"] == "low", model
        assert "temperature" not in params and "max_tokens" not in params, model
    for model in ("openai/gpt-4o-mini", "google/gemini-2.5-flash"):
        params = params_for(model, 0.2, 500)
        assert (params["max_tokens"], params["temperature"]) == (500, 0.2) and "reasoning_effort" not in params, model
    plain, priced = Settings(**BASE), Settings(**{**BASE, **PRICED})
    assert price_for("openai/gpt-6-luna", plain) == (0.1, 0.5) and price_for("nobody/unknown", plain) is None
    assert price_for("openai/gpt-6-luna", priced) == price_for("nobody/unknown", priced) == (1.0, 2.0)


def test_disk_cache_keys_round_trip_and_corruption(tmp_path):
    cache, base = DiskCache(tmp_path / "cache"), ["m", "v1", MSGS, ["h1"]]
    key = cache.key(*base)
    changed = [cache.key(*base[:i], other, *base[i + 1:]) for i, other in enumerate(["m2", "v2", [], ["h2"]])]
    assert key == cache.key(*base) and int(key, 16) >= 0 and len({key, *changed}) == 5
    assert cache.get(key) is None
    cache.put(key, {"text": "café 😀"})
    assert cache.get(key) == {"text": "café 😀"}
    spoiled = [p.write_bytes(b"{not json\xff") for p in (tmp_path / "cache").rglob("*") if p.is_file()]
    assert spoiled and cache.get(key) is None


def test_transient_errors_back_off_and_auth_errors_are_fatal():
    for status in (429, 500, 503, None):
        client, _, sleeps = make_client([BackendError(status, "busy")] * 2 + [{"ok": True}])
        usage = []
        assert ask(client, usage) == {"ok": True} and sleeps == [1, 3] and len(usage) == 1
        client, backend, sleeps = make_client([BackendError(status, "busy")] * 4)
        with pytest.raises(LLMError) as err:
            ask(client)
        assert sleeps == [1, 3, 9] and len(backend.calls) == 4 and not isinstance(err.value, FatalLLMError)
    for status, word in ((401, ""), (402, "credit")):
        client, backend, sleeps = make_client([BackendError(status, "refused"), {"a": 1}])
        with pytest.raises(FatalLLMError) as err:
            ask(client)
        assert word in str(err.value).lower() and len(backend.calls) == 1 and sleeps == []


def test_400_drops_response_format_and_lone_surrogates_are_removed():
    reply = r'Sure: {"a": "x\ud800}", "b": [{"c": "\udfff"}], "d": "\ud83d\ude00"} and then {"e": 3}'
    client, backend, sleeps = make_client([BackendError(400, "response_format unsupported"), reply])
    assert ask(client) == {"a": "x}", "b": [{"c": ""}], "d": "😀"} and sleeps == []
    assert ["response_format" in params for _, _, params in backend.calls] == [True, False]
    client, backend, _ = make_client([BackendError(400, "bad request")] * 2)
    with pytest.raises(LLMError):
        ask(client)
    assert len(backend.calls) == 2


@pytest.mark.parametrize("bad", ["not json", "", '{"a": 1', "[1, 2]"])
def test_unparseable_reply_gets_one_retry_with_double_tokens(bad):
    (client, backend, _), usage = make_client([bad, {"ok": 1}]), []
    assert ask(client, usage, max_tokens=100) == {"ok": 1} and len(usage) == 2
    assert [params["max_tokens"] for _, _, params in backend.calls] == [100, 200]
    client, backend, _ = make_client([bad, bad, {"ok": 1}])
    with pytest.raises(LLMError):
        ask(client)
    assert len(backend.calls) == 2


def test_images_go_on_the_last_user_message():
    messages = [{"role": "user", "content": "first"}, {"role": "user", "content": "look"},
                {"role": "assistant", "content": "ok"}]
    client, backend, _ = make_client([{"a": 1}])
    client.chat_json("vision", messages, usage=[], images=[b"one", b"two"])
    sent = backend.calls[0][1]
    assert sent[0]["content"] == "first" and messages[1]["content"] == "look"
    assert sent[2] == messages[2] and {"type": "text", "text": "look"} in sent[1]["content"]
    urls = ["data:image/jpeg;base64," + base64.b64encode(b).decode() for b in (b"one", b"two")]
    images = [part["image_url"] for part in sent[1]["content"] if part["type"] == "image_url"]
    assert images == [{"url": url, "detail": "low"} for url in urls]


def test_usage_rows_cache_hits_misses_and_read_cache_false(tmp_path):
    cache = DiskCache(tmp_path)
    client, backend, _ = make_client([{"n": n} for n in (1, 2, 3, 4)], cache=cache)
    usage = []
    assert ask(client, usage) == ask(client, usage) == {"n": 1}
    [(model, _, params)], (live, hit) = backend.calls, usage  # one backend call for the two rows
    assert (model, params["max_tokens"], params["response_format"]) == ("test/text", 1500, {"type": "json_object"})
    assert (live.purpose, live.model, live.prompt_version, live.cached, hit.cached) == (
        "spec", "test/text", "v1", False, True) and live.latency_ms >= 0
    assert live.cost_usd == pytest.approx((live.input_tokens + 2 * live.output_tokens) / 1e6)
    assert (hit.input_tokens, hit.output_tokens, hit.cost_usd) == (live.input_tokens, live.output_tokens, live.cost_usd)
    for n, change in enumerate([{"prompt_version": "v2"}, {"model": "other/model"}, {"images": [b"img"]}], start=2):
        assert ask(client, **change) == {"n": n}, change
    assert ask(make_client([{"n": 9}], cache=cache, read_cache=False)[0]) == {"n": 9}
    client, backend, _ = make_client([], cache=cache)
    assert ask(client) == {"n": 9} and backend.calls == []


def test_summarise():
    row = dict(purpose="p", model="m", prompt_version="v1", input_tokens=10, output_tokens=4, cost_usd=0.5,
               latency_ms=3, attempt=1)
    assert summarise([UsageRow(**row, cached=False), UsageRow(**row, cached=True)]) == {
        "calls": 2, "cached_calls": 1, "input_tokens": 20, "output_tokens": 8, "cost_usd": 1.0}
    assert summarise([]) == {"calls": 0, "cached_calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0}
    assert summarise([UsageRow(**{**row, "cost_usd": None}, cached=False)])["input_tokens"] == 10


# ---- phase 3 review fixes ---------------------------------------------------

@pytest.mark.parametrize("bad", ['Sure:\n```json\n[{"a": 1}, {"a": 2}]\n```', 'Here: [ {"a": 1} ]'])
def test_an_array_reply_is_not_read_as_its_first_item(bad):
    client, backend, _ = make_client([bad, {"ok": 1}])
    assert ask(client) == {"ok": 1} and len(backend.calls) == 2


def test_json_mode_is_kept_when_something_else_caused_the_400():
    client, backend, _ = make_client([BackendError(400, "x"), BackendError(400, "x"), {"a": 1}, {"a": 2}])
    for _ in range(2):
        ask(client, model="openai/gpt-6-luna")
    assert "response_format" in backend.calls[-1][2]


def test_a_cached_reply_replays_every_attempt_it_cost(tmp_path):
    client, _, _ = make_client(["not json", {"ok": 1}], cache=DiskCache(tmp_path))
    live, replay = [], []
    assert ask(client, live) == ask(client, replay) == {"ok": 1}
    assert [(r.input_tokens, r.output_tokens, r.cost_usd) for r in replay] == [
        (r.input_tokens, r.output_tokens, r.cost_usd) for r in live]
    assert len(replay) == 2 and all(r.cached for r in replay)


@pytest.mark.parametrize("change", [{"temperature": 0.7}, {"base_url": "http://other.invalid/v1"}])
def test_the_cache_key_covers_what_shapes_a_reply(tmp_path, change):
    cache = DiskCache(tmp_path)
    ask(make_client([{"n": 1}], cache=cache)[0])
    backend = FakeBackend([{"n": 2}])
    other = LLMClient(backend, Settings(**{**BASE, **PRICED, **change}), cache=cache)
    assert ask(other) == {"n": 2} and len(backend.calls) == 1
    backend.replies.append({"n": 3})
    assert ask(other, max_tokens=99) == {"n": 3}


def test_many_threads_may_write_one_cache_entry(tmp_path):
    cache = DiskCache(tmp_path)

    def work(_):
        for _ in range(60):
            cache.put("same", {"x": "y" * 2000})
            cache.get("same")

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(work, range(6)))
    assert cache.get("same") == {"x": "y" * 2000}
    assert [p.name for p in tmp_path.iterdir()] == ["same.json"]
