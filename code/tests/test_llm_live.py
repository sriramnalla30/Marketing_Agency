"""One real call. Run with `python -m pytest -m live -s`; skipped otherwise."""
import pytest

from campaign_agent.llm.cache import DiskCache
from campaign_agent.llm.client import LLMClient, OpenAIBackend
from campaign_agent.llm.env import load_settings, require_live
from campaign_agent.llm.usage import summarise

MESSAGES = [{"role": "user", "content": 'Reply with the JSON object {"ok": true} and nothing else.'}]


@pytest.mark.live
def test_one_small_call_and_a_free_replay(tmp_path):
    settings = load_settings()
    require_live(settings)
    client = LLMClient(OpenAIBackend(settings), settings, cache=DiskCache(tmp_path))
    usage = []
    assert client.chat_json("smoke", MESSAGES, usage=usage, max_tokens=50) == {"ok": True}
    assert client.chat_json("smoke", MESSAGES, usage=usage, max_tokens=50) == {"ok": True}
    assert [row.cached for row in usage] == [False, True]
    print(f"\nmodel {settings.model_text}: {summarise(usage[:1])}")
