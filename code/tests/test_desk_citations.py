"""Every record a conversational answer names, or lists as a source, is among its citations.

Two rows of the batch run (case_133, case_573) name a delivery in the rationale without citing it. Those rows are
archived output and stay as they are; this holds the conversational answers to the rule they broke.
"""
from __future__ import annotations

import re

import pytest

from campaign_agent.application.contracts import AskInput, Context

RECORD = re.compile(r"\b(?:delivery|outcome-report|secondary-report|ad-limit|ab-test|video-segment)_\d+\b")


@pytest.fixture
def service(store, tmp_path):
    from campaign_agent.application.readings import TraceReadings
    from campaign_agent.application.service import DeskService
    from campaign_agent.conversation.repository import SqliteRepository

    return DeskService(store, SqliteRepository(tmp_path / "desk.sqlite"), data_version="test",
                       readings=TraceReadings.default())


def _written(value, key: str = ""):
    """Every string an answer shows, leaving out the citations themselves."""
    if isinstance(value, dict):
        for name, item in value.items():
            if name != "citations":
                yield from _written(item, name)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _written(item, key)
    elif isinstance(value, str):
        yield key, value


@pytest.mark.parametrize("scenario", ["case_01", "case_61", "case_133", "case_452", "case_573", "case_638"])
def test_a_booking_cites_every_record_it_names(service, scenario):
    thread = service.create_thread()
    turn = service.ask(Context(thread_id=thread), AskInput(client_request_id="r0", scenario_id=scenario))
    assert turn.status == "answered" and turn.plan is not None, turn.message

    shown = list(_written(turn.model_dump(mode="json")))
    cited = {c.id for c in turn.citations}
    named = {found for key, text in shown if key != "sources" for found in RECORD.findall(text)}
    listed = {text for key, text in shown if key == "sources"}
    assert named <= cited, f"named but not cited: {sorted(named - cited)}"
    assert listed <= cited, f"listed as a source but not cited: {sorted(listed - cited)}"
