"""Campaign Desk, live: the built page plus a screen that plans one request you write. This computer only.

python code/scripts/serve_ui.py [--port 8765] [--open] [--dry-run] [any option of build_ui.py]

The page is built as by build_ui.py, then served on 127.0.0.1. A question you write is planned by the same agent,
checked by the same evaluator and recorded under code/runs/live/. It never touches output.csv, the batch run's traces or
the reports. Each question calls the model, unless --dry-run is given.

The conversational interface (/api/v1): with --allow-live, a typed question is answered by the model agent, which calls
tools that compute every figure. Without it no model is called: typed questions are not guessed at, while Explore,
replaying an original request and changing a budget, date or limit still work from the dataset and saved readings.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import io
import json
import math
import os
import re
import secrets
import sys
import threading
import time
import webbrowser
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from campaign_agent import config  # noqa: E402
from campaign_agent.data.store import EvidenceStore, read_csv  # noqa: E402
from campaign_agent.application.contracts import AskInput, Context  # noqa: E402
from campaign_agent.llm.cache import DiskCache  # noqa: E402
from campaign_agent.llm.client import LLMClient, OpenAIBackend  # noqa: E402
from campaign_agent.llm.env import load_limits, load_settings, require_live  # noqa: E402
from campaign_agent.runner import ABSOLUTE, _digest  # noqa: E402
from evaluation.main import review  # noqa: E402
from evaluation.report import load_run  # noqa: E402
from main import main as agent_main  # noqa: E402
from scripts.build_ui import OBJECTIVES, SEVERITY_ORDER, case_record  # noqa: E402
from scripts.build_ui import main as build_main, page as build_page  # noqa: E402
from scripts.package import KEYS, configured_key, holds_key  # noqa: E402

REQUEST_FILES = ("sample_marketing_requests.csv", "marketing_requests.csv")
QUESTION_LIMIT = 2000
BODY_LIMIT = 20_000
DATA_BLOCK = '<script type="application/json" id="data">'
THREAD_PATH = re.compile(r"/api/v1/threads/([A-Za-z0-9_-]{1,64})(/turns|/progress|/feedback)?")
WORKSPACE = "local"


def _live_client(runs_dir: Path):
    """Builds the paid client only when a live turn asks for one."""
    def build():
        settings = load_settings()
        require_live(settings)
        return LLMClient(OpenAIBackend(settings), settings, DiskCache(Path(runs_dir) / "llm_cache"))

    return build


def _conversation(dataset_dir: Path, runs_dir: Path, allow_live: bool):
    """The conversational service, imported when first used: the one-request desk does not need it."""
    from campaign_agent.application.readings import TraceReadings
    from campaign_agent.application.service import DeskService
    from campaign_agent.conversation.repository import SqliteRepository

    store = EvidenceStore(dataset_dir)
    readings = TraceReadings((config.CODE_DIR / "traces",
                              config.CODE_DIR / "runs" / "sample_marketing_requests" / "cases"))
    version = _digest(store.dataset_dir, ("*.sqlite", "*.csv", "campaign_briefs/*.md"))[:16]
    return DeskService(store, SqliteRepository(Path(runs_dir) / "desk.sqlite"), data_version=version,
                       readings=readings, live_client_factory=_live_client(runs_dir) if allow_live else None, limits=load_limits())


def _amount(value, name: str, top: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a number")
    if not 0 <= value <= top:
        raise ValueError(f"{name} must be between 0 and {top:g}")
    return float(value)


def _day(value, name: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a date written as YYYY-MM-DD") from None


class Desk:
    """Plans and evaluates one written request at a time."""

    def __init__(self, dataset_dir: Path, runs_dir: Path, dry_run: bool = False, allow_live: bool = False):
        self.dataset_dir, self.runs_dir, self.dry_run = Path(dataset_dir), Path(runs_dir), dry_run
        self.allow_live = allow_live and not dry_run
        self.token = secrets.token_urlsafe(24)
        self.lock = threading.Lock()  # one request of the /api/ask screen at a time
        self._service_lock = threading.Lock()
        self._service = None
        self._rows = {row["case_id"]: row for name in REQUEST_FILES
                      for row in read_csv(self.dataset_dir / name)[1]}

    @property
    def modes(self) -> list[str]:
        return ["offline", "live"] if self.allow_live else ["offline"]

    def service(self):
        with self._service_lock:
            if self._service is None:
                self._service = _conversation(self.dataset_dir, self.runs_dir, self.allow_live)
            return self._service

    def bases(self) -> list[dict]:
        """The requests a question can start from: each brings its campaign, its places and its guardrail."""
        return [{"id": case_id, "campaign": row["campaign_id"], "objective": OBJECTIVES.get(row["objective"], ""),
                 "question": row["question"], "budget": float(row["budget_usd"]), "as_of": row["as_of"],
                 "deadline": row["decision_deadline"], "limit": float(row["secondary_limit_pct"]),
                 "guardrail": row["secondary_metric"].replace("_", " ")} for case_id, row in self._rows.items()]

    def request_row(self, query: dict) -> dict:
        """The request as written, in the columns of the request file. ValueError says what is wrong with it."""
        base = self._rows.get(query.get("base")) if isinstance(query.get("base"), str) else None
        if base is None:
            raise ValueError("choose a request to start from")
        question = query.get("question")
        if not isinstance(question, str) or not question.strip() or len(question) > QUESTION_LIMIT:
            raise ValueError(f"write a question of at most {QUESTION_LIMIT} characters")
        return {**base, "question": question.strip(),
                "budget_usd": str(_amount(query.get("budget"), "budget", 1_000_000)),
                "as_of": _day(query.get("as_of"), "evidence cutoff"),
                "decision_deadline": _day(query.get("deadline"), "decision deadline"),
                "secondary_limit_pct": str(_amount(query.get("limit"), "guardrail limit", 100))}

    def ask(self, query: dict) -> dict:
        row = self.request_row(query)
        started = time.monotonic()
        run_id = f"live-{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        request_file = self.runs_dir / f"{run_id}.request.csv"
        with request_file.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
            writer.writerow(row)
        self._plan(request_file, run_id)

        run_dir, case_id = self.runs_dir / run_id, row["case_id"]
        store = EvidenceStore(self.dataset_dir, requests_file=request_file)
        traces, _ = load_run(run_dir)
        output = run_dir / "output.csv"
        requests = read_csv(request_file)[1]
        findings = [f.to_dict() for f in review(store, output, requests, "release", traces)]
        rows = {r["case_id"]: r for r in read_csv(output)[1]}
        own = sorted((f for f in findings if f["case_id"] == case_id),
                     key=lambda f: SEVERITY_ORDER.get(f["severity"], 3))
        broken_file = any(f["case_id"] is None and f["severity"] == "error" for f in findings)
        case = case_record(store, case_id, rows.get(case_id), traces.get(case_id), own, broken_file)
        note = ("The model did not answer part of this, so that part is what code drafted."
                if traces.get(case_id, {}).get("degraded") else "")
        return {"case": case, "run_id": run_id, "seconds": round(time.monotonic() - started, 1), "note": note,
                "dry_run": self.dry_run}

    def _plan(self, request_file: Path, run_id: str) -> None:
        arguments = ["--requests", str(request_file), "--runs-dir", str(self.runs_dir), "--run-id", run_id,
                     "--output", str(self.runs_dir / run_id / "output.csv"),  # OUTPUT_PATH must not redirect it
                     "--dataset-dir", str(self.dataset_dir), *(["--dry-run"] if self.dry_run else [])]
        out, err = (io.TextIOWrapper(io.BytesIO(), encoding="utf-8", errors="replace") for _ in range(2))
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = agent_main(arguments)
        if code == 2:  # 1 still has a row to show: its trace says what failed
            err.flush()
            text = err.buffer.getvalue().decode("utf-8", "replace").strip()
            print(_no_keys(text), file=sys.__stderr__, flush=True)  # the whole account stays on this console
            said = text.splitlines()
            raise RuntimeError(_scrubbed(said[-1] if said else "the agent did not run"))


def _key() -> str:
    """The configured key, or nothing when the settings cannot be read; the key's shape is still looked for."""
    try:
        return configured_key()
    except ValueError:
        return ""


def _no_keys(text: str) -> str:
    key = _key()
    if len(key) >= 8:
        text = text.replace(key, "***")
    return KEYS.sub("***", text)


def redacted(message: str, live: bool) -> str:
    """A key pasted into a question is not stored or shown back. Offline, the configured key is not read for this."""
    key = _key() if live else ""
    if len(key) >= 8:
        message = message.replace(key, "***")
    return KEYS.sub("***", message)


def _scrubbed(text: str) -> str:
    return ABSOLUTE.sub("<path>", _no_keys(text))[:400]


def live_page(built: str, desk: Desk) -> str:
    """The built page, allowed to talk to its own server and told how."""
    told = {"token": desk.token, "dry_run": desk.dry_run, "modes": desk.modes, "bases": desk.bases()}
    live = json.dumps(told, ensure_ascii=False).replace("<", "\\u003c")
    page = built.replace("default-src 'none';", "default-src 'none'; connect-src 'self';", 1)
    return page.replace(DATA_BLOCK, f'<script type="application/json" id="live">{live}</script>\n{DATA_BLOCK}', 1)


class _Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"  # on Windows, reuse lets a second desk share the port of the first


def make_server(desk: Desk, built: str, port: int) -> ThreadingHTTPServer:
    page = live_page(built, desk).encode("utf-8", "backslashreplace")

    class Handler(BaseHTTPRequestHandler):
        timeout = 30  # seconds: a request that stops half way is dropped

        def log_message(self, *args):
            pass

        def _send(self, status: int, body: bytes, kind: str = "application/json") -> None:
            self.send_response(status)
            for name, value in (("Content-Type", f"{kind}; charset=utf-8"), ("Content-Length", str(len(body))),
                                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                                ("X-Frame-Options", "DENY")):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _refuse(self, status: int, why: str) -> None:
            self._send(status, json.dumps({"error": why}).encode("utf-8"))

        def _ours(self) -> bool:
            """A name that resolves here by trickery must not reach the page, its token or the agent."""
            port_in_use = self.server.server_address[1]
            return self.headers.get("Host") in {f"127.0.0.1:{port_in_use}", f"localhost:{port_in_use}"}

        def _token(self) -> bool:
            sent = (self.headers.get("X-Desk-Token") or "").encode()
            return secrets.compare_digest(sent, desk.token.encode())

        def _reply(self, value) -> None:
            body = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if holds_key(body, _key() if desk.allow_live else ""):  # offline, no key was ever read
                return self._refuse(502, "the answer was not shown: it holds something that looks like a key")
            return self._send(200, body)

        def _guarded(self, work) -> None:
            """A conversation request: every failure becomes a status and a sentence, never a traceback."""
            try:
                return work()
            except Exception as error:
                if type(error) is LookupError:  # the service's "no such thread"; a KeyError is a bug, not a 404
                    return self._refuse(404, "no such conversation")
                if type(error).__name__ == "Conflict":
                    return self._refuse(409, "this request key was already used for another question")
                print(f"a turn failed: {type(error).__name__}: {_scrubbed(str(error))}", file=sys.__stderr__)
                return self._refuse(500, f"the question failed ({type(error).__name__}); see the console")

        def _read(self, path: str) -> None:
            if path == "/api/v1/explore":
                return self._reply(desk.service().explore())
            if path == "/api/v1/requests":
                return self._reply({"requests": desk.service().requests()})
            if path == "/api/v1/threads":
                return self._reply({"sessions": desk.service().sessions(WORKSPACE)})
            match = THREAD_PATH.fullmatch(path)
            if match and match[2] == "/progress":
                request = parse_qs(urlsplit(self.path).query).get("request", [""])[0][:100]
                steps = desk.service().progress(WORKSPACE, match[1], request)
                return self._refuse(404, "no such conversation") if steps is None else self._reply({"steps": steps})
            turns = desk.service().get_thread(WORKSPACE, match[1]) if match and not match[2] else None
            if turns is None:
                return self._refuse(404, "no such conversation")
            return self._reply({"thread_id": match[1], "turns": [t.model_dump(mode="json") for t in turns],
                                "ratings": desk.service().ratings(WORKSPACE, match[1]),
                                "asked": desk.service().asked(WORKSPACE, match[1])})

        def _rate(self, thread_id: str, query: dict) -> None:
            turn_id, rating = query.get("turn_id"), query.get("rating")
            if not isinstance(turn_id, str) or rating not in (None, "up", "down"):
                return self._refuse(400, "a rating is up, down or nothing, for one answer")
            desk.service().rate(WORKSPACE, thread_id, turn_id, rating)
            return self._reply({"turn_id": turn_id, "rating": rating})

        def _turn(self, thread_id: str, query: dict) -> None:
            if isinstance(query.get("message"), str):  # a pasted key is not stored or shown back
                query = {**query, "message": redacted(query["message"], desk.allow_live)}
            try:
                ask = AskInput.model_validate(query)
            except ValueError as error:
                fields = {".".join(str(p) for p in e["loc"]) for e in getattr(error, "errors", lambda: [])()}
                return self._refuse(400, f"the question could not be read: {', '.join(sorted(fields)) or 'bad input'}")
            if ask.mode == "live" and not desk.allow_live:
                return self._refuse(403, "live mode is not enabled on this server")
            if ask.mode == "replay":
                return self._refuse(400, "replay is the standalone demo; ask offline here")
            # The service works out one turn of a conversation at a time; other conversations are not held up.
            return self._reply(desk.service().ask(Context(thread_id=thread_id), ask).model_dump(mode="json"))

        def do_GET(self):  # noqa: N802
            if not self._ours():
                return self._refuse(403, "not this server")
            path = self.path.split("?")[0]
            if path.startswith("/api/v1/"):
                if not self._token():
                    return self._refuse(403, "reload the page and ask again")
                return self._guarded(lambda: self._read(path))
            if path not in ("/", "/index.html"):
                return self._refuse(404, "no such page")
            return self._send(200, page, "text/html")

        def do_POST(self):  # noqa: N802
            try:
                length = int(self.headers.get("Content-Length") or "")
            except ValueError:
                return self._refuse(411, "the length of the request is missing")
            body = self.rfile.read(min(max(length, 0), 1_000_000))  # read first: an unread body resets the reply
            if not self._ours():
                return self._refuse(403, "not this server")
            match = THREAD_PATH.fullmatch(self.path)
            turn = match[1] if match and match[2] == "/turns" else None
            rated = match[1] if match and match[2] == "/feedback" else None
            if self.path not in ("/api/ask", "/api/v1/threads") and turn is None and rated is None:
                return self._refuse(404, "no such action")
            if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
                return self._refuse(415, "send the question as JSON")
            if not self._token():
                return self._refuse(403, "reload the page and ask again")
            if length > BODY_LIMIT:
                return self._refuse(413, "the question is too long")
            if self.path == "/api/ask" and not (desk.allow_live or desk.dry_run):  # this route plans with the model
                return self._refuse(403, "live mode is not enabled on this server")
            try:
                query = json.loads(body.decode("utf-8"))
            except (ValueError, RecursionError):  # unreadable, or nested too deeply to read
                query = None
            if not isinstance(query, dict):
                return self._refuse(400, "the question could not be read")
            if self.path == "/api/v1/threads":
                return self._guarded(lambda: self._reply({"thread_id": desk.service().create_thread(WORKSPACE)}))
            if turn is not None:
                return self._guarded(lambda: self._turn(turn, query))
            if rated is not None:
                return self._guarded(lambda: self._rate(rated, query))
            if isinstance(query, dict) and isinstance(query.get("question"), str):  # a pasted key is not kept
                query = {**query, "question": redacted(query["question"], desk.allow_live)}
            if not desk.lock.acquire(blocking=False):
                return self._refuse(409, "the last question is still being planned")
            try:
                answer = json.dumps(desk.ask(query), ensure_ascii=False, allow_nan=False).encode("utf-8")
            except ValueError as error:
                return self._refuse(400, _scrubbed(str(error)))
            except RuntimeError as error:
                return self._refuse(502, str(error))
            except Exception as error:  # the page must get an answer, and the cause stays on this console
                print(f"a question failed: {type(error).__name__}: {_scrubbed(str(error))}", file=sys.__stderr__)
                return self._refuse(500, f"the question failed ({type(error).__name__}); see the console")
            finally:
                desk.lock.release()
            if holds_key(answer, _key()):
                return self._refuse(502, "the answer was not shown: it holds something that looks like a key")
            return self._send(200, answer)

    return _Server(("127.0.0.1", port), Handler)


def built_page(build_args: list[str], output: Path, out: Path) -> str | None:
    """The desk page. Without an earlier run there is nothing to review, so it holds Ask alone. None: not built."""
    if not Path(output).is_file() and "--output" not in build_args:
        print(f"no earlier run ({Path(output).name}): starting with Ask only")
        return build_page({})
    if build_main(build_args) != 0:
        return None
    config.utf8_console()
    return Path(out).read_text(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    config.utf8_console()
    parser = argparse.ArgumentParser(description="Serve Campaign Desk with a screen for your own questions")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="open the page in your browser")
    parser.add_argument("--dry-run", action="store_true", help="no model and no key: the drafted plans only")
    parser.add_argument("--allow-live", action="store_true",
                        help="let Ask call the model for typed questions (costs money)")
    args, build_args = parser.parse_known_args(argv)
    paths = argparse.ArgumentParser(add_help=False)
    paths.add_argument("--out", default=str(config.CODE_DIR / "runs" / "ui" / "index.html"))
    paths.add_argument("--dataset-dir", default=str(config.CODE_DIR.parent / "dataset"))
    paths.add_argument("--output", default=str(config.CODE_DIR.parent / "output.csv"))
    chosen = paths.parse_known_args(build_args)[0]

    built = built_page(build_args, Path(chosen.output), Path(chosen.out))
    if built is None:
        return 2
    desk = Desk(config.require_dataset(Path(chosen.dataset_dir).resolve()), config.CODE_DIR / "runs" / "live",
                args.dry_run, args.allow_live)
    try:
        server = make_server(desk, built, args.port)
    except OSError:
        print(f"port {args.port} is already in use or not allowed: stop the other desk, or pass --port", file=sys.stderr)
        return 2
    address = f"http://127.0.0.1:{server.server_address[1]}/#/ask"
    cost = ("Ask calls the model for each question you type" if desk.allow_live
            else "Ask is offline: no model is called")
    print(f"Campaign Desk: {address}\n{cost}. Ctrl+C stops it.", flush=True)
    if args.open:
        webbrowser.open(address)
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()
    server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
