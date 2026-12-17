"""plan_budget wraps the verified planner; compare_turns sets two plans side by side. Nothing else allocates money."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from evaluation.conversation import Expected, check_answer

from ...application import presenter
from ...application.contracts import Alternative, Patch
from ...conversation.state import date_errors
from ...data.store import id_number
from ...data.view import RequestView
from ...discovery.compare import cited, comparison_rows
from ...format import cents, day, join, money
from ...llm.client import FatalLLMError, LLMError
from ...llm.env import ConfigError
from ...planning.pipeline import run_case
from ...planning.terms import Term
from ...planning.verify_terms import _written_numbers as written_numbers
from ..types import PlanSnapshot, ToolContext, ToolResult, iso
from .common import ToolError, carried, dated, gate, need_case, note_hidden, row_names, settle

SHOWN_REASONS, SHOWN_RATES = 6, 8
CONTROLS = ("budget_cents", "as_of", "deadline", "secondary_limit_pct", "min_confirmed_outcomes", "regions_only",
            "exclude_ad_ids")
# A value equal to the recorded one changes nothing, unless the conversation holds another one for it.
RECORDED = {"budget_cents": "budget_cents", "as_of": "as_of", "deadline": "deadline",
            "secondary_limit_pct": "limit_pct"}
SIDE_BY_SIDE = 4


def _settings(ctx: ToolContext, args, case_id: str) -> dict:
    """What this call was given, and for the same decision what the user had already set. [] clears a restriction."""
    scenario = need_case(ctx, case_id)
    found = {name: carried(ctx, case_id, name, getattr(args, name, None)) for name in CONTROLS}
    iso(found["as_of"]), iso(found["deadline"])
    for name, recorded in RECORDED.items():
        held = getattr(ctx.state, name) if ctx.state.case_id == case_id else None
        if held is None and found[name] == getattr(scenario, recorded):
            found[name] = None
    return found


def _rules(ctx: ToolContext, args, case_id: str, minimum: int | None) -> tuple:
    """The booking rules the user stated. A number they did not write is not a rule of theirs."""
    if minimum is None:
        return ()
    stated = getattr(args, "min_confirmed_outcomes", None)
    if stated is not None and stated != ctx.state.min_confirmed_outcomes \
            and float(stated) not in written_numbers(ctx.question):
        raise ToolError(f"the user did not write {stated}: leave min_confirmed_outcomes out unless they state it")
    return (Term(kind="min_confirmed_outcomes", source_id=case_id, quote="stated in this conversation",
                 count=minimum),)


def _patch(scenario, settings: dict) -> tuple[Patch, dict | None]:
    """The planner's patch and its "only here"."""
    delivered = tuple(dict.fromkeys(d[0] for d in scenario.delivered))
    regions = None
    if settings["regions_only"]:
        known = {s.region.casefold(): s.region for s in scenario.scopes}
        wrong = [r for r in settings["regions_only"] if r.casefold() not in known]
        if wrong:
            raise ToolError(f"{join(wrong)} is not a place of this decision; its places: {join(sorted(set(known.values())))}")
        regions = tuple(dict.fromkeys(known[r.casefold()] for r in settings["regions_only"]))
    excluded = set(settings["exclude_ad_ids"] or ())
    ads = tuple(a for a in delivered if a not in excluded) if excluded else None
    patch = Patch(budget_cents=settings["budget_cents"], as_of=settings["as_of"], deadline=settings["deadline"],
                  secondary_limit_pct=settings["secondary_limit_pct"], regions=regions, ad_ids=ads)
    errors = date_errors(scenario, patch)
    if errors:
        raise ToolError(" ".join(errors.values()))
    only = {}
    if regions:
        only["scope_ids"] = {s.scope_id for s in scenario.scopes if s.region in regions}
    if ads is not None:
        only["ad_ids"] = set(ads)
    return patch, only or None


def plan_budget(ctx: ToolContext, args) -> ToolResult:
    if len(ctx.matched) > 1 and args.case_id in ctx.matched:
        return side_by_side(ctx, args)
    refused = gate(ctx, args.case_id)
    if refused:
        return refused
    scenario = need_case(ctx, args.case_id)
    settings = _settings(ctx, args, args.case_id)
    patch, only = _patch(scenario, settings)
    made = _drafted(ctx, scenario, patch, only, _rules(ctx, args, args.case_id, settings["min_confirmed_outcomes"]))
    ctx.checks = list(made.checks)
    ctx.rows = list(made.rows)
    ctx.citations.update({c.id: c for c in made.citations})
    ctx.read([{"returned_ids": [i for r in made.rows for i in r.sources] + [args.case_id]}])
    note_hidden(ctx, args.case_id, made.view)
    ctx.warnings += presenter.assumptions(scenario, patch)
    if made.failed:
        ctx.warnings.append("The drafted plan failed a check and was withdrawn, so nothing is planned.")
        return ToolResult(error="the drafted plan failed a check and was withdrawn; nothing is planned")
    ctx.plan = made.plan
    result = _plan_result(ctx, scenario, patch, made)
    ctx.plans_made.append(_snapshot(args.case_id, made.context, made.plan, ctx.question))
    settle(ctx, campaign_id=scenario.campaign_id, case_id=args.case_id,
           **{name: value for name, value in settings.items() if name not in ("regions_only", "exclude_ad_ids")})
    ctx.used["regions_only"] = tuple(patch.regions or ())
    ctx.used["exclude_ad_ids"] = tuple(settings["exclude_ad_ids"] or ())
    ctx.note_understood(f"Plan for the decision of {dated(scenario, made.context.as_of)} "
                        f"({args.case_id.replace('_', ' ')})")
    return result


def side_by_side(ctx: ToolContext, args=None) -> ToolResult:
    """Every decision the user's words fit, planned at the same time, so that the choice is made with the answers in
    view. Nothing is settled: the user has not chosen."""
    if ctx.alternatives:
        return ToolResult(notes=["Each of these decisions is already planned. Ask which one with ask_user."],
                          options=[{"label": a.label, "resolves": {"case_id": a.case_id}} for a in ctx.alternatives])
    prepared = []
    for case_id in ctx.matched[:SIDE_BY_SIDE]:
        scenario = need_case(ctx, case_id)
        settings = _settings(ctx, args, case_id)
        patch, only = _patch(scenario, settings)
        rules = _rules(ctx, args, case_id, settings["min_confirmed_outcomes"])
        prepared.append((scenario, patch, only, rules))
    with ThreadPoolExecutor(max_workers=len(prepared)) as pool:
        drafts = list(pool.map(lambda p: _drafted(ctx, *p), prepared))

    found = ToolResult()
    for (scenario, patch, _, _), made in zip(prepared, drafts):
        case_id = scenario.scenario_id
        short_name = f"Case {id_number(case_id)}"
        ctx.citations.update({c.id: c for c in made.citations})
        ctx.read([{"returned_ids": [i for r in made.rows for i in r.sources] + [case_id]}])
        note_hidden(ctx, case_id, made.view)
        if made.failed:
            ctx.warnings.append(f"The plan of {short_name.lower()} failed a check and was withdrawn.")
            continue
        notes: list = []
        result = _plan_result(ctx, scenario, patch, made, prefix=f"{short_name}: ", notes=notes)
        booked = [f"{money(a.amount_cents)} to {a.ad_label}" for a in made.plan.allocations] or ["nothing booked"]
        held = [f"{money(made.plan.held_cents)} held"] if made.plan.held_cents else []
        ctx.alternatives.append(Alternative(
            case_id=case_id, label=f"{short_name}: {', '.join([*booked, *held])}", plan=made.plan,
            rows=tuple(made.rows), notes=tuple(notes)))
        found.facts += result.facts
        found.rows += [{"case_id": case_id, **row} for row in result.rows]
    if not ctx.alternatives:
        return ToolResult(error="no plan passed its checks, so nothing is planned")
    found.options = [{"label": a.label, "resolves": {"case_id": a.case_id}} for a in ctx.alternatives]
    found.notes.append(f"{len(ctx.alternatives)} decisions fit the words and each is planned. Ask which one the user "
                       "means with ask_user, and book none of them as chosen.")
    return found


@dataclass(frozen=True)
class _Draft:
    """One run of the planner and the evaluator's checks of it."""
    view: RequestView
    context: object
    plan: object
    rows: tuple
    blocked: dict
    citations: tuple
    checks: tuple
    terms: tuple = ()  # the booking rules applied, as the trace keeps them

    @property
    def failed(self) -> bool:
        return any(c.status == "fail" for c in self.checks)


def _drafted(ctx: ToolContext, scenario, patch: Patch, only: dict | None, rules: tuple = ()) -> _Draft:
    if ctx.client_factory is None:
        raise ToolError("planning needs the model, which is not available here")
    case_id = scenario.scenario_id
    view = RequestView(ctx.store, case_id, patch)
    rows, evidence = comparison_rows(view, case_id)
    try:
        client = ctx.client_factory()
        result = run_case(view, case_id, client, media=ctx.media, usage=ctx.usage, only=only, rules=rules)
    except FatalLLMError:
        raise
    except (LLMError, ConfigError):
        raise ToolError("the planner could not be reached, so nothing is planned; do not invent an allocation") from None
    trace = result.trace
    context = presenter.context_line(scenario, patch, patch.regions or (), "book")
    metric = scenario.secondary_metric
    blocked = {f"{p['ad_id']}|{p['scope_id']}": p["blocked"] for p in trace["placements"]}
    regions = {s.scope_id: s.region for s in scenario.scopes}
    drafted = "model" if trace["plan_stage"] != "fallback" and trace["plan"] else "code"
    plan = presenter.plan_of(trace, context.budget_cents, rows, {r.ad_id: r.ad_label for r in rows}, regions, metric,
                             drafted)
    rows, plan, citations = cited(view, context.as_of, rows, plan, evidence)
    checks = check_answer(view, _expected(view, scenario, patch, context), rows=rows,
                          facts=presenter.facts(rows, metric), citations=citations, plan=plan,
                          run={"request": view.request(case_id), "trace": trace})
    return _Draft(view, context, plan, rows, blocked, citations, checks, tuple(trace["terms"]))


def _snapshot(case_id: str, context, plan, question: str) -> PlanSnapshot:
    return PlanSnapshot(
        case_id=case_id, budget_cents=plan.budget_cents, held_cents=plan.held_cents, as_of=context.as_of,
        allocations=tuple({"ad_id": a.ad_id, "scope_id": a.scope_id, "region": a.region,
                           "amount_cents": a.amount_cents} for a in plan.allocations),
        question=question[:200])


def _recorded(ctx: ToolContext, case_id: str) -> PlanSnapshot:
    """The plan of a decision with nothing changed: what a what-if is set beside when nothing was planned before."""
    scenario = need_case(ctx, case_id)
    made = _drafted(ctx, scenario, Patch(), None)
    if made.failed:
        raise ToolError("the plan on the recorded values failed a check, so there is nothing to compare with")
    ctx.citations.update({c.id: c for c in made.citations})
    return _snapshot(case_id, made.context, made.plan, ctx.question)


def _expected(view, scenario, patch: Patch, context) -> Expected:
    return Expected(
        campaign_id=scenario.campaign_id, as_of=context.as_of, budget_cents=context.budget_cents,
        regions=(), only_regions=patch.regions, only_ad_ids=patch.ad_ids,
        scope_regions={s.scope_id: s.region for s in scenario.scopes},
        scope_caps={s["scope_id"]: None if s["max_spend_usd"] is None else cents(s["max_spend_usd"])
                    for s in view.scopes_for_case(scenario.scenario_id)})


def _minimum(terms) -> int | None:
    """The plan-wide minimum of confirmed outcomes that was applied."""
    return max((t["count"] for t in terms if t["kind"] == "min_confirmed_outcomes" and t.get("ad_id") is None
                and t.get("scope_id") is None), default=None)


def _settles_on(ctx: ToolContext, sources) -> str | None:
    """When the pending outcome report of a placement is due."""
    for record_id in sources:
        record = ctx.store.lookup(record_id) or {}
        if record.get("count", 0) is None and record.get("settles_on"):
            return record["settles_on"]
    return None


def _plan_result(ctx, scenario, patch, made: "_Draft", *, prefix: str = "", notes: list | None = None) -> ToolResult:
    """The facts of one plan. `prefix` tells the plans of one answer apart; `notes` collects what its card says."""
    context, plan, rows, blocked = made.context, made.plan, made.rows, made.blocked
    notes = [] if notes is None else notes
    case_id, metric = scenario.scenario_id, scenario.secondary_metric
    limit = context.limit_pct

    def add(label, value, unit="text", **kwargs):
        return ctx.ledger.add(f"{prefix}{label}", value, unit, **kwargs)

    facts = [add("Budget planned", plan.budget_cents, "usd_cents", sources=[case_id], group="budget",
                 status="user_set" if patch.budget_cents is not None else "confirmed")]
    names = row_names(rows)  # a placement ID appears only where two placements would otherwise share a name
    called = {(r.ad_id, r.scope_id): names[r.key] for r in rows}
    for item in plan.allocations:
        name = called.get((item.ad_id, item.scope_id), f"{item.ad_label} in {item.region}")
        facts.append(add(f"Planned for {name}", item.amount_cents, "usd_cents", sources=item.sources,
                         group="allocation"))
    facts.append(add("Held back, not booked", plan.held_cents, "usd_cents", sources=[case_id], group="unallocated",
                     status="derived"))
    words = metric.replace("_", " ")
    for row in [r for r in rows if r.rate_status != "unavailable"][:SHOWN_RATES]:
        verdict = "passes" if row.meets_limit else "fails" if row.meets_limit is False else row.rate_status
        facts.append(add(f"{words.capitalize()} of {names[row.key]}: {verdict} the {limit:g}% limit",
                         row.rate_pct, "percent", sources=row.sources, group="rate",
                         display="pending" if row.rate_pct is None else "",
                         status="pending" if row.rate_pct is None else "confirmed"))
    for row in [r for r in rows if r.eligible][:SHOWN_RATES]:
        if row.outcomes is not None:
            facts.append(add(f"Confirmed outcomes of {names[row.key]}", row.outcomes, "count", sources=row.sources,
                             group="outcomes"))
        if row.cost_per_outcome_cents is not None:
            facts.append(add(f"Cost per outcome of {names[row.key]}", row.cost_per_outcome_cents,
                             "usd_cents_per_outcome", sources=row.sources, group="cost"))
        due = _settles_on(ctx, row.sources) if row.outcome_status == "pending" else None
        if due:
            facts.append(add(f"Outcome count of {names[row.key]}: pending until", due, "date", sources=row.sources,
                             status="pending", group="pending"))
            notes.append(f"{names[row.key]}: outcome count pending until {day(due)}.")
        note = next((i for i in row.sources if i.startswith("ad-limit_")), None)
        if note and row.cap_cents is not None:
            facts.append(add(f"Most that {names[row.key]} can be booked for (booking note {note})", row.cap_cents,
                             "usd_cents", sources=[note], group="cap"))
            notes.append(f"{names[row.key]}: at most {money(row.cap_cents)} (booking note {note}).")
    minimum = _minimum(made.terms)
    if minimum is not None:
        rule = f"at least {minimum} confirmed outcomes before funding an unproven option"
        facts.append(add(f"Booking rule, {rule}", minimum, "count", sources=[case_id], group="rule"))
        notes.append(f"Rule enforced: {rule}.")
        ctx.note_rule(f"Rule enforced: {rule}.")
    booked = {(a.ad_id, a.scope_id) for a in plan.allocations}
    unfunded = [r for r in rows if (r.ad_id, r.scope_id) not in booked
                and (patch.regions is None or r.region in patch.regions)]
    for row in unfunded[:SHOWN_REASONS]:
        why = presenter.reasons(row, blocked.get(presenter.placement(row)), metric)
        facts.append(add(f"Not booked: {names[row.key]}", why or "ranked below the booked placements",
                         sources=row.sources, group="not_booked"))
    ctx.note_rule("Only the planner allocates money: eligible placements that pass every limit, within their caps.")
    said = [f"Deadline {day(context.deadline)}." if context.deadline else "No deadline is recorded.",
            *ctx.warnings[-3:]]
    table = [{"ad_id": a.ad_id, "region": a.region, "scope_id": a.scope_id, "amount": money(a.amount_cents),
              "why": a.reason} for a in plan.allocations]
    return ToolResult(facts=facts, rows=table, notes=said)


def compare_turns(ctx: ToolContext, args) -> ToolResult:
    if not ctx.plans_made:
        raise ToolError("make the new plan with plan_budget first")
    after = ctx.plans_made[-1]
    notes, earlier = [], "earlier plan"
    client = ctx.catalog.scenarios[after.case_id].campaign_id  # another client's plan is never set beside this one
    mine = [p for p in ctx.state.plans
            if p.case_id in ctx.catalog.scenarios and ctx.catalog.scenarios[p.case_id].campaign_id == client]
    if mine:
        before = mine[-1]
    elif ctx.client_factory is None:
        raise ToolError("this conversation has no earlier plan to compare with")
    else:
        before, earlier = _recorded(ctx, after.case_id), "recorded plan"
        notes.append("Nothing was planned earlier in this conversation, so this is compared with the plan on the "
                     "recorded values.")
    add = ctx.ledger.add
    facts, rows = [], []
    old = {(a["ad_id"], a["scope_id"]): a for a in before.allocations}
    new = {(a["ad_id"], a["scope_id"]): a for a in after.allocations}
    pairs = [("Budget", before.budget_cents, after.budget_cents)]
    for key in dict.fromkeys((*old, *new)):
        item = new.get(key) or old[key]
        pairs.append((f"{item['ad_id']} in {item['region']}", old.get(key, {}).get("amount_cents", 0),
                      new.get(key, {}).get("amount_cents", 0)))
    pairs.append(("Held back", before.held_cents, after.held_cents))
    for label, was, now in pairs:
        facts.append(add(f"{label}, {earlier}", was, "usd_cents", group="before"))
        facts.append(add(f"{label}, new plan", now, "usd_cents", group="after"))
        rows.append({"item": label, "before": money(was), "after": money(now), "changed": was != now})
    if before.case_id != after.case_id:
        notes.append("The two plans are for different decisions, so the difference is not caused by one change.")
    return ToolResult(facts=facts, rows=rows, notes=notes)
