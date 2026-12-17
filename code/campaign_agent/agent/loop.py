"""One turn: the model picks tools, code computes, the model words the facts, code checks the words.

Nothing here reads the user's words. The model interprets them; code validates the typed arguments it sends."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..application.contracts import AskOption, ToolStep, Visual
from ..creative.media import MediaLibrary, tools_missing
from ..data.store import EvidenceStore
from ..discovery.catalog import Catalog
from ..format import day, join, money
from ..llm.cache import DiskCache
from ..llm.client import FatalLLMError, LLMClient, LLMError, OpenAIBackend
from ..llm.env import AgentLimits, ConfigError, load_limits, load_settings, require_live
from . import absence, prompting, retrieval, state as memory, tools, verify, visuals
from .tools.common import case_options, place_name
from .types import AgentState, ToolContext, ToolResult, iso

SEMANTIC_LAYER = Path(__file__).with_name("semantic_layer.yaml")
HISTORY_TURNS = 2
POINTS_KEPT = 3
CALLS_PER_TURN = 16  # one reply may ask for any number of tools at once, and some of them are paid
TOO_MANY = "too many calls for one question, so this one was not run"
CAPPED = "the spending limit of one question was reached, so this call was not run"
NOT_WORDED = "I could not word this without a figure the data does not support, so here are the facts themselves."
CALLED_MISSING = ("I could not word this without calling missing something I had retrieved, so here are the facts "
                  "themselves.")
NO_MODEL = "The model did not answer, so nothing was worked out. Your question is kept; try again."
STOPPED = "This question reached a limit set for the desk, so it was not finished. What was found is below."
WHICH = "Which one do you mean?"
ASK_ATTEMPTS = 2  # a refused question may be fixed once; after that the model goes on by itself
ASSUME = ("Do not ask again: take the most reasonable assumption (for results with no decision named, all history with "
          "pool_across_cases true), call the tool with it, and let the answer state the assumption.")
NOT_LOOKED = ("I have not looked that up, so I cannot say whether the data has it. Ask me about the campaigns' ads, "
              "results, tests, limits or budgets and I will look it up.")
UNCHECKED = "This answer could not be checked for statements about missing data."
SHOWN_CLOSEST = 3


@dataclass
class TurnOutcome:
    """Everything one turn established. The service turns it into what the page shows."""
    status: str  # answered, clarify, no_match, unresolved, out_of_scope, partial, failed
    answer: str
    state: AgentState
    question: str = ""
    points: tuple = ()
    facts: tuple = ()
    steps: tuple = ()
    calls: tuple = ()  # (tool name, arguments)
    options: tuple = ()  # (id, label, resolves)
    plan: object | None = None
    visual: Visual | None = None
    follow_ups: tuple = ()
    checked: str = "not_needed"
    rows: tuple = ()
    ads: tuple = ()
    checks: tuple = ()
    citations: tuple = ()
    rules: tuple = ()
    understood: tuple = ()
    warnings: tuple = ()
    usage: list = field(default_factory=list)
    latency_ms: int = 0
    title: str = ""
    kind: str = "explain"
    prompt_versions: tuple = ()
    used: dict = field(default_factory=dict)  # what this turn's tools settled
    candidates: tuple = ()  # decisions the words were matched to, best first
    alternatives: tuple = ()  # one plan for each decision the words fit


class AgentRunner:
    def __init__(self, store, catalog, *, client_factory, media=None, limits: AgentLimits = AgentLimits()):
        self.store, self.catalog = store, catalog
        self.client_factory, self.media, self.limits = client_factory, media, limits

    # ---- one turn -----------------------------------------------------------

    def run(self, question: str, state: AgentState, history: tuple = (), *, chosen: dict | None = None,
            progress=None) -> TurnOutcome:
        """`history`: the last turns as {"question", "answer"}. `chosen`: the {"label", "resolves"} of a click that
        answers the pending question; `question` is then the original one."""
        started = time.monotonic()
        usage: list = []
        if chosen:
            state = memory.apply_choice(state, chosen["resolves"], self._client_of)
        try:
            outcome = self._run(question, state, history, chosen, progress or (lambda text: None), usage)
        except FatalLLMError as error:
            outcome = TurnOutcome("failed", f"The model provider refused the request ({error}).", state,
                                  title="Not done")
        except (LLMError, ConfigError):
            outcome = TurnOutcome("failed", NO_MODEL, state, title="Not done")
        outcome.question, outcome.usage = question, usage
        outcome.latency_ms = int((time.monotonic() - started) * 1000)
        return outcome

    def _client_of(self, campaign_id: str | None, case_id: str | None) -> tuple:
        if case_id:
            campaign_id = self.catalog.scenarios[case_id].campaign_id
        return self.catalog.brand_of(campaign_id), campaign_id

    def _run(self, question, state, history, chosen, progress, usage) -> TurnOutcome:
        client = self.client_factory()
        ctx = ToolContext(store=self.store, catalog=self.catalog, state=state, client_factory=self.client_factory,
                          media=self.media, usage=usage, question=question)
        if state.case_id:
            ctx.established_cases.add(state.case_id)
        ctx.index = retrieval.index_of(self.store, self.catalog)
        matched = ctx.index.recorded(question)  # looked up by code before the model reads a word
        if state.case_id in matched:
            matched = (state.case_id,)
        ctx.matched, ctx.ranked = matched, list(matched)
        if len(matched) == 1:
            ctx.established_cases.add(matched[0])
        work = _Work(messages=self._opening(question, state, history, chosen, matched), progress=progress,
                     heard=(question, *(turn["answer"] for turn in history[-HISTORY_TURNS:])))
        self._call_tools(client, ctx, work, usage)
        if len(ctx.matched) > 1 and not ctx.alternatives and not work.stopped:
            self._plan_each(ctx, work)
        if ctx.alternatives:  # the choices are the plans code made, under the labels code gave them
            work.ambiguity = [{"label": a.label, "resolves": {"case_id": a.case_id}} for a in ctx.alternatives]
            if work.ask:
                work.ask = (work.ask[0], work.ambiguity)
        may_ask = ctx.alternatives or (not work.stopped and not work.refused_asks)
        if work.ambiguity and not work.ask and may_ask:
            self._force_ask(client, ctx, work, usage)
        if work.ask:
            return self._asked(question, state, ctx, work)
        if work.stopped:
            return self._stopped(state, ctx, work)
        if not work.calls:
            return self._direct(client, question, state, history, work, usage)
        progress("Writing the answer")
        return self._compose(client, question, state, history, ctx, work, usage)

    def _opening(self, question, state, history, chosen, matched: tuple = ()) -> list:
        """The first system message is the same for every turn, so that the provider can cache it."""
        system, _ = prompting.load("agent")
        layer = SEMANTIC_LAYER.read_text(encoding="utf-8")
        cards = retrieval.cards_prompt(retrieval.index_of(self.store, self.catalog).cards)
        static = system.replace("{semantic_layer}", layer).replace("{campaign_cards}", cards)
        messages = [{"role": "system", "content": static},
                    {"role": "system", "content": "Conversation state (settled by code): "
                     + json.dumps(memory.for_model(state), ensure_ascii=False)}]
        for turn in history[-HISTORY_TURNS:]:
            messages += [{"role": "user", "content": turn["question"]},
                         {"role": "assistant", "content": turn["answer"][:600]}]
        messages.append({"role": "user", "content": question})
        if matched:
            messages.append({"role": "system", "content": self._found(matched)})
        if chosen:
            messages.append({"role": "system", "content": (
                f"You asked which the user meant and they chose: {chosen['label']} "
                f"(settles {json.dumps(chosen['resolves'])}). Now answer their question above.")})
        return messages

    def _found(self, matched: tuple) -> str:
        """What the word search found before the model started."""
        named = "; ".join(f"{s.scenario_id} ({s.campaign_id}, {s.brand}, decided {s.as_of}, "
                          f"{money(s.budget_cents)} budget)" for s in (self.catalog.scenarios[i] for i in matched))
        rest = ("Use that decision." if len(matched) == 1 else
                "When you call plan_budget with any one of them, every one is planned side by side; then ask_user "
                "which is meant. Do not choose.")
        return f"Code found the user's words, or nearly, as the recorded question of: {named}. {rest}"

    def _plan_each(self, ctx: ToolContext, work: "_Work") -> None:
        """The words fit several decisions and the model did not have them planned: code does, so that the question
        it asks is asked with every answer in view."""
        work.progress("Planning each decision that fits")
        arguments = {"case_id": ctx.matched[0]}
        result, step = tools.run_tool(ctx, "plan_budget", arguments)
        work.note("plan_budget", arguments, result)
        work.calls.append(("plan_budget", arguments))
        work.steps.append(step)
        work.messages.append({"role": "system", "content": "Code planned each decision the words fit: "
                              + json.dumps(result.for_model(), ensure_ascii=False)})
        if not ctx.alternatives:  # no plan could be made: the choice is still the user's
            work.ambiguity = case_options([self.catalog.scenarios[i] for i in ctx.matched])

    def _over_cap(self, usage: list) -> bool:
        cap = self.limits.turn_cap_usd
        return cap is not None and sum(u.cost_usd or 0 for u in usage) >= cap

    def _call_tools(self, client, ctx: ToolContext, work: "_Work", usage: list) -> None:
        _, version = prompting.load("agent")
        schemas = tools.schemas()
        work.prompts.append(version)
        for number in range(self.limits.max_steps):
            if self._over_cap(usage):
                work.stopped = True
                return
            work.progress("Reading your question" if number == 0 else "Deciding what to look up next")
            offered = schemas if work.refused_asks < ASK_ATTEMPTS \
                else [s for s in schemas if s["function"]["name"] != tools.ASK]
            reply = client.chat_tools("agent_step", work.messages, offered, usage=usage, prompt_version=version,
                                      effort="medium" if work.had_error else "low",
                                      max_tokens=self.limits.max_output_tokens)
            if not reply.tool_calls:
                if work.refused_asks and work.ambiguity and not work.told_to_assume:
                    # its question was refused and a choice is still open: it must assume and look, not give up
                    work.told_to_assume = True
                    work.messages += [{"role": "assistant", "content": reply.text or "DONE"},
                                      {"role": "system", "content": ASSUME}]
                    continue
                work.direct = reply.text.strip()
                return
            work.messages.append(_said(reply))
            work.had_error = False
            for index, call in enumerate(reply.tool_calls):
                self._one_call(ctx, work, call, self._refusal(work, usage, call.name, later=index > 0))
            if work.ask or ctx.alternatives:
                return
        work.stopped = True

    def _refusal(self, work: "_Work", usage: list, name: str, *, later: bool) -> str:
        """"" when this call may run, else why not. Asking the user costs nothing and is always allowed."""
        if name == tools.ASK:
            return "" if work.refused_asks < ASK_ATTEMPTS else ASSUME
        if sum(1 for used, _ in work.calls if used != tools.ASK) >= CALLS_PER_TURN:
            return TOO_MANY
        # The first call of a reply follows the check made before the reply was asked for.
        return CAPPED if later and self._over_cap(usage) else ""

    def _one_call(self, ctx: ToolContext, work: "_Work", call, refusal: str = "") -> None:
        try:
            arguments = json.loads(call.arguments or "{}")
        except ValueError:
            arguments = None
        if not isinstance(arguments, dict):
            arguments = {}
        if refusal:
            tool = tools.TOOLS.get(call.name)
            result = ToolResult(error=refusal)
            step = ToolStep(name=call.name, purpose=tool.purpose if tool else "Looked something up", status="failed",
                            detail=refusal)
        elif call.name == tools.ASK:
            result, step = self._ask(ctx, work, arguments)
        else:
            tool = tools.TOOLS.get(call.name)
            work.progress(tool.purpose if tool else "Looking something up")
            result, step = tools.run_tool(ctx, call.name, arguments)
            work.note(call.name, arguments, result)
        work.calls.append((call.name, arguments))
        work.steps.append(step)
        work.messages.append({"role": "tool", "tool_call_id": call.id,
                              "content": json.dumps(result.for_model(), ensure_ascii=False)})

    # ---- asking -------------------------------------------------------------

    def _ask(self, ctx: ToolContext, work: "_Work", arguments: dict) -> tuple[ToolResult, ToolStep]:
        """A question that cannot be shown goes back to the model with the reason; it never ends the turn."""
        step = ToolStep(name=tools.ASK, purpose=tools.TOOLS[tools.ASK].purpose, status="asked")

        def refused(why: str) -> tuple[ToolResult, ToolStep]:
            work.refused_asks += 1
            rest = ASSUME if work.refused_asks >= ASK_ATTEMPTS else (
                "Fix it and call ask_user once more, or go on without asking and state the assumption you made.")
            return ToolResult(error=f"{why}. {rest}"), step.model_copy(update={"status": "failed", "detail": why[:200]})

        try:
            asked = tools.parse(tools.ASK, arguments)
        except tools.ToolError as error:
            return refused(str(error))
        # The words of a question and its choices are the model's, so their figures are checked like an answer's.
        heard = (*work.heard, *work.notes, *work.listed, *(o["label"] for o in work.ambiguity),
                 json.dumps(_context(ctx, memory.next_state(ctx.state, ctx, ""))))
        options, problems = [], []
        for number, option in enumerate(asked.options, 1):
            resolves = {k: v for k, v in option.resolves.model_dump().items() if v not in (None, [], "")}
            if "region" in resolves:  # kept as the data writes it, for the tools of the next turn
                resolves["region"] = place_name(self.catalog, resolves["region"]) or resolves["region"]
            wrong, said = self._wrong(resolves), heard
            if not wrong and "deadline" in resolves:  # the user's to pick: its own date may stand in its label
                said = (*heard, resolves["deadline"], day(resolves["deadline"]))
            if not wrong and verify.unsupported([option.label], ctx.ledger.all(), said):
                wrong = "its label holds a figure that no fact has"
            if wrong:
                problems.append(f"option {number}: {wrong}")
            else:
                options.append({"label": option.label, "resolves": resolves})
        if len(options) < 2 and work.ambiguity:  # the choices a tool offered are the safe ones
            options = work.ambiguity
        if len(options) < 2:
            return refused("; ".join(problems) or "give at least two options")
        words = asked.question
        if ctx.alternatives:
            options = [{"label": a.label, "resolves": {"case_id": a.case_id}} for a in ctx.alternatives]
        if verify.unsupported([words], ctx.ledger.all(), (*heard, *(o["label"] for o in options))):
            words = WHICH
        work.ask = (words, options[:4])
        return ToolResult(notes=["The question is shown to the user."]), step.model_copy(update={"args": words[:240]})

    def _wrong(self, resolves: dict) -> str:
        """Why a choice cannot be offered, or "". A record it names must exist; a free choice needs none."""
        case_id, campaign_id = resolves.get("case_id"), resolves.get("campaign_id")
        if case_id and case_id not in self.catalog.scenarios:
            return f"there is no case {case_id!r}"
        if campaign_id and not self.catalog.scenarios_of(campaign_id):
            return f"there is no campaign {campaign_id!r}"
        unknown = [ad for ad in resolves.get("ad_ids") or () if ad not in self.catalog.ads]
        if unknown:
            return f"there is no ad {unknown[0]!r}"
        region = resolves.get("region")
        if region and region.casefold() not in {r.casefold() for r in self.catalog.regions()}:
            return f"there is no place {region!r}"
        try:
            iso(resolves.get("deadline"))
        except ValueError:
            return "a deadline is a date written YYYY-MM-DD"
        return ""

    def _force_ask(self, client, ctx: ToolContext, work: "_Work", usage: list) -> None:
        """A tool said the choice is the user's and the model went on without asking: make it ask."""
        _, version = prompting.load("agent")
        choice = {"type": "function", "function": {"name": tools.ASK}}
        work.messages.append({"role": "system", "content": "The choice is the user's. Ask it now with ask_user."})
        try:
            reply = client.chat_tools("agent_ask", work.messages, tools.schemas(), usage=usage,
                                      prompt_version=version, tool_choice=choice,
                                      max_tokens=self.limits.max_output_tokens)
        except FatalLLMError:
            raise
        except LLMError:
            reply = None
        for call in reply.tool_calls if reply else ():
            if call.name == tools.ASK and not work.ask:
                self._one_call(ctx, work, call)
        if not work.ask:
            work.ask = (WHICH, work.ambiguity[:4])

    def _asked(self, question, state, ctx, work) -> TurnOutcome:
        asked, options = work.ask
        keyed = tuple((f"opt-{n}", o["label"], o["resolves"]) for n, o in enumerate(options, 1))
        pending = {"question": question, "options": {i: {"label": label, "resolves": r} for i, label, r in keyed}}
        after = memory.next_state(state, ctx, asked, pending)
        return self._outcome("clarify", asked, after, ctx, work, options=keyed, title="Which do you mean?",
                             kind="compare", checked=_stated("passed", asked, *(label for _, label, _ in keyed)))

    # ---- answering ----------------------------------------------------------

    def _outcome(self, status, answer, state, ctx, work, **fields) -> TurnOutcome:
        done = {name for (name, _), step in zip(work.calls, work.steps) if step.status != "failed"}
        if any(name == "get_performance" and args.get("pool_across_cases") and step.status != "failed"
               for (name, args), step in zip(work.calls, work.steps)):
            done.discard("check_guardrail")  # beside results over all history the rate check is part of them
        fields.setdefault("kind", next((kind for name, _, kind in TITLES if name in done), "explain"))
        fields.setdefault("title", next((title for name, title, _ in TITLES if name in done), "Answer"))
        return TurnOutcome(
            status=status, answer=answer, state=state, facts=ctx.ledger.all(), steps=tuple(work.steps),
            calls=tuple(work.calls), plan=ctx.plan, rows=tuple(ctx.rows), ads=tuple(ctx.ads), checks=tuple(ctx.checks),
            citations=tuple(ctx.citations.values()), rules=tuple(ctx.rules), understood=tuple(ctx.understood),
            warnings=tuple(ctx.warnings), prompt_versions=tuple(dict.fromkeys(work.prompts)), used=dict(ctx.used),
            candidates=tuple(a.case_id for a in ctx.alternatives) or tuple(ctx.ranked[:SHOWN_CLOSEST]),
            alternatives=tuple(ctx.alternatives), **fields)

    def _stopped(self, state, ctx, work) -> TurnOutcome:
        after = memory.next_state(state, ctx, STOPPED)
        return self._outcome("partial", STOPPED, after, ctx, work, checked="facts_only", title="Not finished")

    def _direct(self, client, question, state, history, work, usage) -> TurnOutcome:
        """No tool was needed: not a question about the data. It may hold no figure the user did not give, and as
        nothing was looked up it may call nothing missing."""
        said = (question, *(turn["answer"] for turn in history[-HISTORY_TURNS:]))
        own = work.direct if work.direct != "DONE" else ""
        answer = own or "I can answer questions about the campaigns' ads, results, tests, limits and budgets."
        status, checked, title = "out_of_scope", "passed", "Outside this desk"
        if verify.unsupported([answer], (), said):
            answer, checked = ("Ask me about the campaigns' ads, results, tests, limits or budgets and I will look "
                               "it up."), "facts_only"
        elif own:
            try:
                if self._called_missing(client, {"answer": own}, work, usage):
                    answer, status, title = NOT_LOOKED, "partial", "Not looked up"
            except FatalLLMError:
                raise
            except LLMError:
                pass  # this reply holds no data either way
        return TurnOutcome(status, answer, state, checked=_stated(checked, answer), title=title, kind="unsupported",
                           prompt_versions=tuple(dict.fromkeys(work.prompts)))

    def _called_missing(self, client, reply: dict, work: "_Work", usage: list) -> list:
        """The data the reply calls missing without a lookup to show for it."""
        template, version = prompting.load("absence")
        work.prompts.append(version)
        shown = {"answer": str(reply.get("answer") or ""), "points": [str(x) for x in _listed(reply.get("points"))]}
        messages = [{"role": "system", "content": template},
                    {"role": "user", "content": json.dumps(shown, ensure_ascii=False)}]
        found = client.chat_json("agent_absence", messages, usage=usage, prompt_version=version,
                                 max_tokens=self.limits.max_output_tokens)
        return absence.unbacked(_listed(found.get("absent")), work.backed)

    def _honest(self, client, messages, reply, checked, ctx, work, payload, usage) -> tuple[dict, str, list | None]:
        """(reply to show, how it passed, what was never retrieved and so could not be called missing; None: that
        could not be checked). One rewrite, then code says what happened."""
        try:
            wrong = self._called_missing(client, reply, work, usage)
            if not wrong:
                return reply, checked, wrong
            template, version = prompting.load("absence_rewrite")
            work.prompts.append(version)
            again = [*messages, {"role": "assistant", "content": json.dumps(reply, ensure_ascii=False)},
                     {"role": "user", "content": template.replace("{kinds}", join(wrong))}]
            reply = client.chat_json("agent_absence_rewrite", again, usage=usage, prompt_version=version,
                                     max_tokens=self.limits.max_output_tokens)
            unread = [kind for kind in wrong if kind not in work.read]  # what was read is never "not retrieved"
            if not _bad_numbers(reply, ctx, _grounds(payload)) \
                    and not self._called_missing(client, reply, work, usage):
                return reply, checked, unread
        except FatalLLMError:
            raise
        except LLMError:
            return reply, checked, None
        words = (f"I did not retrieve {join(unread)}, so I cannot say whether that data exists. What I did is below."
                 if unread else CALLED_MISSING)
        return {"answer": words}, "facts_only", unread

    def _compose(self, client, question, state, history, ctx, work, usage) -> TurnOutcome:
        system, version = prompting.load("composer")
        work.prompts.append(version)
        context = _context(ctx, memory.next_state(state, ctx, ""))  # what the thread holds after this turn
        failed = work.failed()
        payload = {
            "question": question, "context": context,
            "facts": [{"id": f.id, "label": f.label, "value": f.display,
                       **({"status": f.status} if f.status != "confirmed" else {}),
                       **({"worked_out_as": f.formula} if f.formula else {})} for f in ctx.ledger.all()],
            "notes": [*ctx.rules, *work.notes, *ctx.warnings],
        }
        if failed:
            payload["notes"].append(f"Could not retrieve {absence.words(failed)}: the lookup failed. Say it could not "
                                    "be retrieved, never that the data does not exist.")
        if history:
            payload["previous_answer"] = history[-1]["answer"][:400]
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
        status = "answered"
        if not ctx.plan:
            status = "no_match" if work.unknown else "unresolved" if work.closest else status
        unlooked: list | None = []
        try:
            reply = client.chat_json("agent_composer", messages, usage=usage, prompt_version=version,
                                     max_tokens=self.limits.max_output_tokens)
            reply, checked = self._checked(client, messages, reply, ctx, work, payload, usage)
            if checked != "facts_only" and not work.unknown:  # a name the data lacks is rightly called missing
                reply, checked, unlooked = self._honest(client, messages, reply, checked, ctx, work, payload, usage)
        except FatalLLMError:
            raise
        except LLMError:
            reply, checked, status = {"answer": NO_MODEL}, "facts_only", "partial"
        facts = ctx.ledger.all()
        answer = verify.known_citations(str(reply.get("answer") or ""), facts) or NOT_WORDED
        points = tuple(p for p in (verify.known_citations(str(x), facts)
                                   for x in _listed(reply.get("points"))[:POINTS_KEPT]) if p)
        missing = list(dict.fromkeys([*(unlooked or ()), *(absence.RETRIEVES[name] for name in failed)]))
        if unlooked is None:
            status, points = "partial", (*points[:POINTS_KEPT - 1], UNCHECKED)
        if missing:  # code says what was not retrieved, whatever the writer chose to say
            if absence.KINDS["entry"][0] in missing and status != "no_match":
                status = "unresolved"
            status = "partial" if status == "answered" else status
            points = (*points[:POINTS_KEPT - 1],
                      f"Could not retrieve {join(missing)}, so nothing here says whether that data exists.")
        if status == "unresolved":
            closest = self._closest(ctx, work, question)
            points = (*points[:POINTS_KEPT - 1], f"Closest matches: {join(closest)}.")
        after = memory.next_state(state, ctx, answer)
        return self._outcome(
            status, answer, after, ctx, work, points=points, checked=_stated(checked, answer, *points),
            visual=None if checked == "facts_only" else visuals.build(reply.get("visual"), ctx.ledger),
            follow_ups=tuple(str(f)[:160] for f in _listed(reply.get("follow_ups"))
                             if not verify.unsupported([str(f)], facts, _grounds(payload)))[:2])

    def _closest(self, ctx: ToolContext, work: "_Work", question: str) -> list[str]:
        """The entries nearest to what could not be placed, as the user reads them."""
        ids = list(work.closest)
        if not ids:
            scores = ctx.index.campaigns.scores(question)
            read = [ctx.used["campaign_id"]] if ctx.used.get("campaign_id") else []
            ids = [*read, *sorted(scores, key=lambda i: -scores[i])]
        brands = {row["campaign_id"]: row["brand"] for row in self.catalog.brands()}
        return [f"{brands[i]} ({i})" if i in brands else str(i) for i in dict.fromkeys(ids)][:SHOWN_CLOSEST]

    def _checked(self, client, messages, reply, ctx, work, payload, usage) -> tuple[dict, str]:
        """(reply to show, how it passed): one rewrite, then the facts alone."""
        said = _grounds(payload)
        bad = _bad_numbers(reply, ctx, said)
        if not bad:
            return reply, "passed"
        template, version = prompting.load("rewrite")
        work.prompts.append(version)
        again = [*messages, {"role": "assistant", "content": json.dumps(reply, ensure_ascii=False)},
                 {"role": "user", "content": template.replace("{bad_numbers}", ", ".join(dict.fromkeys(bad)))}]
        reply = client.chat_json("agent_rewrite", again, usage=usage, prompt_version=version,
                                 max_tokens=self.limits.max_output_tokens)
        if not _bad_numbers(reply, ctx, said):
            return reply, "rewritten"
        return {"answer": NOT_WORDED}, "facts_only"


@dataclass
class _Work:
    """What the tool loop of one turn has done so far."""
    messages: list
    progress: object
    calls: list = field(default_factory=list)
    steps: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    prompts: list = field(default_factory=list)
    ambiguity: list = field(default_factory=list)  # options of a tool that would not choose for the user
    unknown_kinds: set = field(default_factory=set)
    ask: tuple | None = None
    direct: str = ""
    stopped: bool = False
    had_error: bool = False
    heard: tuple = ()  # the question and the answers before it, whose figures may be repeated
    refused_asks: int = 0
    listed: list = field(default_factory=list)  # rows and choices the tools showed the model: code's, not its own
    closest: list = field(default_factory=list)  # nearest entries of something no search could place
    told_to_assume: bool = False
    backed: set = field(default_factory=set)  # kinds of data a lookup of this turn showed may be called missing
    read: set = field(default_factory=set)  # words of the kinds of data a lookup came back with

    def failed(self) -> list:
        """Tools that could not retrieve what was asked of them, and never did on another try."""
        tried = [(name, step.status != "failed") for (name, _), step in zip(self.calls, self.steps)]
        fine = {name for name, ok in tried if ok}
        return list(dict.fromkeys(n for n, ok in tried if not ok and n not in fine and n in absence.RETRIEVES))

    @property
    def unknown(self) -> bool:
        return bool(self.unknown_kinds)

    def note(self, name: str, arguments: dict, result: ToolResult) -> None:
        self.notes += [n for n in result.notes if n not in self.notes]
        if result.rows or result.options:
            self.listed.append(json.dumps([result.rows, result.options], ensure_ascii=False))
        if result.error == "ambiguous":
            self.ambiguity = result.options
            return
        if result.error:
            self.had_error = True
            return
        self.backed |= absence.backed_by(name, arguments, result)
        self.read |= absence.read_by(name, result)
        if result.candidates:
            self.closest = list(result.candidates)
        elif arguments.get("campaign_id") or arguments.get("case_id") or (name == "resolve_entity"
                                                                          and not result.missing):
            self.closest = []  # it went on with something it could place
        if name == "resolve_entity":
            kind = arguments.get("kind", "any")
            (self.unknown_kinds.add if result.missing else self.unknown_kinds.discard)(kind)
        elif result.missing:
            self.unknown_kinds.add("entry")
        elif result.facts:
            self.ambiguity = []  # a later call answered it


def _stated(checked: str, *texts: str) -> str:
    """A pass over words that hold no figure matched nothing, and is not to be shown as a match."""
    passed = checked in ("passed", "rewritten", "not_needed")
    return "no_figures" if passed and not any(verify.numbers(t) for t in texts) else checked


def _said(reply) -> dict:
    return {"role": "assistant", "content": reply.text or None, "tool_calls": [
        {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
        for c in reply.tool_calls]}


def _listed(value) -> list:
    return value if isinstance(value, list) else []


def _grounds(payload: dict) -> tuple:
    """What the writer was told besides the facts, and may repeat."""
    return (json.dumps(payload["context"]), payload["question"], *payload["notes"], payload.get("previous_answer", ""))


def _bad_numbers(reply: dict, ctx: ToolContext, said: tuple) -> list:
    texts = [str(reply.get("answer") or ""), *map(str, _listed(reply.get("points")))]
    return verify.unsupported(texts, ctx.ledger.all(), said)


def _context(ctx: ToolContext, state: AgentState) -> dict:
    """What the answer is about, in words the writer can quote. `state`: the thread's after this turn, which holds
    nothing of another client or decision."""
    found = {"client": state.client, "region": state.region}
    scenario = ctx.catalog.scenarios.get(state.case_id) if state.case_id else None
    if scenario:
        as_of = state.as_of or scenario.as_of
        budget = scenario.budget_cents if state.budget_cents is None else state.budget_cents
        found.update(decision_dated=day(scenario.as_of),
                     deadline=day(state.deadline or scenario.deadline or as_of), budget=money(budget))
        if as_of != scenario.as_of:  # a what-if date cuts the evidence; the decision keeps its own date
            found["evidence_up_to"] = day(as_of)
    return {name: value for name, value in found.items() if value}


TITLES = (("compare_turns", "What changes", "change"), ("plan_budget", "What to book", "book"),
          ("check_guardrail", "Guardrail check", "explain"), ("get_ab_tests", "A/B test", "compare"),
          ("get_performance", "Results", "compare"), ("get_video_segments", "Video segments", "explain"),
          ("inspect_creative", "Creative", "explain"), ("get_limits", "Spending limits", "explain"),
          ("list_ads", "Ads", "inventory"), ("list_placements", "Placements", "inventory"),
          ("search_catalog", "Search", "inventory"),
          ("find_cases", "Decisions", "inventory"), ("get_campaign", "Campaign", "inventory"))


def options_of(outcome: TurnOutcome) -> tuple[AskOption, ...]:
    return tuple(AskOption(id=i, label=label) for i, label, _ in outcome.options)


# ---- building one --------------------------------------------------------------

def live_client(cache_dir: Path | str):
    """A factory of the paid client; nothing is read or built until a turn asks."""
    def build() -> LLMClient:
        settings = load_settings()
        require_live(settings)
        return LLMClient(OpenAIBackend(settings), settings, DiskCache(Path(cache_dir)))

    return build


def media_library(dataset_dir: Path | str, cache_dir: Path | str):
    return None if tools_missing() else MediaLibrary(dataset_dir, cache_dir)


def build_runner(dataset_dir: Path | str, cache_dir: Path | str, *, live: bool = True,
                 limits: AgentLimits | None = None) -> AgentRunner:
    """For the eval harness and scripts. `live=False` gives no model client: every turn fails cleanly."""
    store = EvidenceStore(dataset_dir)

    def refuse():
        raise ConfigError("live model calls are off")

    return AgentRunner(
        store, Catalog.build(store, "eval"),
        client_factory=live_client(Path(cache_dir) / "llm_cache") if live else refuse,
        media=media_library(store.dataset_dir, Path(cache_dir) / "media_cache"),
        limits=limits or load_limits())


__all__ = ["AgentRunner", "TurnOutcome", "build_runner", "live_client", "media_library", "options_of"]
