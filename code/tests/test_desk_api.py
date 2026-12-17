"""The conversational HTTP interface of the local desk: same-origin, token-checked, offline unless allowed."""
from __future__ import annotations

import http.client
import importlib
import json
import threading

import pytest

from campaign_agent.application.contracts import AskInput, Context
from campaign_agent.llm import env
from campaign_agent.llm.client import OpenAIBackend


def serve_ui():
    return importlib.import_module("scripts.serve_ui")


def refuse_live_client(*args, **kwargs):
    raise AssertionError("a test built a live model client")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for name in ("OUTPUT_PATH", "RUNS_DIR", "DATASET_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(env, "_read_env_file", lambda path: {})
    monkeypatch.setattr(OpenAIBackend, "__init__", refuse_live_client)


@pytest.fixture(scope="module")
def shared_desk(dataset_dir, tmp_path_factory):
    return serve_ui().Desk(dataset_dir, tmp_path_factory.mktemp("desk"), dry_run=True)


@pytest.fixture
def server(shared_desk):
    running = serve_ui().make_server(shared_desk, "<!DOCTYPE html><script type=\"application/json\" id=\"data\">"
                                     "{}</script>", port=0)
    thread = threading.Thread(target=running.serve_forever, daemon=True)
    thread.start()
    yield running
    running.shutdown()
    running.server_close()


def call(server, desk, method, path, body=None, headers=None, host=None):
    port = server.server_address[1]
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    sent = {"Content-Type": "application/json", "X-Desk-Token": desk.token} if headers is None else headers
    payload = None if body is None else (body if isinstance(body, str) else json.dumps(body)).encode("utf-8")
    connection.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    connection.putheader("Host", host or f"127.0.0.1:{port}")
    for name, value in sent.items():
        connection.putheader(name, value)
    if payload is not None:
        connection.putheader("Content-Length", str(len(payload)))
    connection.endheaders(payload)
    response = connection.getresponse()
    text = response.read().decode("utf-8")
    connection.close()
    return response.status, json.loads(text) if text.startswith(("{", "[")) else text


def new_thread(server, desk):
    status, body = call(server, desk, "POST", "/api/v1/threads", {})
    assert status == 200, body
    return body["thread_id"]


def ask(server, desk, thread, request_id, message="", **fields):
    return call(server, desk, "POST", f"/api/v1/threads/{thread}/turns",
                {"client_request_id": request_id, "message": message, **fields})


def test_a_typed_question_is_not_guessed_at_without_the_model(server, shared_desk):
    thread = new_thread(server, shared_desk)
    status, turn = ask(server, shared_desk, thread, "a", "Which Starbucks ads ran in Boston?")
    assert status == 200, turn
    assert turn["status"] == "no_match" and turn["title"] == "Needs the model" and "--allow-live" in turn["message"]
    assert turn["usage"]["calls"] == 0 and not turn["ads"]


def test_an_original_request_is_replayed_without_a_model(server, shared_desk):
    thread = new_thread(server, shared_desk)
    status, turn = ask(server, shared_desk, thread, "a", scenario_id="case_01")
    assert status == 200, turn
    assert turn["plan"]["held_cents"] == 1500 and turn["usage"]["calls"] == 0


def test_progress_of_a_turn_can_be_read_by_the_conversation_only(server, shared_desk):
    thread = new_thread(server, shared_desk)
    assert call(server, shared_desk, "GET", f"/api/v1/threads/{thread}/progress?request=a") == (200, {"steps": []})
    assert call(server, shared_desk, "GET", "/api/v1/threads/nothing-here/progress?request=a")[0] == 404
    assert call(server, shared_desk, "GET", f"/api/v1/threads/{thread}/progress?request=a", headers={})[0] == 403


def test_a_thread_can_be_read_back_and_a_repeat_is_one_turn(server, shared_desk):
    thread = new_thread(server, shared_desk)
    first = ask(server, shared_desk, thread, "same", "Which Starbucks ads ran in Boston?")[1]
    again = ask(server, shared_desk, thread, "same", "Which Starbucks ads ran in Boston?")[1]
    assert again["turn_id"] == first["turn_id"]
    status, body = call(server, shared_desk, "GET", f"/api/v1/threads/{thread}")
    assert status == 200 and [t["turn_id"] for t in body["turns"]] == [first["turn_id"]]


def sessions(server, desk):
    status, body = call(server, desk, "GET", "/api/v1/threads")
    assert status == 200, body
    return body["sessions"]


def test_each_conversation_is_listed_as_a_session_latest_activity_first(server, shared_desk):
    first, second = new_thread(server, shared_desk), new_thread(server, shared_desk)
    ask(server, shared_desk, first, "a", "Which Starbucks ads ran in Boston?")
    ask(server, shared_desk, second, "a", "Which Starbucks ads ran in Seattle?")
    ids = [s["thread_id"] for s in sessions(server, shared_desk)]
    assert ids.index(second) < ids.index(first)

    ask(server, shared_desk, first, "b", "And in Seattle?")
    listed = sessions(server, shared_desk)
    assert [s["thread_id"] for s in listed][0] == first
    mine = listed[0]
    assert mine["turns"] == 2 and mine["first_question"] == "Which Starbucks ads ran in Boston?"
    assert mine["started_at"] and mine["updated_at"] >= mine["started_at"]


def test_a_conversation_with_nothing_asked_is_not_a_session(server, shared_desk):
    empty = new_thread(server, shared_desk)
    assert empty not in [s["thread_id"] for s in sessions(server, shared_desk)]


def test_a_session_of_another_workspace_is_not_listed(server, shared_desk):
    mine = new_thread(server, shared_desk)
    ask(server, shared_desk, mine, "a", "Which Starbucks ads ran in Boston?")
    service = shared_desk.service()
    other = service.create_thread("someone-else")
    service.ask(Context(thread_id=other, workspace="someone-else"),
                AskInput(client_request_id="a", message="Which ads ran?"))
    ids = [s["thread_id"] for s in sessions(server, shared_desk)]
    assert mine in ids and other not in ids


def test_the_same_request_key_with_another_question_is_a_conflict(server, shared_desk):
    thread = new_thread(server, shared_desk)
    ask(server, shared_desk, thread, "k", "Which Starbucks ads ran in Boston?")
    assert ask(server, shared_desk, thread, "k", "Which Starbucks ads ran in Seattle?")[0] == 409


@pytest.mark.parametrize("body, status", [
    ({"client_request_id": "x", "message": "hi", "tenant": "other"}, 400),
    ({"message": "no request id"}, 400),
    ({"client_request_id": "x", "message": "y" * 3000}, 400),
])
def test_a_body_that_is_not_a_turn_is_refused(server, shared_desk, body, status):
    thread = new_thread(server, shared_desk)
    assert call(server, shared_desk, "POST", f"/api/v1/threads/{thread}/turns", body)[0] == status


def test_a_body_nested_too_deeply_is_refused_not_dropped(server, shared_desk):
    thread = new_thread(server, shared_desk)
    deep = '{"a":' * 3000 + "1" + "}" * 3000
    assert call(server, shared_desk, "POST", f"/api/v1/threads/{thread}/turns", deep)[0] == 400


def test_the_old_planning_route_needs_live_mode_or_a_dry_run(dataset_dir, tmp_path):
    desk = serve_ui().Desk(dataset_dir, tmp_path)  # neither: it would call the model
    running = serve_ui().make_server(desk, "<!DOCTYPE html>", port=0)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    try:
        status, body = call(running, desk, "POST", "/api/ask", {"case_id": "case_01"})
    finally:
        running.shutdown()
        running.server_close()
    assert status == 403 and "not enabled" in body["error"]


def test_an_unknown_thread_is_not_found(server, shared_desk):
    assert call(server, shared_desk, "GET", "/api/v1/threads/nothing-here")[0] == 404
    assert ask(server, shared_desk, "nothing-here", "a", "hello")[0] == 404


def test_live_mode_is_refused_unless_the_server_allows_it(server, shared_desk):
    thread = new_thread(server, shared_desk)
    status, body = ask(server, shared_desk, thread, "live", "What should I book?", mode="live")
    assert status == 403 and "not enabled" in body["error"]


@pytest.mark.parametrize("path", ["/api/v1/explore", "/api/v1/requests", "/api/v1/threads"])
def test_reading_needs_the_token_and_this_host(server, shared_desk, path):
    assert call(server, shared_desk, "GET", path, headers={})[0] == 403
    assert call(server, shared_desk, "GET", path, host="evil.example:80")[0] == 403
    status, body = call(server, shared_desk, "GET", path)
    assert status == 200 and body


def test_writing_needs_the_token(server, shared_desk):
    assert call(server, shared_desk, "POST", "/api/v1/threads", {}, headers={"Content-Type": "application/json"})[0] == 403


def test_the_page_is_told_which_modes_it_has(server, shared_desk):
    _, page = call(server, shared_desk, "GET", "/", headers={})
    live = json.loads(page.split('id="live">', 1)[1].split("</script>", 1)[0])
    assert live["modes"] == ["offline"] and live["token"] == shared_desk.token


def test_without_an_earlier_run_the_desk_still_starts_with_ask_alone(shared_desk, tmp_path):
    """A clean checkout has no output.csv: there is nothing to review, and questions can still be asked."""
    built = serve_ui().built_page([], tmp_path / "output.csv", tmp_path / "page.html")
    assert '<script type="application/json" id="data">{}</script>' in built
    assert 'id="live"' in serve_ui().live_page(built, shared_desk)
