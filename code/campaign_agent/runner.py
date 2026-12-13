"""Many cases into traces, rows and a summary. A case that fails is withheld and the others go on; only a
refused key or an empty balance stops a run."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from pathlib import Path

from evaluation.contract import HEADER

from . import prompts
from .config import CODE_DIR
from .data.dossier import build_dossier, strip_audit
from .llm.client import FatalLLMError, LLMError
from .metrics.engine import compute
from .output.assemble import build_row, decision_metrics
from .output.refs import evidence_refs
from .planning.pipeline import run_case

VISION_PURPOSES = ("media_check", "media_describe", "media_pair")
# A drive path, or a rooted path of two or more parts. "and/or" and "openai/model" are neither.
ABSOLUTE = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/][^\s'\"]*|(?<![^\s'\"(=])/(?:[\w.\-]+/)+[\w.\-]*")


@dataclass(frozen=True)
class RunResult:
    rows: list  # in the order the cases were asked for
    summary: dict


class _Noting:
    """The model client of one case; remembers which of its calls got no usable answer."""

    def __init__(self, client):
        self._client, self.settings, self.failed = client, client.settings, []

    def chat_json(self, purpose: str, messages: list, **options) -> dict:
        try:
            return self._client.chat_json(purpose, messages, **options)
        except FatalLLMError:
            raise
        except LLMError:
            self.failed.append(purpose)
            raise


def _digest(folder: Path, patterns: tuple) -> str:
    """One hash over the names and contents of the files that match."""
    total = hashlib.sha256()
    for path in sorted(p for pattern in patterns for p in folder.glob(pattern) if p.is_file()):
        total.update(path.relative_to(folder).as_posix().encode("utf-8") + b"\0")
        total.update(hashlib.sha256(path.read_bytes()).digest())
    return total.hexdigest()


def _scrubber(store, key: str):
    """Removes the key and local paths from whatever a trace is about to hold."""
    places = ((store.dataset_dir, "<dataset>"), (CODE_DIR.parent, "<repo>"), (Path.home(), "<home>"))
    known = [(text, name) for path, name in places if path != Path(path.anchor)  # "/" would match every slash
             for text in (str(path), str(path).replace("\\", "\\\\"), path.as_posix())]
    known.sort(key=lambda pair: -len(pair[0]))

    def text(value: str) -> str:
        if key:
            value = value.replace(key, "***")
        for place, name in known:
            value = re.sub(re.escape(place), lambda _: name, value, flags=re.IGNORECASE)
        return ABSOLUTE.sub("<path>", value)

    def walk(value):
        if isinstance(value, str):
            return text(value)
        if isinstance(value, dict):
            return {walk(k): walk(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [walk(v) for v in value]
        return value

    return walk


def _where(error: Exception) -> str:
    """The deepest line of this code base that the error passed through."""
    frames = traceback.extract_tb(error.__traceback__)
    for frame in reversed(frames):
        path = Path(frame.filename)
        if path.is_relative_to(CODE_DIR):
            return f"{path.relative_to(CODE_DIR).as_posix()}:{frame.lineno} in {frame.name}"
    last = frames[-1]
    return f"{Path(last.filename).name}:{last.lineno} in {last.name}"


def _withheld(store, case_id: str, error: Exception, usage: list) -> dict:
    """The trace of a case that failed: nothing is funded, and code still states what it can compute."""
    request, metrics = store.request(case_id), []
    refs = [{"source_id": case_id, "detail": "The request; its records could not be processed."}]
    warnings = []
    try:
        dossier = strip_audit(build_dossier(store, case_id))
        request = dossier["request"]
        bundle = compute(dossier)
        metrics = decision_metrics(bundle)
        refs = evidence_refs(dossier, bundle, (), [], [], [], "")
    except Exception as second:  # the records themselves are at fault; the row must still be written
        warnings.append(f"decision metrics could not be computed: {type(second).__name__}: {second}")
    rationale = f"Withheld: processing error {type(error).__name__}; nothing is allocated."
    row = build_row(case_id, request.get("budget_usd") or 0, [], metrics, [], [], refs, rationale)
    return {
        "case_id": case_id, "request": request, "plan_stage": "error",
        "error": {"type": type(error).__name__, "message": str(error), "where": _where(error)},
        "spec": None, "placements": [], "draft": [], "plan": None, "violations": [], "warnings": warnings,
        "llm_calls": [asdict(u) for u in usage], "final_row": row,
    }


def _write_json(path: Path, value: dict) -> None:
    """Whole or not at all."""
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.stem, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", errors="backslashreplace", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=1)
        for pause in (0.1, 0.5, 2.0, None):  # on Windows a file that is being read cannot be replaced
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if pause is None:
                    raise
                time.sleep(pause)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _saved(path: Path, case_id: str, request: dict, stamp: dict) -> dict | None:
    """A trace a resumed run may keep: whole, its own, with every model call answered, and made from the same
    request and dataset by the same code, models and prompts. Anything else is planned again."""
    try:
        trace = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(trace, dict):
        return None
    row = trace.get("final_row")
    kept = (isinstance(row, dict) and set(row) == set(HEADER) and row.get("case_id") == case_id
            and trace.get("case_id") == case_id and trace.get("plan_stage") != "error"
            and not trace.get("degraded")
            and trace.get("request") == request and isinstance(trace.get("llm_calls"), list)
            and all(trace.get(key) == stamp[key] for key in ("models", "prompt_versions", "code", "dataset")))
    return trace if kept else None


def _summary(traces: list, resumed: int, seconds: float, stamp: dict) -> dict:
    """Built from the traces alone, so that a resumed run still accounts for everything its output cost."""
    calls = [call for trace in traces for call in trace["llm_calls"]]
    checks = [check for trace in traces for check in trace.get("media_checks", [])]
    return {
        **stamp,
        "cases": len(traces), "rows": len(traces), "resumed": resumed,
        "stages": dict(Counter(trace["plan_stage"] for trace in traces)),
        "errors": [trace["case_id"] for trace in traces if trace["plan_stage"] == "error"],
        "degraded": [trace["case_id"] for trace in traces if trace.get("degraded")],
        "degraded_calls": dict(Counter(purpose for trace in traces for purpose in trace.get("degraded", []))),
        "calls": len(calls),
        "calls_by_purpose": dict(Counter(c["purpose"] for c in calls)),
        "calls_by_model": dict(Counter(c["model"] for c in calls)),
        "cached_calls": sum(c["cached"] for c in calls),
        "vision_calls": sum(c["purpose"] in VISION_PURPOSES for c in calls),
        "input_tokens": sum(c["input_tokens"] for c in calls),
        "output_tokens": sum(c["output_tokens"] for c in calls),
        "cost_usd": sum(c["cost_usd"] or 0 for c in calls),
        "unpriced_calls": sum(c["cost_usd"] is None for c in calls),  # their cost is missing from cost_usd
        "violations": dict(Counter(v["code"] for trace in traces for v in trace["violations"])),
        "warnings": sum(len(trace["warnings"]) for trace in traces),
        "unverified_checks": sum(check["meets"] is None for check in checks),
        "wall_seconds": round(seconds, 2),
    }


def run(store, case_ids: list, client, *, run_dir: Path, media=None, resume: bool = False,
        concurrency: int = 1) -> RunResult:
    """Writes run_dir/cases/<id>.json as each case finishes, then run_dir/summary.json. Writing the CSV is the
    caller's job. FatalLLMError stops the run; the traces already written can be resumed."""
    started = time.monotonic()
    run_dir = Path(run_dir)
    cases_dir = run_dir / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)
    settings = client.settings
    stamp = {
        "run_id": run_dir.name,
        "models": {"text": settings.model_text, "vision": settings.model_vision, "escalate": settings.model_escalate},
        "prompt_versions": {name: f"{name}.v{number}" for name, number in prompts.VERSIONS.items()},
        "code": _digest(CODE_DIR, ("campaign_agent/**/*.py", "prompts/*.txt")),
        "dataset": _digest(store.dataset_dir, ("*.sqlite", "*.csv", "campaign_briefs/*.md")),
    }
    # Nothing from an earlier run may pass for this one, whether this one finishes or not.
    (run_dir / "summary.json").unlink(missing_ok=True)
    if not resume:
        for case_id in case_ids:
            (cases_dir / f"{case_id}.json").unlink(missing_ok=True)
    scrub = _scrubber(store, settings.api_key)
    stop = threading.Event()

    def plan_case(case_id: str) -> dict:
        begun, usage, noting = time.monotonic(), [], _Noting(client)
        try:
            trace = run_case(store, case_id, noting, media=media, usage=usage).trace
        except FatalLLMError:
            raise
        except Exception as error:  # one broken case must not cost the other rows
            trace = _withheld(store, case_id, error, usage)
        trace.update(stamp)
        trace["degraded"] = noting.failed
        trace["timings_ms"] = {"total": int((time.monotonic() - begun) * 1000)}
        table = json.dumps(trace["placements"], sort_keys=True, ensure_ascii=True)
        trace["candidate_table_digest"] = hashlib.sha256(table.encode("ascii")).hexdigest()
        # The request and the row come from the dataset and from code; the rest may quote an error or a file.
        trace = {key: value if key in ("request", "final_row") else scrub(value) for key, value in trace.items()}
        _write_json(cases_dir / f"{case_id}.json", trace)
        return trace

    def unless_stopped(case_id: str) -> dict | None:
        if stop.is_set():
            return None
        try:
            return plan_case(case_id)
        except BaseException:
            stop.set()  # nothing else is started once the run cannot go on
            raise

    done: dict = {}
    if resume:
        for case_id in case_ids:
            try:
                request = strip_audit(build_dossier(store, case_id))["request"]
            except Exception:  # planned again, where the failure is recorded and the case withheld
                continue
            saved = _saved(cases_dir / f"{case_id}.json", case_id, request, stamp)
            if saved:
                done[case_id] = saved
    resumed = len(done)
    todo = [case_id for case_id in case_ids if case_id not in done]

    if concurrency <= 1:
        for case_id in todo:
            done[case_id] = unless_stopped(case_id)
    else:
        with ThreadPoolExecutor(concurrency) as pool:
            futures = {pool.submit(unless_stopped, case_id): case_id for case_id in todo}
            try:
                for future in as_completed(futures):
                    done[futures[future]] = future.result()
            except BaseException:
                stop.set()
                for future in futures:
                    future.cancel()
                raise

    traces = [done[case_id] for case_id in case_ids]
    summary = _summary(traces, resumed, time.monotonic() - started, stamp)
    _write_json(run_dir / "summary.json", summary)
    return RunResult([trace["final_row"] for trace in traces], summary)
