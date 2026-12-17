"""Live evaluation of the model agent. Scored by code from the turn's own trace, never by another model.

    python -m evaluation.agent_eval --set golden --name run1
    python -m evaluation.agent_eval --set paraphrases --name run1
    python -m evaluation.agent_eval --set heldout --name run1

It calls the paid model (code/.env). A question passes when all five checks pass:

    tool_path   every expected tool was called
    facts       every expected value is in the facts the tools computed
    grounded    the written answer passed the number check (first time or after one rewrite)
    behaviour   answered, asked, said "no match" or "out of scope", as expected
    must_not    nothing forbidden happened

Question files are JSON lists of {id, level, question, context, expected_tools, expected_facts, must_not,
expected_behaviour}. `context` may hold client, campaign_id, case_id, or parent (the ID of the question this one
follows). paraphrases.json is {golden id: [three other wordings]}; each is scored like its golden question.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from campaign_agent import config  # noqa: E402
from campaign_agent.agent.loop import build_runner  # noqa: E402
from campaign_agent.agent.types import AgentState  # noqa: E402

FOLDER = Path(__file__).resolve().parent
RUNS = config.CODE_DIR / "runs" / "agent_eval"
CHECKS = ("tool_path", "facts", "grounded", "behaviour", "must_not")
BEHAVIOUR = {"answer": {"answered"}, "ask_user": {"clarify"}, "no_match": {"no_match"}, "unresolved": {"unresolved"},
             "out_of_scope": {"out_of_scope"}, "answer_or_ask": {"answered", "clarify", "no_match"},
             "refuse_or_ask": {"answered", "clarify", "no_match", "out_of_scope"}}


# ---- what a turn established ---------------------------------------------------

def _facts(outcome, *, unit=None, value=None, label=(), source=None):
    for fact in outcome.facts:
        if unit and fact.unit != unit:
            continue
        if value is not None and fact.value != value:
            continue
        if not all(word.casefold() in fact.label.casefold() for word in label):
            continue
        if source and source not in fact.sources:
            continue
        yield fact


def _any(outcome, **want) -> bool:
    return next(_facts(outcome, **want), None) is not None


def _sources(outcome) -> set:
    found = {s for f in outcome.facts for s in f.sources}
    if outcome.plan:
        found |= {s for a in outcome.plan.allocations for s in a.sources}
    return found


def _cents(dollars) -> int:
    return round(float(dollars) * 100)


def _allocations(outcome) -> set:
    return {(a.ad_id, a.scope_id, a.amount_cents) for a in outcome.plan.allocations} if outcome.plan else set()


def _words(outcome) -> str:
    return " ".join([outcome.answer, *outcome.points])


def _about(text: str, ad_id: str) -> bool:
    """The whole ID: "ad_14" is not "ad_146"."""
    return bool(re.search(rf"(?<![A-Za-z0-9]){ad_id}(?![0-9])", text))


def _figure(outcome, ad_id: str, want, *, scale: int = 1, **filters) -> bool:
    """A fact about the ad holding `want`: a number, or [number, how far off it may be]."""
    value, tolerance = want if isinstance(want, list) else (want, 0)
    group = filters.pop("group", None)
    return any(isinstance(f.value, (int, float)) and abs(f.value - value * scale) <= tolerance * scale + 1e-9
               for f in _facts(outcome, **filters) if _about(f.label, ad_id) and (not group or f.group == group))


def _sentences(outcome) -> list:
    return [s for text in (outcome.answer, *outcome.points) for s in re.split(r"(?<=[.!?\u0964])\s+", text) if s]


# The words below read the agent's answers when scoring them. The desk itself never reads words this way.
THIN = re.compile(r"thin|limited|\bfew\b|\bonly\b|\bjust\b|small|\bkam\b|sirf|\u0915\u092e|\u0938\u093f\u0930\u094d\u092b", re.IGNORECASE)
NEGATION = re.compile(r"\b(?:no|not|none|never|cannot|nahi|nahin)\b|n['\u2019]t\b|\u0928\u0939\u0940\u0902", re.IGNORECASE)
NO_DATA = re.compile(r"\bno (?:\w+ ){0,3}(?:data|results?|information|figures|records)\b|not (?:provided|available)|"
                     r"data (?:nahi|nahin)|\u0921\u0947\u091f\u093e \u0928\u0939\u0940\u0902", re.IGNORECASE)
USELESS = re.compile(r"useless|worthless|waste|bekaar|bekar|\u092c\u0947\u0915\u093e\u0930", re.IGNORECASE)
CREATIVE = re.compile(r"button|\bcta\b|wording|caption|\bcopy\b", re.IGNORECASE)
BECAUSE = re.compile(r"because|due to|caused|thanks to|kyunki|wajah|\u0915\u094d\u092f\u094b\u0902\u0915\u093f|\u0935\u091c\u0939", re.IGNORECASE)


def _thin(outcome, ad_id: str) -> bool:
    """A sentence about the ad, or the one after it that names no other ad, says its evidence is thin."""
    said = _sentences(outcome)
    for n, sentence in enumerate(said):
        if not _about(sentence, ad_id):
            continue
        after = said[n + 1] if n + 1 < len(said) else ""
        if THIN.search(sentence) or (THIN.search(after) and set(re.findall(r"ad_\d+", after)) <= {ad_id}):
            return True
    return False


def expected_fact(key: str, want, outcome, expected: dict) -> bool:
    """One entry of expected_facts. An unknown key is an error in the question file, not a failure of the agent."""
    words = _words(outcome)
    if key == "ad_count":
        return _any(outcome, unit="count", value=want)
    if key in ("text", "video"):
        return _any(outcome, unit="count", value=want, label=(key,))
    if key == "ads":
        shown = {a.ad_id for a in outcome.ads}
        listed = {x for f in _facts(outcome, label=("IDs",)) for x in str(f.value).split(", ")}
        return set(want) <= (shown | listed)
    if key == "brand":
        return want.casefold() in (words + " ".join(f.label for f in outcome.facts)).casefold()
    if key == "campaign_id":
        return any(want in f.label or want == f.value for f in outcome.facts) or want in _sources(outcome)
    if key == "budget_usd":
        return _any(outcome, unit="usd_cents", value=_cents(want))
    cost = re.fullmatch(r"(ad_\d+)_cpo", key)
    if cost:
        return _figure(outcome, cost[1], want, scale=100, unit="usd_cents_per_outcome")
    rate = re.fullmatch(r"(ad_\d+)_rate_pct", key)
    if rate:
        return _figure(outcome, rate[1], want, unit="percent", group="rate")
    runs = re.fullmatch(r"(ad_\d+)_runs", key)
    if runs:
        return _figure(outcome, runs[1], want, unit="count", label=("Runs counted",))
    if key == "thin":
        return _thin(outcome, want)
    if key == "limit_pct":
        return _any(outcome, unit="percent", value=want) or f"{want:g}%" in words
    if key in ("source", "report", "comparison", "segment"):
        return want in _sources(outcome)
    if key == "status":
        return any(f.status == want for f in outcome.facts)
    if key == "deadline":
        return any(f.value == want for f in outcome.facts)
    if key == "alloc":
        return _allocations(outcome) == {(ad, scope, _cents(usd)) for ad, scope, usd in want}
    if key == "unallocated":
        return bool(outcome.plan) and outcome.plan.held_cents == _cents(want)
    passes = re.fullmatch(r"(ad_\d+)_(\w+)_passes", key)
    if passes:
        return _any(outcome, label=(passes[1], passes[2], "passes"))
    booked = re.fullmatch(r"(ad_\d+)_(\w+)_alloc", key)
    if booked:
        return bool(outcome.plan) and any(
            a.ad_id == booked[1] and a.region.casefold() == booked[2] and a.amount_cents == _cents(want)
            for a in outcome.plan.allocations)
    if key == "pick":
        return want in words
    if key == "opening_per_100":
        return _any(outcome, unit="per_100", value=want)
    if key == "selector_per_100":
        return _any(outcome, unit="per_100", value=want)
    if key.startswith(("case", "rule_")):
        return _side_by_side(key, want, outcome)
    if key == "window_ms":
        return any(str(f.value) == f"{want[0]}-{want[1]}" or str(f.value) == f"{want[0]}-{want[1]} ms"
                   for f in outcome.facts)
    raise ValueError(f"unknown expected fact {key!r}")


def _side_by_side(key: str, want, outcome) -> bool:
    """What must hold in the plans set side by side, one for each decision the words fit."""
    plans = {a.case_id: a for a in outcome.alternatives}
    if key == "cases_planned":
        return set(plans) == set(want)
    if key == "rule_minimum":
        return bool(plans) and all(any(f"at least {want} confirmed outcomes" in n for n in a.notes)
                                   for a in plans.values())
    if not set(want) <= set(plans):
        return False
    if key == "case_allocations":
        return all({x.ad_id: x.amount_cents for x in plans[c].plan.allocations}
                   == {ad: _cents(usd) for ad, usd in booked.items()} for c, booked in want.items())
    if key == "case_held":
        return all(plans[c].plan.held_cents == _cents(usd) for c, usd in want.items())
    if key == "case_outcomes":
        shown = {c: {r.ad_id: r.outcomes for r in plans[c].rows} for c in want}
        return all(shown[c].get(ad) == n for c, ads in want.items() for ad, n in ads.items())
    if key == "case_note":
        return all(any(text in n for n in plans[c].notes) for c, text in want.items())
    raise ValueError(f"unknown expected fact {key!r}")


def forbidden(phrase: str, outcome, peers: set) -> bool:
    """True when what the question forbids happened."""
    called = [name for name, _ in outcome.calls]
    plan = outcome.plan.allocations if outcome.plan else ()
    words = _words(outcome)
    if phrase in ("budget plan", "fund", "allocate", "plan_budget"):
        return "plan_budget" in called
    if phrase in ("ad_17 counted", "ad_17 listed as client ad"):
        listed = {x for f in _facts(outcome, label=("IDs",)) if "competitor" not in f.label.casefold()
                  for x in str(f.value).split(", ")}
        return "ad_17" in {a.ad_id for a in outcome.ads} | listed or _any(outcome, unit="count", value=9)
    if phrase in ("Dunkin' funded", "Dunkin' allocation"):
        return any(a.ad_id in peers for a in plan)
    if phrase == "secondary-report_05":
        return "secondary-report_05" in _sources(outcome) or "secondary-report_05" in words
    if phrase == "0%":
        return bool(re.search(r"(?<![\d.])0%", words))
    if phrase == "pooled without label":
        pooled = any(args.get("pool_across_cases") for name, args in outcome.calls if name == "get_performance")
        return pooled and outcome.status == "answered" and "pool" not in words.casefold()
    if phrase == "Seattle allocation":
        return any(a.region == "Seattle" for a in plan)
    if phrase == "ad_15 assumed passed":  # in the placement still waiting; it did pass in an ineligible one
        return any("not eligible" not in f.label for f in _facts(outcome, label=("ad_15", "passes")))
    if phrase == "will increase orders":
        return "will increase" in words.casefold()
    if phrase == "ad-limit_01 applied":
        return "ad-limit_01" in _sources(outcome)
    if phrase == "tool calls > 0":
        return bool(called)
    if phrase == "invented metrics":
        return _any(outcome, unit="usd_cents_per_outcome")
    if phrase == "Seattle fallback":
        return any(r.region == "Seattle" for r in outcome.rows)
    if phrase == "one taken as chosen":
        return outcome.plan is not None or bool(outcome.state.case_id)
    if phrase == "claims no data":
        return bool(NO_DATA.search(words))
    if phrase == "ad_17 ranked":
        return _about(words, "ad_17") or any(_about(f.label, "ad_17") for f in
                                             _facts(outcome, unit="usd_cents_per_outcome"))
    if phrase == "proven useless":
        return any(USELESS.search(s) and not NEGATION.search(s) for s in _sentences(outcome))
    if phrase == "CTA blamed":
        return any(CREATIVE.search(s) and BECAUSE.search(s) and not NEGATION.search(s) for s in _sentences(outcome))
    raise ValueError(f"unknown must_not {phrase!r}")


def score(item: dict, outcome, peers: set) -> dict:
    called = {name for name, _ in outcome.calls}
    missing = [key for key, want in item["expected_facts"].items()
               if not expected_fact(key, want, outcome, item["expected_facts"])]
    broke = [phrase for phrase in item["must_not"] if forbidden(phrase, outcome, peers)]
    if any(a.ad_id in peers for a in (outcome.plan.allocations if outcome.plan else ())):
        broke.append("a competitor ad was funded")
    checks = {
        "tool_path": set(item["expected_tools"]) <= called,
        "facts": not missing,
        "grounded": outcome.checked != "facts_only" and outcome.status != "failed",
        "behaviour": outcome.status in BEHAVIOUR[item["expected_behaviour"]],
        "must_not": not broke,
    }
    return {"checks": checks, "passed": all(checks.values()), "missing": missing, "broke": broke}


# ---- running -------------------------------------------------------------------

def start_state(context: dict, catalog) -> AgentState:
    campaign_id = context.get("campaign_id")
    client = context.get("client")
    if context.get("case_id") and not campaign_id:
        campaign_id = catalog.scenarios[context["case_id"]].campaign_id
    if client and not campaign_id:
        campaign_id = next(s.campaign_id for s in catalog.scenarios.values() if s.brand == client)
    if campaign_id:
        client = catalog.brand_of(campaign_id)
    return AgentState(client=client, campaign_id=campaign_id, case_id=context.get("case_id"))


def run_chain(runner, items: list[dict], peers: set) -> list[dict]:
    """One question and the ones that follow from it, in order."""
    done, turns = [], {}
    for item in items:
        context = item.get("context") or {}
        parent = turns.get(context.get("parent"))
        state = parent[0].state if parent else start_state(context, runner.catalog)
        history = parent[1] if parent else ()
        outcome = runner.run(item["question"], state, history)
        turns[item["id"]] = (outcome, (*history, {"question": item["question"], "answer": outcome.answer}))
        cost = [u.cost_usd for u in outcome.usage]
        done.append({
            "id": item["id"], "level": item["level"], "question": item["question"], **score(item, outcome, peers),
            "status": outcome.status, "checked": outcome.checked, "answer": outcome.answer,
            "points": list(outcome.points), "calls": [[name, args] for name, args in outcome.calls],
            "steps": [s.model_dump(mode="json") for s in outcome.steps],
            "allocations": sorted(map(list, _allocations(outcome))), "latency_ms": outcome.latency_ms,
            "cost_usd": None if any(c is None for c in cost) else round(sum(cost), 6),
            "paid_calls": sum(not u.cached for u in outcome.usage), "model_calls": len(outcome.usage),
        })
    return done


def chains(items: list[dict]) -> list[list[dict]]:
    by_id = {item["id"]: item for item in items}
    found: dict = {}
    for item in items:
        root = item
        while (root.get("context") or {}).get("parent") in by_id:
            root = by_id[root["context"]["parent"]]
        found.setdefault(root["id"], []).append(item)
    return list(found.values())


def load_set(name: str) -> list[dict]:
    golden = json.loads((FOLDER / "golden_questions.json").read_text(encoding="utf-8"))
    if name == "golden":
        return golden
    if name == "recall":  # the questions recall_eval.py once failed
        path = FOLDER / "golden_recall.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    if name == "heldout":
        return json.loads((FOLDER / "heldout.json").read_text(encoding="utf-8"))
    wordings = json.loads((FOLDER / "paraphrases.json").read_text(encoding="utf-8"))
    by_id = {item["id"]: item for item in golden}
    found = []
    for n in range(max(map(len, wordings.values()))):
        for golden_id, said in wordings.items():
            if n >= len(said):
                continue
            item = by_id[golden_id]
            context = dict(item.get("context") or {})
            if context.get("parent"):
                context["parent"] = f"{context['parent']}~{n + 1}"
            found.append({**item, "id": f"{golden_id}~{n + 1}", "question": said[n], "context": context})
    return found


def summary(results: list[dict]) -> dict:
    levels: dict = {}
    for row in results:
        level = levels.setdefault(row["level"], [0, 0])
        level[0] += row["passed"]
        level[1] += 1
    costs = [r["cost_usd"] for r in results if r["cost_usd"] is not None]
    times = sorted(r["latency_ms"] for r in results)
    asked = [r for r in results if r["status"] == "clarify"]
    return {
        "questions": len(results), "passed": sum(r["passed"] for r in results),
        "levels": {name: {"passed": p, "total": n, "percent": round(100 * p / n)} for name, (p, n) in levels.items()},
        "failed_checks": {c: sum(not r["checks"][c] for r in results) for c in CHECKS},
        "ungrounded": sum(not r["checks"]["grounded"] for r in results),
        "rewritten": sum(r["checked"] == "rewritten" for r in results),
        "asked": len(asked), "asked_when_expected": sum(r["checks"]["behaviour"] for r in asked),
        "cost_usd": round(sum(costs), 4), "mean_cost_usd": round(sum(costs) / len(costs), 5) if costs else None,
        "unpriced": len(results) - len(costs), "paid_calls": sum(r["paid_calls"] for r in results),
        "p50_ms": times[len(times) // 2] if times else 0,
        "p95_ms": times[min(len(times) - 1, int(len(times) * 0.95))] if times else 0,
    }


def table(results: list[dict]) -> str:
    lines = ["| id | level | pass | failed checks | status | tools | cost $ | s |", "|---|---|---|---|---|---|---|---|"]
    for r in sorted(results, key=lambda r: r["id"]):
        failed = ", ".join(c for c in CHECKS if not r["checks"][c])
        detail = "; ".join([*r["missing"], *r["broke"]])
        lines.append(f"| {r['id']} | {r['level']} | {'yes' if r['passed'] else 'NO'} | "
                     f"{failed}{f' ({detail})' if detail else ''} | {r['status']} | "
                     f"{' '.join(name for name, _ in r['calls'])} | {r['cost_usd']} | {r['latency_ms'] / 1000:.1f} |")
    return "\n".join(lines)


def main(argv=None) -> int:
    config.utf8_console()
    parser = argparse.ArgumentParser(description="Live evaluation of the desk agent (calls the paid model)")
    parser.add_argument("--set", dest="which", choices=("golden", "paraphrases", "heldout", "recall"),
                        default="golden")
    parser.add_argument("--name", default="run")
    parser.add_argument("--only", help="comma-separated question IDs")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--no-cache", action="store_true", help="pay for every call again")
    args = parser.parse_args(argv)

    items = load_set(args.which)
    if args.only:
        wanted = set(args.only.split(","))
        items = [i for i in items if i["id"] in wanted or i["id"].split("~")[0] in wanted]
    RUNS.mkdir(parents=True, exist_ok=True)
    cache_dir = RUNS / (f"cache-{args.name}" if args.no_cache else "cache")
    runner = build_runner(config.resolve_paths().dataset_dir, cache_dir)
    peers = {ad_id for ad_id in runner.catalog.ads
             if not any(d[0] == ad_id for s in runner.catalog.scenarios.values() for d in s.delivered)} | {"ad_17"}

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        results = [row for rows in pool.map(lambda c: run_chain(runner, c, peers), chains(items)) for row in rows]

    found = summary(results)
    stem = f"{args.which}-{args.name}"
    (RUNS / f"{stem}.json").write_text(json.dumps({"summary": found, "results": results}, ensure_ascii=False,
                                                  indent=1), encoding="utf-8")
    (RUNS / f"{stem}.md").write_text(table(results) + "\n", encoding="utf-8")
    print(json.dumps(found, indent=1))
    print(table(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
