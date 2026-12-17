"""Can the desk find a decision from its question alone? Every recorded question, with no case ID and no brand.

    python -m evaluation.recall_eval --name run1

It calls the paid model (code/.env). Each distinct question is asked once and scored for every decision that records
it, since the desk is told nothing else. For each row:

    top1      the first decision the turn worked on records this question
    top3      the row's own decision is among the first three
    budget    where the question writes its budget, that budget was planned with or passed to a tool
    minimum   where the question writes "at least N confirmed", N was enforced and shown, or passed to a tool
    absent    the desk said no match, or not in the data: must never happen

A question whose turn failed (the provider refused or did not answer) is "not run": it is in no share, and
--resume asks only those again. The run stops asking once the provider says its credit is gone.

Rows that fail are saved as golden questions (golden_recall.json) with their traces (failures/).
The words below read recorded questions and the desk's answers to score them; the desk never reads words this way."""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from campaign_agent import config  # noqa: E402
from campaign_agent.agent import retrieval  # noqa: E402
from campaign_agent.agent.loop import build_runner  # noqa: E402
from campaign_agent.agent.types import AgentState  # noqa: E402

FOLDER = Path(__file__).resolve().parent
RUNS = config.CODE_DIR / "runs" / "agent_eval"
SHOWN = 3
MINIMUM = re.compile(r"at least (\d+) confirmed", re.IGNORECASE)
MONEY = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)")
ABSENT = re.compile(r"not (?:in|on) the (?:available )?data\b|\bno match\b", re.IGNORECASE)  # not "no matching test"
RULE = re.compile(r"at least (\d+) confirmed outcomes")  # as a plan's card and facts word it


def written_budget(question: str, budget_cents: int) -> int | None:
    """The budget in cents when the question writes it, else None."""
    said = {round(float(x.replace(",", "")) * 100) for x in MONEY.findall(question)}
    return budget_cents if budget_cents in said else None


def written_minimum(question: str) -> int | None:
    found = MINIMUM.search(question)
    return int(found.group(1)) if found else None


def worked_on(outcome) -> list[str]:
    """The decisions the turn worked on, first first."""
    if outcome.alternatives:
        return [a.case_id for a in outcome.alternatives]
    chosen = [outcome.state.case_id] if outcome.plan and outcome.state.case_id else []
    return list(dict.fromkeys([*chosen, *outcome.candidates]))


def _plan_of(outcome, case_id: str):
    for other in outcome.alternatives:
        if other.case_id == case_id:
            return other.plan, " ".join(other.notes)
    if outcome.plan and outcome.state.case_id == case_id:
        return outcome.plan, " ".join([*outcome.rules, *(f.label for f in outcome.facts)])
    return None, ""


def constraint(kind: str, want: int, outcome, case_id: str) -> bool:
    plan, said = _plan_of(outcome, case_id)
    passed = [args for _, args in outcome.calls]
    if kind == "budget":
        return bool(plan and plan.budget_cents == want) or any(
            a.get("budget_cents") == want or round(float(a.get("budget_usd") or 0) * 100) == want for a in passed)
    return str(want) in RULE.findall(said) or any(a.get("min_confirmed_outcomes") == want for a in passed)


def score(scenario, twins: set, outcome) -> dict:
    found = worked_on(outcome)
    words = " ".join([outcome.answer, *outcome.points])
    budget = written_budget(scenario.question, scenario.budget_cents)
    minimum = written_minimum(scenario.question)
    row = {
        "case_id": scenario.scenario_id, "campaign_id": scenario.campaign_id, "status": outcome.status,
        "found": found[:SHOWN],
        "top1": bool(found) and found[0] in twins,
        "top3": scenario.scenario_id in found[:SHOWN],
        "budget": None if budget is None else constraint("budget", budget, outcome, scenario.scenario_id),
        "minimum": None if minimum is None else constraint("minimum", minimum, outcome, scenario.scenario_id),
        "absent": outcome.status == "no_match" or bool(ABSENT.search(words)),
    }
    row["passed"] = row["top1"] and row["top3"] and row["budget"] is not False and row["minimum"] is not False \
        and not row["absent"]
    return row


def not_run(scenario) -> dict:
    """A row whose turn failed says nothing about the desk, for or against."""
    return {"case_id": scenario.scenario_id, "campaign_id": scenario.campaign_id, "status": "not_run", "found": [],
            "top1": None, "top3": None, "budget": None, "minimum": None, "absent": False, "passed": False}


def summary(rows: list[dict]) -> dict:
    def share(found: list, key: str) -> str:
        asked = [r for r in found if r[key] is not None]
        return f"{sum(r[key] for r in asked)}/{len(asked)}"

    def of(found: list) -> dict:
        return {"rows": len(found), "run": sum(r["status"] != "not_run" for r in found),
                "passed": sum(r["passed"] for r in found), "top1": share(found, "top1"),
                "top3": share(found, "top3"), "budget": share(found, "budget"), "minimum": share(found, "minimum"),
                "false_absent": sum(r["absent"] for r in found)}

    campaigns: dict = {}
    for row in rows:
        campaigns.setdefault(row["campaign_id"], []).append(row)
    return {**of(rows), "statuses": {s: sum(r["status"] == s for r in rows) for s in sorted({r["status"] for r in rows})},
            "campaigns": {name: of(found) for name, found in
                          sorted(campaigns.items(), key=lambda kv: int(kv[0].split("_")[1]))}}


def table(found: dict) -> str:
    keys = ("rows", "run", "passed", "top1", "top3", "budget", "minimum", "false_absent")
    lines = [f"| campaign | {' | '.join(keys)} |", "|---" * (len(keys) + 1) + "|"]
    for name, row in [*found["campaigns"].items(), ("all", found)]:
        lines.append(f"| {name} | {' | '.join(str(row[k]) for k in keys)} |")
    return "\n".join(lines)


def save_failures(failed: list[dict], scenarios: dict, traces: dict) -> None:
    """Each failing question becomes a golden question with its trace. Earlier ones are kept."""
    path = FOLDER / "golden_recall.json"
    kept = {i["id"]: i for i in json.loads(path.read_text(encoding="utf-8"))} if path.is_file() else {}
    (FOLDER / "failures").mkdir(exist_ok=True)
    for row in failed:
        scenario = scenarios[row["case_id"]]
        why = [name for name in ("top1", "top3", "budget", "minimum") if row[name] is False]
        why += ["false absence"] * row["absent"]
        twins = sorted((i for i, s in scenarios.items() if s.question == scenario.question),
                       key=lambda i: int(i.split("_")[1]))
        item_id = f"R-{twins[0]}"
        kept[item_id] = {
            "id": item_id, "level": "recall", "failure_class": f"recall: {', '.join(why)}",
            "question": scenario.question, "context": {}, "expected_tools": [],
            "expected_facts": {"cases_planned": twins} if len(twins) > 1 else {}, "must_not": ["claims no data"],
            "expected_behaviour": "ask_user" if len(twins) > 1 else "answer",
        }
        (FOLDER / "failures" / f"{item_id}.json").write_text(
            json.dumps({"id": item_id, "failure_class": kept[item_id]["failure_class"], **traces[scenario.question]},
                       ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    path.write_text(json.dumps(sorted(kept.values(), key=lambda i: int(i["id"].split("_")[1])), ensure_ascii=False,
                               indent=1) + "\n", encoding="utf-8", newline="\n")


def trace_of(question: str, outcome) -> dict:
    return {"question": question, "status": outcome.status, "message": outcome.answer, "points": list(outcome.points),
            "understood": list(outcome.understood), "prompt_versions": list(outcome.prompt_versions),
            "steps": [{"name": s.name, "status": s.status, "args": s.args, "detail": s.detail} for s in outcome.steps],
            "facts": [{"label": f.label, "value": f.value} for f in outcome.facts]}


def main(argv=None) -> int:
    config.utf8_console()
    parser = argparse.ArgumentParser(description="Find every recorded decision from its question (calls the paid model)")
    parser.add_argument("--name", default="run")
    parser.add_argument("--only", help="comma-separated case IDs")
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--no-save", action="store_true", help="do not save failures as golden questions")
    parser.add_argument("--resume", action="store_true", help="keep this name's earlier results; ask the rest")
    args = parser.parse_args(argv)

    RUNS.mkdir(parents=True, exist_ok=True)
    runner = build_runner(config.resolve_paths().dataset_dir, RUNS / "cache")
    scenarios = runner.catalog.scenarios
    retrieval.index_of(runner.store, runner.catalog)  # once, before the workers
    wanted = set(args.only.split(",")) if args.only else set(scenarios)
    questions = list(dict.fromkeys(s.question for i, s in scenarios.items() if i in wanted))

    stem = f"recall-{args.name}"
    earlier = {}
    if args.resume and (RUNS / f"{stem}.json").is_file():
        earlier = json.loads((RUNS / f"{stem}.json").read_text(encoding="utf-8"))
    kept_traces = {q: t for q, t in earlier.get("traces", {}).items() if t["status"] != "failed"}
    kept_rows = {r["case_id"]: r for r in earlier.get("rows", [])
                 if r["status"] not in ("failed", "not_run") and scenarios[r["case_id"]].question in kept_traces}
    spent = threading.Event()

    def ask(question: str):
        if spent.is_set():
            return question, None
        outcome = runner.run(question, AgentState())
        if outcome.status == "failed" and "credits" in outcome.answer:
            spent.set()
        return question, outcome

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        outcomes = dict(pool.map(ask, [q for q in questions if q not in kept_traces]))

    twins: dict = {}
    for case_id, scenario in scenarios.items():
        twins.setdefault(scenario.question, set()).add(case_id)
    ran = {q: o for q, o in outcomes.items() if o is not None and o.status != "failed"}
    rows = [kept_rows.get(i) or (score(s, twins[s.question], ran[s.question]) if s.question in ran else not_run(s))
            for i, s in scenarios.items() if i in wanted]
    costs = [u.cost_usd for o in outcomes.values() if o is not None for u in o.usage]
    found = {**summary(rows), "questions_asked": len(kept_traces) + len(ran), "questions": len(questions),
             "cost_usd": None if any(c is None for c in costs) else round(sum(costs), 4),
             "model_calls": len(costs), "stopped_for_credit": spent.is_set()}
    traces = {**kept_traces, **{q: trace_of(q, o) for q, o in ran.items()}}
    failed = [r for r in rows if not r["passed"] and r["status"] != "not_run"]
    if failed and not args.no_save:
        save_failures(failed, scenarios, traces)
    (RUNS / f"{stem}.json").write_text(json.dumps(
        {"summary": found, "rows": rows, "traces": traces}, ensure_ascii=False, indent=1), encoding="utf-8")
    (RUNS / f"{stem}.md").write_text(table(found) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in found.items() if k != "campaigns"}, indent=1))
    print(table(found))
    print("failed:", ", ".join(r["case_id"] for r in failed[:60]) or "none")
    return 0


if __name__ == "__main__":
    sys.exit(main())
