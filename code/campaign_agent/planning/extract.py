"""Reads one request: a model call, checked by code, and asked again once when a term is refused."""
from __future__ import annotations

import json
from dataclasses import dataclass, replace

from .. import prompts
from ..llm.client import FatalLLMError, LLMError
from .spec import Spec, build_messages, parse_spec
from .verify_terms import verify

# Refusals a second attempt can put right; the others mean the rule is not there.
FIXABLE = ("the quote is not in the source", "missing ", "the source names several ads", "a test option needs")


@dataclass(frozen=True)
class Reading:
    spec: Spec  # as the model read it, advice included
    binding: Spec  # only what code can enforce from the written text
    terms: tuple
    rejected: tuple


def extract(dossier: dict, client, *, usage: list, model: str | None = None) -> Reading:
    prompt, version = prompts.load("spec_terms")
    messages = build_messages(dossier, prompt)
    ask = lambda purpose, sent: client.chat_json(purpose, sent, usage=usage, model=model, prompt_version=version,
                                                 max_tokens=2000)
    raw = ask("spec", messages)
    stated = raw.get("terms") if isinstance(raw.get("terms"), list) else []
    terms, rejected = verify(stated, dossier)

    refused = [r for r in rejected if r["reason"].startswith(FIXABLE)]
    if refused:
        again = [*messages, {"role": "assistant", "content": json.dumps(raw, ensure_ascii=False)},
                 {"role": "user", "content": "These terms were refused. Return the whole JSON object again; every "
                                             "quote must be one unbroken piece copied from its source.\n"
                                             + json.dumps(refused, ensure_ascii=False)}]
        try:
            second = ask("spec_retry", again).get("terms")
        except FatalLLMError:
            raise
        except LLMError:
            second = None  # keep what the first answer established
        if isinstance(second, list):
            terms, rejected = verify([*stated, *second], dossier)

    spec = parse_spec(raw, dossier)
    return Reading(spec, _binding(spec), terms, rejected)


def _binding(spec: Spec) -> Spec:
    """A model's own reading of the text may not forbid anything; quoted terms and written IDs may."""
    written = set(spec.explicit_ids)

    def included(ids):
        return ids if written.issuperset(ids) else ()

    return replace(spec, rollout_allowed=True, max_bookings=None, min_confirmed_outcomes=None,
                   scope_include=included(spec.scope_include), ad_include=included(spec.ad_include),
                   scope_exclude=tuple(i for i in spec.scope_exclude if i in written),
                   ad_exclude=tuple(i for i in spec.ad_exclude if i in written))
