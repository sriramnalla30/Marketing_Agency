"""The search by meaning: the model reads the entries of the catalogue and says which ones are what is meant."""
from __future__ import annotations

import json

from ..llm.client import FatalLLMError, LLMError
from ..llm.env import ConfigError
from . import prompting

MOST = 3


def match(client_factory, usage: list, *, kind: str, wanted: str, message: str, entries: list[dict]) -> list | None:
    """IDs of the entries that are what is meant, best first. None: the search did not run, which proves nothing."""
    if client_factory is None or not entries:
        return None
    template, version = prompting.load("catalog_match")
    asked = {"kind": kind, "wanted": wanted, "message": message, "entries": entries}
    messages = [{"role": "system", "content": template},
                {"role": "user", "content": json.dumps(asked, ensure_ascii=False)}]
    try:
        found = client_factory().chat_json("agent_catalog_match", messages, usage=usage, prompt_version=version,
                                           max_tokens=800)
    except FatalLLMError:
        raise
    except (LLMError, ConfigError):
        return None
    named = found.get("matches")
    if not isinstance(named, list):
        return None
    known = {str(e["id"]) for e in entries}
    ids = [str(m.get("id")) for m in named if isinstance(m, dict)]
    return list(dict.fromkeys(i for i in ids if i in known))[:MOST]
