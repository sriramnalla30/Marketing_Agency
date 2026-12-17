"""The live desk: one request written by the user, planned, evaluated and shown, on this computer only."""
from __future__ import annotations

import http.client
import importlib
import json
import threading

import pytest

from campaign_agent import config
from campaign_agent.llm import env
from campaign_agent.llm.client import OpenAIBackend


def serve_ui():
    return importlib.import_module("scripts.serve_ui")


def refuse_live_client(*args, **kwargs):
    raise AssertionError("a test built a live model client")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("CAMPAIGN_AGENT_OFFLINE", "1")
    for name in ("OUTPUT_PATH", "RUNS_DIR", "DATASET_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(env, "_read_env_file", lambda path: {})
    monkeypatch.setattr(OpenAIBackend, "__init__", refuse_live_client)


@pytest.fixture
def desk(dataset_dir, tmp_path):
    return serve_ui().Desk(dataset_dir, tmp_path / "live", dry_run=True)


def query(desk, **changes):
    base = next(b for b in desk.bases() if b["id"] == "case_01")
    wanted = {"base": "case_01", "question": base["question"], "budget": base["budget"], "as_of": base["as_of"],
              "deadline": base["deadline"], "limit": base["limit"]}
    return {**wanted, **changes}


def test_every_scored_and_sample_request_can_be_a_starting_point(desk):
    ids = [b["id"] for b in desk.bases()]
    assert "case_01" in ids and "case_101" in ids and len(ids) == len(set(ids)) == 537


def test_a_written_request_is_planned_and_evaluated_as_written(desk, dataset_dir):
    requests_file = (dataset_dir / "marketing_requests.csv").read_bytes()
    plan_file = config.CODE_DIR.parent / "output.csv"
    before = plan_file.read_bytes() if plan_file.is_file() else None
    answer = desk.ask(query(desk, question="Split what is left between the two cities.", budget=90))
    case = answer["case"]
    assert case["question"] == "Split what is left between the two cities."
    assert case["budget"] == 90 and case["funded"] <= 90
    assert case["verdict"] in ("PASS", "WARN") and case["candidates"]
    assert (desk.runs_dir / answer["run_id"] / "output.csv").is_file()
    assert (dataset_dir / "marketing_requests.csv").read_bytes() == requests_file
    assert (plan_file.read_bytes() if plan_file.is_file() else None) == before, "the plan file was touched"


def test_a_later_cutoff_shows_what_an_earlier_one_hid(desk):
    early = desk.ask(query(desk))["case"]
    late = desk.ask(query(desk, as_of="2026-06-30", deadline="2026-07-02"))["case"]
    hidden = lambda case: [e["id"] for e in case["timeline"]["events"] if e["kind"] == "hidden"]
    assert "secondary-report_05" in hidden(early) and hidden(late) == []


@pytest.mark.parametrize("changes", [
    {"base": "case_9999"}, {"question": "   "}, {"question": "x" * 2001}, {"budget": -1}, {"budget": "lots"},
    {"budget": float("nan")}, {"budget": True}, {"as_of": "soon"}, {"deadline": "2026-13-01"}, {"limit": 101},
    {"question": 7},
])
def test_a_request_that_cannot_be_planned_is_refused_before_anything_runs(desk, changes):
    with pytest.raises(ValueError):
        desk.ask(query(desk, **changes))
    assert not desk.runs_dir.exists() or not list(desk.runs_dir.iterdir())


@pytest.fixture
def server(desk):
    page = ('<!DOCTYPE html><meta content="default-src \'none\'; style-src \'unsafe-inline\'">'
            '<script type="application/json" id="data">{}</script>')
    running = serve_ui().make_server(desk, page, port=0)
    thread = threading.Thread(target=running.serve_forever, daemon=True)
    thread.start()
    yield running
    running.shutdown()
    running.server_close()


def call(server, method, path, body=None, headers=None, host=None):
    port = server.server_address[1]
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    connection.putrequest(method, path, skip_host=True)
    connection.putheader("Host", host or f"127.0.0.1:{port}")
    for name, value in (headers or {}).items():
        connection.putheader(name, value)
    payload = None if body is None else body.encode("utf-8")
    if payload is not None:
        connection.putheader("Content-Length", str(len(payload)))
    connection.endheaders(payload)
    response = connection.getresponse()
    text = response.read().decode("utf-8")
    connection.close()
    return response.status, text


def allowed(desk):
    return {"Content-Type": "application/json", "X-Desk-Token": desk.token}


def test_the_server_listens_on_this_computer_only(server):
    assert server.server_address[0] == "127.0.0.1"


def test_the_live_page_may_talk_to_its_own_server_and_carries_the_token(server, desk):
    status, text = call(server, "GET", "/")
    assert status == 200 and "connect-src 'self'" in text and desk.token in text
    assert text.index('id="live"') < text.index('id="data"')


def test_the_page_is_told_when_no_model_will_be_called(server):
    _, text = call(server, "GET", "/")
    live = text.split('id="live">', 1)[1].split("</script>", 1)[0]
    assert json.loads(live)["dry_run"] is True


def test_a_question_posted_by_the_page_is_answered(server, desk):
    status, text = call(server, "POST", "/api/ask", json.dumps(query(desk)), allowed(desk))
    assert status == 200, text
    assert json.loads(text)["case"]["id"] == "case_01"


@pytest.mark.parametrize("headers, host, status", [
    ({"Content-Type": "application/json"}, None, 403),
    ({"Content-Type": "application/json", "X-Desk-Token": "guess"}, None, 403),
    ({"Content-Type": "text/plain", "X-Desk-Token": "TOKEN"}, None, 415),
    ({"Content-Type": "application/json", "X-Desk-Token": "TOKEN"}, "evil.example:80", 403),
])
def test_another_page_cannot_spend_the_budget(server, desk, headers, host, status):
    headers = {k: desk.token if v == "TOKEN" else v for k, v in headers.items()}
    got, _ = call(server, "POST", "/api/ask", json.dumps(query(desk)), headers, host)
    assert got == status and (not desk.runs_dir.exists() or not list(desk.runs_dir.iterdir()))


def test_another_host_name_cannot_read_the_page_or_its_token(server, desk):
    status, text = call(server, "GET", "/", host="evil.example:80")
    assert status == 403 and desk.token not in text


@pytest.mark.parametrize("body, status", [("[1]", 400), ("{", 400), ("x" * 30000, 413)])
def test_a_body_that_is_not_one_request_is_refused(server, desk, body, status):
    assert call(server, "POST", "/api/ask", body, allowed(desk))[0] == status


def test_one_question_is_planned_at_a_time(server, desk):
    with desk.lock:
        status, text = call(server, "POST", "/api/ask", json.dumps(query(desk)), allowed(desk))
    assert status == 409 and "still" in json.loads(text)["error"]


def test_an_agent_that_stops_is_reported_without_a_traceback_or_a_key(server, desk, monkeypatch):
    import sys

    key = "sk-" + "air-v1-" + "0123456789abcdef"

    def stops(argv):
        print(f'File "C:/Users/someone/x.py"\nstopped: the endpoint is out of credit {key}', file=sys.stderr)
        return 2

    monkeypatch.setattr(serve_ui(), "agent_main", stops)
    status, text = call(server, "POST", "/api/ask", json.dumps(query(desk)), allowed(desk))
    said = json.loads(text)["error"]
    assert status == 502 and "out of credit" in said
    assert key not in said and "someone" not in said


def test_an_output_path_left_in_the_environment_is_not_written(desk, monkeypatch, tmp_path):
    other = tmp_path / "backup.csv"
    other.write_text("kept", encoding="utf-8")
    monkeypatch.setenv("OUTPUT_PATH", str(other))
    answer = desk.ask(query(desk))
    assert other.read_text(encoding="utf-8") == "kept"
    assert (desk.runs_dir / answer["run_id"] / "output.csv").is_file()


def test_a_second_desk_cannot_share_the_port_of_the_first(server, desk):
    with pytest.raises(OSError):
        serve_ui().make_server(desk, "<!DOCTYPE html>", port=server.server_address[1]).server_close()


def test_a_busy_port_is_said_in_words(server, dataset_dir, tmp_path, monkeypatch, capsys):
    page = tmp_path / "index.html"
    page.write_text("<!DOCTYPE html>", encoding="utf-8")
    monkeypatch.setattr(serve_ui(), "build_main", lambda argv: 0)
    monkeypatch.setattr(serve_ui().ThreadingHTTPServer, "serve_forever", lambda self: None)  # never hang here
    code = serve_ui().main(["--port", str(server.server_address[1]), "--out", str(page),
                            "--dataset-dir", str(dataset_dir), "--dry-run"])
    assert code == 2 and "already in use" in capsys.readouterr().err


def test_a_crash_is_written_to_the_console_in_full_without_a_key(desk, monkeypatch, capfd):
    import sys

    key = "sk-" + "air-v1-" + "0123456789abcdef"

    def crashes(argv):
        print(f"Traceback (most recent call last):\nKeyError: 'scope_9' {key}\nthe run crashed", file=sys.stderr)
        return 2

    monkeypatch.setattr(serve_ui(), "agent_main", crashes)
    with pytest.raises(RuntimeError):
        desk.ask(query(desk))
    console = capfd.readouterr().err
    assert "KeyError: 'scope_9'" in console and key not in console


def test_a_setting_that_cannot_be_read_does_not_drop_the_answer(server, desk, monkeypatch):
    def unreadable():
        raise ValueError("invalid literal for int()")

    monkeypatch.setattr(serve_ui(), "configured_key", unreadable)
    status, text = call(server, "POST", "/api/ask", json.dumps(query(desk)), allowed(desk))
    assert status == 200, text


def test_a_half_sent_question_is_given_up_on(server):
    assert 0 < server.RequestHandlerClass.timeout <= 60


def test_a_key_pasted_into_the_older_ask_route_is_not_kept(server, desk, monkeypatch):
    seen = {}
    monkeypatch.setattr(desk, "ask", lambda asked: seen.update(asked) or {})
    pasted = "sk-" + "a1B2c3D4" * 4

    call(server, "POST", "/api/ask", json.dumps(query(desk, question=f"use {pasted} please")), allowed(desk))

    assert seen and pasted not in seen["question"] and "***" in seen["question"]


def test_a_rating_is_saved_through_the_page_and_returns_with_the_conversation(server, desk):
    def post(path, body, headers=None):
        status, text = call(server, "POST", path, json.dumps(body), headers or allowed(desk))
        return status, json.loads(text)

    thread = post("/api/v1/threads", {})[1]["thread_id"]
    turn = post(f"/api/v1/threads/{thread}/turns",
                {"client_request_id": "r1", "message": "How many ads?", "mode": "offline"})[1]["turn_id"]
    path = f"/api/v1/threads/{thread}/feedback"

    assert post(path, {"turn_id": turn, "rating": "up"}) == (200, {"turn_id": turn, "rating": "up"})
    got = json.loads(call(server, "GET", f"/api/v1/threads/{thread}", headers=allowed(desk))[1])
    assert got["ratings"] == {turn: "up"} and got["asked"] == {turn: {"message": "How many ads?"}}
    assert post(path, {"turn_id": turn, "rating": "great"})[0] == 400
    assert post(path, {"turn_id": "turn-none", "rating": "up"})[0] == 404
    assert post(path, {"turn_id": turn, "rating": None}, {"Content-Type": "application/json"})[0] == 403
