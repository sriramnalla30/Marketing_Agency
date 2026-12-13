"""The model reviews the drafted plan. Code checks the answer, asks twice more if it must, then stops asking."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace

from .. import prompts
from ..llm.client import FatalLLMError, LLMError
from .constrain import Constraints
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


def parse_plan(raw: dict) -> Plan | None:
    """None when there is no fund list. Every other field that is wrong is simply left empty."""
    if not isinstance(raw.get("fund"), list):
        return None
    fund = tuple(dict.fromkeys(
        (f.get("ad_id"), f.get("scope_id")) for f in _objects(raw["fund"])
        if isinstance(f.get("ad_id"), str) and isinstance(f.get("scope_id"), str)))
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
    return found


def _problems(plan: Plan | None, payload: dict, constraints: Constraints) -> list[Violation]:
    if plan is None:
        return [Violation("FORMAT", "the answer had no fund list")]
    found = blocked_violations(constraints, plan.fund)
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
            return Review(plan, stage, tuple(seen), tuple(warnings))
        seen += problems
        listed = json.dumps([{k: v for k, v in asdict(p).items() if v} for p in problems], ensure_ascii=False)
        messages = [*base, {"role": "assistant", "content": json.dumps(raw, ensure_ascii=False)},
                    {"role": "user", "content": f"{repair}\nviolations: {listed}"}]

    if plan is not None and blocked_violations(constraints, plan.fund):
        plan = None  # it still asks for what may not be funded: the draft stands
    return Review(_without_invented(plan, payload) if plan else None, "fallback", tuple(seen), tuple(warnings))
