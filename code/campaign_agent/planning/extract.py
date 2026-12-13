"""Reads one request: a model call, checked by code, and asked again once when a term is refused."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace

from .. import prompts
from ..llm.client import FatalLLMError, LLMError
from .spec import Spec, build_messages, parse_spec
from .verify_terms import date_written, unread_rules, verify

NO_TERMS = "no terms list in the reply"
# Refusals a second attempt can put right; the others mean the rule is not there.
FIXABLE = ("the quote is not in the source", "missing ", "the source names several ads", "a test option needs",
           "the number ", "keep_top_pct ", "value must be", "count must be", "fields must be", NO_TERMS)
EXCLUDES = re.compile(r"\b(?:exclud\w*|leave\b.*\bout|(?:do not|don't) (?:book|fund|run|use|include|buy)|"
                      r"drop|remove|except|skip|paused?)\b", re.IGNORECASE)
VERBS = r"(?:book|fund|run|use|consider|include|buy)"


@dataclass(frozen=True)
class Reading:
    spec: Spec  # as the model read it, advice included
    binding: Spec  # only what code can enforce from the written text
    terms: tuple
    rejected: tuple
    unread: tuple = ()  # restrictive rules that stayed refused
    never_read: bool = False  # neither reply listed any terms, so no rule of the case is known


def extract(dossier: dict, client, *, usage: list, model: str | None = None) -> Reading:
    prompt, version = prompts.load("spec_terms")
    messages = build_messages(dossier, prompt)
    ask = lambda purpose, sent: client.chat_json(purpose, sent, usage=usage, model=model, prompt_version=version,
                                                 max_tokens=2000)
    raw = ask("spec", messages)
    stated = raw.get("terms") if isinstance(raw.get("terms"), list) else None
    terms, rejected = verify(stated, dossier)
    if stated is None:  # not the same as an empty list: the rules were never read
        rejected = ({"term": None, "reason": NO_TERMS},)

    # A value the request already gives needs no term, so a refused one is not worth a second call.
    given = dossier["request"]["outcome_value_usd"] is not None
    refused = [r for r in rejected if r["reason"].startswith(FIXABLE)
               and not (given and isinstance(r["term"], dict) and r["term"].get("kind") == "outcome_value")]
    never_read = False
    if refused:
        again = [*messages, {"role": "assistant", "content": json.dumps(raw, ensure_ascii=False)},
                 {"role": "user", "content": "Some of your terms were refused. Return the whole JSON object again, with "
                                             "a \"terms\" list; every quote must be one unbroken piece copied from "
                                             "its source.\n" + json.dumps(refused, ensure_ascii=False)}]
        failure = None
        try:
            second = ask("spec_retry", again).get("terms")
        except FatalLLMError:
            raise
        except LLMError as error:
            second, failure = None, str(error)
        if isinstance(second, list):
            terms, rejected = verify([*(stated or []), *second], dossier)
        else:  # keep what the first answer established, and say that the second one added nothing
            never_read = stated is None
            rejected = (*rejected, {"term": None, "reason": f"the second attempt failed: {failure or NO_TERMS}"})

    spec = parse_spec(raw, dossier)
    return Reading(spec, _binding(spec, dossier), terms, rejected, unread_rules(rejected, terms, dossier),
                   never_read)


def _binding(spec: Spec, dossier: dict) -> Spec:
    """A model's own reading may not forbid anything; quoted terms and the question's own wording may."""
    question = dossier["request"]["question"] or ""
    sentences = re.split(r"(?<=[.?!;])\s+", question)

    def excluded(source_id):
        return any(source_id in re.findall(r"\w+", s) and EXCLUDES.search(s) for s in sentences)

    def only(source_id):
        worded = rf"\b(?:only|just)\s+(?:{VERBS}\s+)?{source_id}\b|\b{VERBS}\s+(?:only|just)\s+{source_id}\b"
        return re.search(worded, question, re.IGNORECASE) is not None

    def included(ids):
        return ids if any(only(i) for i in ids) and set(ids) <= set(spec.explicit_ids) else ()

    deadline = spec.result_deadline
    return replace(spec, rollout_allowed=True, max_bookings=None, min_confirmed_outcomes=None,
                   scope_include=included(spec.scope_include), ad_include=included(spec.ad_include),
                   scope_exclude=tuple(i for i in spec.scope_exclude if excluded(i)),
                   ad_exclude=tuple(i for i in spec.ad_exclude if excluded(i)),
                   result_deadline=deadline if deadline and date_written(deadline, question, dossier["as_of"]) else None)
