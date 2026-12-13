"""The model reviews the drafted plan. Code checks the answer, asks twice more if it must, then stops asking."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace

from .. import prompts
from ..llm.client import FatalLLMError, LLMError
from .constrain import Constraints
from .draft import fill
from .grounding import ungrounded
from .guards import Violation, blocked_violations

TEST_LISTS = ("arms", "varied", "held_fixed")
CREATIVE_TEXTS = ("element", "proposed_change", "reference", "reason")


@dataclass(frozen=True)
class Plan:
    fund: tuple  # (ad_id, scope_id), highest priority first
    rationale: str
    findings: dict  # comparison_id -> text
    test: dict | None
    creative: tuple
    extra_refs: tuple


@dataclass(frozen=True)
class Review:
    plan: Plan | None  # None: nothing usable came back, so the draft stands
    stage: str  # draft | repaired | escalated | fallback
    violations: tuple  # every problem seen at any attempt, for the trace
    warnings: tuple


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _objects(value) -> list:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _is_pair(entry) -> bool:
    return isinstance(entry, dict) and isinstance(entry.get("ad_id"), str) and isinstance(entry.get("scope_id"), str)


def parse_plan(raw: dict) -> Plan | None:
    """None when the fund list is missing or any entry of it is not a placement: a half-read list would
    quietly fund less than was asked. Every other field that is wrong is simply left empty."""
    listed = raw.get("fund")
    if not isinstance(listed, list) or not all(map(_is_pair, listed)):
        return None
    fund = tuple(dict.fromkeys((f["ad_id"], f["scope_id"]) for f in listed))
    findings = {f["comparison_id"]: _text(f.get("finding")) for f in _objects(raw.get("comparison_findings"))
                if isinstance(f.get("comparison_id"), str)}
    test = raw.get("proposed_test")
    if isinstance(test, dict):
        lists = {k: [_text(v) for v in test[k] if _text(v)] if isinstance(test.get(k), list) else []
                 for k in TEST_LISTS}
        test = {**lists, "decision_rule": _text(test.get("decision_rule")),
                "test_option_label": _text(test.get("test_option_label")) or None}
    else:
        test = None
    creative = tuple(
        {**{k: _text(item.get(k)) for k in (*CREATIVE_TEXTS, "source_id")},
         "ad_variant_id": _text(item.get("ad_variant_id")) or None}
        for item in _objects(raw.get("creative_recommendations")))
    refs = tuple({"source_id": _text(r.get("source_id")), "detail": _text(r.get("detail"))}
                 for r in _objects(raw.get("extra_refs")))
    return Plan(fund, _text(raw.get("rationale")), findings, test, creative, refs)


def _texts(plan: Plan) -> list[str]:
    """Everything in the plan that could reach the output as prose."""
    test = plan.test or {}
    found = [plan.rationale, *plan.findings.values(), test.get("decision_rule", "")]
    found += [value for name in TEST_LISTS for value in test.get(name, [])]
    found += [item[name] for item in plan.creative for name in CREATIVE_TEXTS]
    found += [ref["detail"] for ref in plan.extra_refs]
    return found


def _unpaid(plan: Plan, constraints: Constraints) -> list[Violation]:
    """Listed pairs that may be funded but get nothing, because the money or a cap runs out before them."""
    paid = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in fill(constraints, list(plan.fund))}
    found = []
    for ad_id, scope_id in plan.fund:
        option = constraints.option(ad_id, scope_id)
        if (ad_id, scope_id) not in paid and option and not option.blocked:
            message = f"{ad_id} in {scope_id} gets nothing: the money or a cap is used up before it"
            found.append(Violation("NOFIT", message, ad_id, scope_id))
    return found


def _is_complete(test: dict | None) -> bool:
    return bool(test and len(test["arms"]) >= 2 and test["varied"] and test["decision_rule"])


def _problems(plan: Plan | None, payload: dict, constraints: Constraints) -> list[Violation]:
    if plan is None:
        return [Violation("FORMAT", "the answer had no usable fund list: every entry needs an ad_id and a scope_id")]
    found = blocked_violations(constraints, plan.fund) + _unpaid(plan, constraints)
    if payload.get("wanted", {}).get("proposed_test") and not _is_complete(plan.test):
        found.append(Violation("MISSING", "a test is wanted: give proposed_test with two arms, the one thing "
                                          "varied and a decision rule"))
    invented = ungrounded(_texts(plan), payload)
    if invented:
        found.append(Violation("G14", f"these numbers are not in the input: {', '.join(sorted(set(invented)))}"))
    return found


def _without_invented(plan: Plan, payload: dict) -> Plan:
    """Keep the choice of placements; drop every piece of prose that states a number nobody computed."""
    def clean(text: str) -> str:
        return "" if ungrounded([text], payload) else text

    test = plan.test
    if test and ungrounded([test["decision_rule"], *(v for name in TEST_LISTS for v in test[name])], payload):
        test = None
    creative = tuple(item for item in plan.creative if not ungrounded([item[n] for n in CREATIVE_TEXTS], payload))
    refs = tuple(r for r in plan.extra_refs if clean(r["detail"]))
    return replace(plan, rationale=clean(plan.rationale), test=test, creative=creative, extra_refs=refs,
                   findings={key: clean(text) for key, text in plan.findings.items()})


def _in_words(plan: Plan, payload: dict) -> Plan:
    """A column name such as seven_day_uninstall_rate reaches the client as words."""
    names = [payload.get("request", {}).get(key) for key in ("secondary_metric", "success_event")]

    def plain(value):
        for name in filter(None, names):
            value = value.replace(name, name.replace("_", " "))
        return value

    test = plan.test
    if test:
        test = {**test, "decision_rule": plain(test["decision_rule"]),
                **{key: [plain(v) for v in test[key]] for key in TEST_LISTS}}
    creative = tuple({**item, **{key: plain(item[key]) for key in CREATIVE_TEXTS}} for item in plan.creative)
    return replace(plan, rationale=plain(plan.rationale), test=test, creative=creative,
                   findings={key: plain(value) for key, value in plan.findings.items()},
                   extra_refs=tuple({**r, "detail": plain(r["detail"])} for r in plan.extra_refs))


def _removed(before: Plan, after: Plan) -> list[str]:
    """What _without_invented took out, so that the trace still shows it."""
    kept = set(_texts(after))
    return [f"removed, it states a number nobody computed: {text}" for text in _texts(before)
            if text and text not in kept]


def _unreadable_creative(raw: dict) -> list[str]:
    listed = raw.get("creative_recommendations")
    fine = listed is None or (isinstance(listed, list) and all(isinstance(item, dict) for item in listed))
    return [] if fine else ["creative suggestions that were not objects were dropped"]


def review(payload: dict, constraints: Constraints, client, *, usage: list) -> Review:
    prompt, version = prompts.load("planner")
    repair, repair_version = prompts.load("repair")
    base = [{"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}]
    attempts = (("planner", client.settings.model_text, "draft", version),
                ("repair", client.settings.model_text, "repaired", f"{version}+{repair_version}"),
                ("escalate", client.settings.model_escalate, "escalated", f"{version}+{repair_version}"))
    messages, seen, warnings, plan = base, [], [], None

    for purpose, model, stage, label in attempts:
        try:
            raw = client.chat_json(purpose, messages, usage=usage, model=model, prompt_version=label, max_tokens=1800)
        except FatalLLMError:
            raise
        except LLMError as error:
            warnings.append(f"{purpose} call failed: {error}")
            break
        plan = parse_plan(raw)
        problems = _problems(plan, payload, constraints)
        if not problems:
            warnings += _unreadable_creative(raw)
            return Review(_in_words(plan, payload), stage, tuple(seen), tuple(warnings))
        seen += problems
        listed = json.dumps([{k: v for k, v in asdict(p).items() if v} for p in problems], ensure_ascii=False)
        messages = [*base, {"role": "assistant", "content": json.dumps(raw, ensure_ascii=False)},
                    {"role": "user", "content": f"{repair}\nviolations: {listed}"}]

    if plan is not None and blocked_violations(constraints, plan.fund):
        plan = None  # it still asks for what may not be funded: the draft stands
    if plan is not None:
        whole, plan = plan, _without_invented(plan, payload)
        warnings += _removed(whole, plan)
        if _unpaid(plan, constraints) and plan.rationale:
            warnings.append(f"removed, it may speak of bookings that are not made: {plan.rationale}")
            plan = replace(plan, rationale="")
        plan = _in_words(plan, payload)
    return Review(plan, "fallback", tuple(seen), tuple(warnings))
