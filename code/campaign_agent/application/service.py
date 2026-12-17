"""The conversation: validate, answer, check, save and present.

A typed question goes to the model agent, which reads the words and calls tools that compute every figure. A recorded
request and a changed value carry no words to read: they are planned by the command line's own pipeline on a patched
view of one request. Offline, the booking rules come from a saved reading and no model is called; without one nothing
is booked. A turn is stored once and never edited."""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
from dataclasses import replace

from evaluation.conversation import Expected, check_answer

from ..agent.loop import AgentRunner
from ..agent.types import AgentState
from ..conversation.repository import TurnRecord
from ..conversation.state import Frame, carry, date_errors, merge_patch, unknown_names
from ..creative.media import MediaLibrary, tools_missing
from ..data.dossier import build_dossier, strip_audit
from ..data.view import RequestView
from ..discovery.catalog import Catalog
from ..discovery.compare import cited, comparison_rows
from ..llm.client import LLMError
from ..llm.env import AgentLimits, ConfigError
from ..planning.pipeline import run_case
from . import agent_turn, presenter
from .contracts import AskInput, Context, ContextLine, ModelUse, Patch, Stage, TurnResult, Usage
from .readings import replay_client, unread_notes, visible_reading

# Every turn lists all of them, so that what was not done says so.
STAGES = ("route", "resolve", "retrieve", "rules", "plan", "check")
NEEDS_MODEL = ("A typed question is read by the model, so it needs Live. Offline, you can browse Explore, replay an "
               "original request, or change the budget, date or limit of an answer.")
NEEDS_SERVER = "This desk was started without the model. Restart it with --allow-live to ask typed questions."
OVER_CAP = "The spending limit set for {} has been reached, so the model was not asked."
HISTORY_TURNS = 2
NOT_READ = "The booking rules for this decision have not been read, so nothing is planned."
NOTE_NOT_READ = "A booking note in force on that date has not been read, so nothing is planned."
NO_ANSWER = "The model provider did not answer, so nothing is planned."
INSTEAD = "The comparison and the known limits are shown instead."
class Conflict(Exception):
    """The request key was already used in this thread for something else."""


def plan_one(store, scenario_id: str, client, *, media=None, usage: list | None = None, only: dict | None = None):
    """The one way a request is planned: the command line's pipeline, for the desk and for the parity check."""
    return run_case(store, scenario_id, client, media=media, usage=usage, only=only)


def _by_model(rows) -> tuple[ModelUse, ...]:
    """The paid replies of one turn, added up for each model in the order it was first used."""
    found: dict[str, list] = {}
    for row in rows:
        found.setdefault(row.model, []).append(row)
    return tuple(ModelUse(
        model=model, calls=len(used), input_tokens=sum(u.input_tokens for u in used),
        output_tokens=sum(u.output_tokens for u in used),
        cost_usd=None if any(u.cost_usd is None for u in used) else round(sum(u.cost_usd for u in used), 6),
    ) for model, used in found.items())


class _Counting:
    """The model client of one turn; remembers what was asked and what got no answer."""

    def __init__(self, client):
        self._client, self.settings, self.failed = client, client.settings, []

    def chat_json(self, purpose: str, messages: list, **options) -> dict:
        try:
            return self._client.chat_json(purpose, messages, **options)
        except LLMError:
            self.failed.append(purpose)
            raise


class _Work:
    """What one turn has established so far."""

    def __init__(self, context: Context, ask: AskInput, parent: TurnRecord | None):
        self.workspace, self.thread_id, self.ask = context.workspace, context.thread_id, ask
        self.turn_id = f"turn-{secrets.token_hex(8)}"
        self.question = ask.message.strip()
        self.stages = {name: Stage(name=name, status="skipped") for name in STAGES}
        self.warnings: list[str] = []
        self.mode, self.calls, self.cost = ask.mode, 0, 0.0
        self.models: tuple[ModelUse, ...] = ()
        state = dict(parent.state) if parent else {}
        self.blocked = state.pop("blocked", None) or {}  # "ad|scope" -> why the planner gave it nothing
        state.pop("pending", None)  # written by the earlier rule-based reader
        self.memory = AgentState.load(state.pop("agent", None))  # what the model agent remembers
        self.outcome = None  # set when the model agent answered this turn
        self.before = Frame.load(state) if parent else None
        self.frame = self.before or Frame()  # what a turn that changes nothing leaves to its children
        self.declined: list = []  # bookings the saved run's review did not make
        self.withheld = False  # that review spent less than the draft
        self.test_wanted = False  # the model's reading of the request asked for a follow-up test

    def ran(self, name: str, detail: str = "", status: str = "ran") -> None:
        self.stages[name] = Stage(name=name, status=status, detail=detail)


def _digest(ask: AskInput) -> str:
    said = ask.model_dump(mode="json", exclude={"client_request_id"})
    return hashlib.sha256(json.dumps(said, sort_keys=True).encode("utf-8", "surrogatepass")).hexdigest()


def _stored(record: TurnRecord, digest: str) -> TurnResult:
    if record.payload_hash != digest:
        raise Conflict("this request key was already used for a different request")
    return TurnResult.model_validate_json(record.result_json)


def _failed(intent: str, errors: dict, message: str = "") -> dict:
    return {"status": "failed", "intent": intent, "errors": errors, "title": "Not done",
            "message": message or " ".join(errors.values())}


def _cents(usd) -> int | None:
    return None if usd is None else presenter.usd_cents(usd)


def _only(scenario, patch: Patch) -> dict | None:
    """The user's "only here" in the pipeline's terms."""
    only = {}
    if patch.regions is not None:
        wanted = {region.casefold() for region in patch.regions}
        only["scope_ids"] = {s.scope_id for s in scenario.scopes if s.region.casefold() in wanted}
    if patch.ad_ids is not None:
        only["ad_ids"] = set(patch.ad_ids)
    return only or None


class DeskService:
    def __init__(self, store, repository, *, data_version: str, readings, live_client_factory=None,
                 limits: AgentLimits = AgentLimits()):
        """Without a `live_client_factory` no typed question can be answered: nothing here reads words itself."""
        self.store, self.repository, self.readings = store, repository, readings
        self.data_version, self.live_client_factory = data_version, live_client_factory
        self.limits = limits
        self._catalogs: dict = {}
        self._locks: dict = {}
        self._progress: dict = {}
        self._guard = threading.Lock()

    # ---- the interface --------------------------------------------------------

    def create_thread(self, workspace: str = "local") -> str:
        thread_id = f"thread-{secrets.token_hex(8)}"
        self.repository.create_thread(thread_id, workspace)
        return thread_id

    def sessions(self, workspace: str = "local") -> list[dict]:
        return self.repository.sessions(workspace)

    def explore(self) -> dict:
        return self._catalog("local").explore()

    def requests(self) -> list[dict]:
        return self._catalog("local").requests()

    def get_turn(self, workspace: str, thread_id: str, turn_id: str) -> TurnResult | None:
        record = self.repository.turn(workspace, thread_id, turn_id)
        return TurnResult.model_validate_json(record.result_json) if record else None

    def get_thread(self, workspace: str, thread_id: str) -> list[TurnResult] | None:
        if self.repository.thread_workspace(thread_id) != workspace:
            return None
        return [TurnResult.model_validate_json(r.result_json)
                for r in self.repository.turns(workspace, thread_id)]

    def rate(self, workspace: str, thread_id: str, turn_id: str, rating: str | None) -> None:
        """LookupError: the conversation has no such answer."""
        if self.repository.turn(workspace, thread_id, turn_id) is None:
            raise LookupError("no such answer in this conversation")
        self.repository.rate(workspace, thread_id, turn_id, rating)

    def ratings(self, workspace: str, thread_id: str) -> dict[str, str]:
        return self.repository.ratings(workspace, thread_id)

    def asked(self, workspace: str, thread_id: str) -> dict[str, dict]:
        """What was asked for each answer, so that it can be asked again."""
        return {record.turn_id: AskInput.model_validate_json(record.request_json).model_dump(
                    mode="json", exclude_defaults=True, exclude={"client_request_id", "mode"})
                for record in self.repository.turns(workspace, thread_id)}

    def ask(self, context: Context, ask: AskInput) -> TurnResult:
        """LookupError: no such thread or parent for this workspace. Conflict: the request key means something else."""
        if self.repository.thread_workspace(context.thread_id) != context.workspace:
            raise LookupError("no such conversation")
        digest = _digest(ask)
        with self._lock(context.thread_id):  # one conversation works out one turn at a time
            found = self.repository.by_request(context.thread_id, ask.client_request_id)
            if found:
                return _stored(found, digest)
            parent = None
            if ask.parent_turn_id is not None:
                parent = self.repository.turn(context.workspace, context.thread_id, ask.parent_turn_id)
                if parent is None:
                    raise LookupError("no such earlier answer in this conversation")
            work = _Work(context, ask, parent)
            result = self._result(work, parent, self._answer(parent, work))
            if work.outcome is None:  # a control or a replay: the agent is told what it settled
                work.memory = agent_turn.state_after_control(
                    work.memory, work.frame, self._catalog(work.workspace), result.question, result.plan,
                    result.context)
            state = {**work.frame.dump(), "blocked": work.blocked, "agent": work.memory.dump()}
            record = TurnRecord(
                turn_id=work.turn_id, thread_id=work.thread_id, workspace=work.workspace,
                parent_turn_id=result.parent_turn_id, client_request_id=ask.client_request_id, payload_hash=digest,
                request_json=ask.model_dump_json(), result_json=result.model_dump_json(), state=state,
                choices={}, data_version=self.data_version, mode=work.mode,
                usage=result.usage.model_dump())
            if not self.repository.save_turn(record):  # another process committed this key first
                return _stored(self.repository.by_request(context.thread_id, ask.client_request_id), digest)
            return result

    # ---- the steps ------------------------------------------------------------

    def progress(self, workspace: str, thread_id: str, client_request_id: str) -> list[str] | None:
        """The steps of a turn being worked out, in plain words. None: no such conversation."""
        if self.repository.thread_workspace(thread_id) != workspace:
            return None
        with self._guard:
            return list(self._progress.get((thread_id, client_request_id), ()))

    def _lock(self, thread_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(thread_id, threading.Lock())

    def _catalog(self, workspace: str):
        with self._guard:
            if workspace not in self._catalogs:
                self._catalogs[workspace] = Catalog.build(self.store, self.data_version, workspace=workspace)
            return self._catalogs[workspace]

    def _result(self, work: _Work, parent, fields: dict) -> TurnResult:
        warnings = (*work.warnings, *fields.pop("warnings", ()))
        return TurnResult(
            turn_id=work.turn_id, thread_id=work.thread_id, parent_turn_id=parent.turn_id if parent else None,
            question=work.question, stages=tuple(work.stages.values()),
            warnings=tuple(dict.fromkeys(presenter.clean(w) for w in warnings)), data_version=self.data_version,
            usage=Usage(mode=work.mode, calls=work.calls, cost_usd=work.cost, models=work.models), **fields)

    def _answer(self, parent, work: _Work) -> dict:
        ask, catalog = work.ask, self._catalog(work.workspace)
        if work.mode == "live" and self.live_client_factory is None:
            work.mode = "offline"
            work.warnings.append("Live answers are not switched on here; this was worked out offline.")
        if ask.scenario_id is not None:
            return self._original(catalog, work)
        if ask.choice_id is not None or work.question:
            return self._agent(catalog, parent, work)
        return self._control(catalog, parent, work)

    # ---- the model agent ------------------------------------------------------

    def _agent(self, catalog, parent, work: _Work) -> dict:
        """A typed question, or a click on the agent's own question. The model reads it; code computes and checks."""
        chosen, question = None, work.question
        if work.ask.choice_id is not None:
            pending = work.memory.pending_question or {}
            chosen = pending.get("options", {}).get(work.ask.choice_id)
            if not chosen or parent.data_version != self.data_version:
                return _failed("unsupported", {"choice_id": "That choice is not one offered for that answer. "
                                                            "Ask the question again."})
            question, work.question = pending["question"], chosen["label"]
        if work.mode != "live":
            message = NEEDS_SERVER if self.live_client_factory is None else NEEDS_MODEL
            return {"status": "no_match", "intent": "unsupported", "title": "Needs the model", "message": message}
        spent = self._over_cap(work)
        if spent:
            return {"status": "partial", "intent": "unsupported", "title": "Limit reached",
                    "message": OVER_CAP.format(spent)}

        key = (work.thread_id, work.ask.client_request_id)
        with self._guard:
            steps = self._progress.setdefault(key, [])

        def progress(text: str) -> None:
            if not steps or steps[-1] != text:
                steps.append(text)

        try:
            runner = AgentRunner(self.store, catalog, client_factory=self.live_client_factory, media=self._media(),
                                 limits=self.limits)
            memory = agent_turn.with_controls(work.memory, catalog, work.ask.patch)
            outcome = runner.run(question, memory, self._history(parent, work), chosen=chosen, progress=progress)
        finally:
            with self._guard:
                self._progress.pop(key, None)

        work.outcome, work.memory = outcome, outcome.state
        paid = [u for u in outcome.usage if not u.cached]
        work.calls, work.models = len(paid), _by_model(paid)
        work.cost = None if any(u.cost_usd is None for u in paid) else round(sum(u.cost_usd for u in paid), 6)
        for name, detail in agent_turn.stages_of(outcome).items():
            work.ran(name, detail)
        fields = agent_turn.fields_of(outcome, catalog)
        before = work.before
        work.frame = agent_turn.frame_after(outcome, catalog, before, work.turn_id)
        work.blocked = {}
        if outcome.plan is not None and before and before.scenario_id == work.frame.scenario_id:
            record, earlier = self._turn(work, before.plan_turn_id)
            if earlier is not None and record.data_version == self.data_version and fields["context"]:
                fields["delta"] = presenter.delta(earlier, fields["context"], outcome.plan)
        return fields

    def _history(self, parent, work: _Work) -> tuple:
        """The last questions and answers on the line this turn continues."""
        found, record = [], parent
        while record is not None and len(found) < HISTORY_TURNS:
            turn = TurnResult.model_validate_json(record.result_json)
            found.insert(0, {"question": turn.question, "answer": turn.message})
            record = self._turn(work, turn.parent_turn_id)[0]
        return tuple(found)

    def _over_cap(self, work: _Work) -> str:
        """"" when the model may be called, else what has used up its limit."""
        limits = self.limits
        if limits.thread_cap_usd is not None:
            spent = sum(r.usage.get("cost_usd") or 0 for r in self.repository.turns(work.workspace, work.thread_id))
            if spent >= limits.thread_cap_usd:
                return "this conversation"
        if limits.day_cap_usd is not None and self.repository.spent_today(work.workspace) >= limits.day_cap_usd:
            return "today"
        return ""

    # ---- recorded requests and changed values ---------------------------------

    def _original(self, catalog, work: _Work) -> dict:
        """Start from one recorded request's own snapshot, whatever the conversation held. Words sent with it are not
        read: the request is replayed as it was written."""
        scenario = catalog.scenarios.get(work.ask.scenario_id)
        if scenario is None:
            return _failed("book", {"scenario_id": "There is no such original request."})
        work.question = presenter.clean(scenario.question)
        work.before, work.frame, work.blocked = None, Frame(), {}
        work.ran("resolve", "the original request")
        return self._decide(catalog, work, "book", scenario)

    def _control(self, catalog, parent, work: _Work) -> dict:
        """A value changed on an earlier answer."""
        if parent is None or not work.ask.patch.changes():
            return _failed("unsupported", {"message": "Write a question, or pick one of the choices."})
        scenario = catalog.scenarios.get(work.before.scenario_id)
        if scenario is None:
            return _failed("change", {"message": "That answer has no decision behind it to change. Ask a question "
                                                 "first."})
        return self._decide(catalog, work, "change", scenario)

    def _turn(self, work: _Work, turn_id: str | None) -> tuple:
        record = self.repository.turn(work.workspace, work.thread_id, turn_id) if turn_id else None
        return (record, TurnResult.model_validate_json(record.result_json)) if record else (None, None)

    def _expected(self, view, scenario, patch: Patch, regions: tuple, context: ContextLine) -> Expected:
        return Expected(
            campaign_id=scenario.campaign_id, as_of=context.as_of, budget_cents=context.budget_cents,
            regions=regions, only_regions=patch.regions, only_ad_ids=patch.ad_ids,
            scope_regions={s.scope_id: s.region for s in scenario.scopes},
            scope_caps={s["scope_id"]: _cents(s["max_spend_usd"])
                        for s in view.scopes_for_case(scenario.scenario_id)})

    def _decide(self, catalog, work: _Work, kind: str, scenario) -> dict:
        """One decision snapshot is settled: compare or book it with what the user has set. `kind`: "book" for a
        recorded request, "change" for a new value on an earlier answer."""
        frame, dropped = carry(work.before, scenario.campaign_id, scenario.scenario_id)
        work.warnings += dropped
        if frame is not work.before:
            work.blocked = {}
        delivered = tuple(dict.fromkeys(d[0] for d in scenario.delivered))
        patch = merge_patch(frame.patch, work.ask.patch)
        errors = {**unknown_names(scenario, patch, delivered), **date_errors(scenario, patch)}
        if errors:
            return _failed(kind, errors,
                           f"That cannot be planned. {' '.join(errors.values())} The previous answer is unchanged.")
        # A new budget is a booking question, since nothing else spends it; another value is worked out the way the
        # answer it changes was.
        answer = "book" if kind == "book" or patch.budget_cents != frame.patch.budget_cents else \
            frame.answer or "compare"
        shown = patch.regions or () if answer == "book" else frame.regions
        view = RequestView(self.store, scenario.scenario_id, patch)
        rows, evidence = comparison_rows(view, scenario.scenario_id, regions=shown)
        work.ran("retrieve", "evidence visible at the cutoff")

        work.blocked = {}  # reasons seen at another cutoff must not be told at this one
        trace, refused = self._plan(view, scenario, patch, work) if answer == "book" else (None, "")
        context = presenter.context_line(scenario, patch, shown, answer)
        metric, plan = scenario.secondary_metric, None
        labels = {r.ad_id: r.ad_label for r in rows}
        if trace:
            work.blocked = {f"{p['ad_id']}|{p['scope_id']}": p["blocked"] for p in trace["placements"]}
            regions = {s.scope_id: s.region for s in scenario.scopes}
            plan = presenter.plan_of(trace, context.budget_cents, rows, labels, regions, metric,
                                     self._drafted_by(trace, work))
        rows, plan, citations = cited(view, context.as_of, rows, plan, evidence)
        facts = presenter.facts(rows, metric)
        warnings = [*presenter.assumptions(scenario, patch)]
        if plan:
            facts = (*facts, *presenter.plan_facts(plan, patch))
            if work.mode != "live" and any("creative_unverified" in codes for codes in work.blocked.values()):
                warnings.append("A booking note's picture condition is not checked offline, so that placement is held.")
        wants_test = kind == "book" and work.test_wanted
        if wants_test:
            facts = (*facts, presenter.proposed_test(rows))
            warnings.append("The follow-up test is only proposed, not run; no money is booked for it.")

        unbooked = [a for a in (plan.allocations if plan else ()) if [a.ad_id, a.scope_id] in work.declined]
        warnings += [f"The model review of the original request did not book {a.ad_label} in {a.region}. This offline "
                     "draft does, and nothing has reviewed it." for a in unbooked]
        run = {"request": view.request(scenario.scenario_id), "trace": trace} if plan else None
        expected = self._expected(view, scenario, patch, shown, context)
        checks = check_answer(view, expected, rows=rows, facts=facts, citations=citations, plan=plan, run=run)
        work.ran("check")
        status = "partial" if refused or (unbooked and work.withheld) else "answered"
        if any(c.status == "fail" for c in checks):
            status = "partial"
            if plan:
                plan, facts = None, tuple(f for f in facts if not f.id.startswith("plan:"))
                refused = "The drafted plan failed a check and was withdrawn, so nothing is planned."
            warnings.append("A check of this answer failed; see the checks.")

        if plan:
            message = presenter.booking_message(plan, rows, work.blocked, metric)
        elif refused:
            message = f"{refused} {INSTEAD}"
        else:
            message = presenter.comparison_message(rows, metric)
        if wants_test:
            message = f"{message} A follow-up test is only proposed, not run."
        if plan and any(w.startswith("Hypothetical") for w in warnings):
            message = f"Hypothetically: {message}"

        work.frame = replace(
            frame, campaign_id=scenario.campaign_id, scenario_id=scenario.scenario_id,
            regions=tuple(shown) or frame.regions, patch=patch, answer=answer,
            plan_turn_id=work.turn_id if plan else frame.plan_turn_id,
            evidence_turn_id=work.turn_id if rows else frame.evidence_turn_id)
        titles = {"book": "Booking plan", "compare": "Comparison"}
        return {"status": status, "intent": kind, "title": titles[answer], "message": message, "context": context,
                "rows": rows, "facts": facts, "plan": plan, "citations": citations, "checks": checks,
                "warnings": warnings, "delta": self._delta(work, scenario, answer, context, plan),
                "suggestions": presenter.suggestions(answer, rows, plan, tuple(shown))}

    def _delta(self, work: _Work, scenario, answer: str, context: ContextLine, plan) -> tuple:
        """Against the last answer of the same kind about the same decision, on the same data."""
        before = work.before
        if not before or before.scenario_id != scenario.scenario_id:
            return ()
        record, earlier = self._turn(work, before.plan_turn_id if answer == "book" else before.evidence_turn_id)
        if earlier is None:
            return ()
        if record.data_version != self.data_version:
            work.warnings.append("The data changed since the earlier answer, so the two are not set side by side.")
            return ()
        return presenter.delta(earlier, context, plan)

    # ---- planning ---------------------------------------------------------------

    def _plan(self, view, scenario, patch: Patch, work: _Work) -> tuple:
        """(the planning trace, "") or (None, why nothing was planned)."""
        scenario_id, media, live = scenario.scenario_id, None, work.mode == "live"
        if live:
            spent = self._over_cap(work)  # a replayed request and a changed value are paid like a typed question
            if spent:
                work.ran("plan", "a spending limit of the desk was reached", "failed")
                return None, OVER_CAP.format(spent)
            try:
                client, media = self.live_client_factory(), self._media()
            except (LLMError, ConfigError, ValueError):
                work.cost = None
                work.ran("plan", "the model could not be reached", "failed")
                return None, NO_ANSWER
        else:
            reading = self.readings.reading_for(scenario_id)
            if reading is None or reading.get("question") not in (None, scenario.question):
                work.ran("rules", "no saved reading", "failed")
                return None, NOT_READ
            dossier = strip_audit(build_dossier(view, scenario_id))
            if unread_notes(dossier, strip_audit(build_dossier(self.store, scenario_id))):
                work.ran("rules", "a note the saved reading never saw", "failed")
                return None, NOTE_NOT_READ
            client = replay_client(visible_reading(reading, dossier))
            work.declined, work.withheld = reading.get("declined") or [], bool(reading.get("withheld"))
            work.ran("rules", "saved reading, quotes checked again", "cached")
        counting, usage, trace = _Counting(client), [], None
        try:
            trace = plan_one(view, scenario_id, counting, media=media, usage=usage,
                             only=_only(scenario, patch)).trace
        except (LLMError, ConfigError):
            pass  # the provider's words are not repeated to the user
        if live:
            paid = [u for u in usage if not u.cached]
            work.calls = len(paid) + len(counting.failed)
            unknown = counting.failed or any(u.cost_usd is None for u in paid)
            work.cost = None if unknown else round(sum(u.cost_usd for u in paid), 6)
            work.models = _by_model(paid)
        if trace is None or counting.failed:
            work.ran("plan", "a model call got no answer", "failed")
            return None, NO_ANSWER
        work.test_wanted = bool((trace.get("spec") or {}).get("test_wanted"))
        if live:
            work.ran("rules", "read from the records by the model, quotes checked")
        work.ran("plan", "amounts set by code")
        return trace, ""

    def _media(self):
        """Pictures for a live check, cached beside the conversation file. None: nothing is looked at."""
        path = getattr(self.repository, "path", None)
        if path is None or tools_missing():
            return None
        return MediaLibrary(self.store.dataset_dir, path.parent / "media_cache")

    @staticmethod
    def _drafted_by(trace: dict, work: _Work) -> str:
        if work.mode != "live" or trace["plan_stage"] == "fallback":
            return "code"
        return "model" if json.loads(trace["final_row"]["allocations_json"]) != trace["draft"] else "code"
