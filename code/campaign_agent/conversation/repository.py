"""Threads and turns in a local SQLite file, outside the dataset. A turn is written once and never changed, so an
earlier answer stays what it was. One connection per call and one short transaction each."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
SCHEMA = """
CREATE TABLE IF NOT EXISTS threads (
    thread_id TEXT PRIMARY KEY, workspace TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS turns (
    turn_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES threads, workspace TEXT NOT NULL,
    parent_turn_id TEXT, client_request_id TEXT NOT NULL, payload_hash TEXT NOT NULL, request_json TEXT NOT NULL,
    result_json TEXT NOT NULL, campaign_id TEXT, scenario_id TEXT, regions_json TEXT, ad_ids_json TEXT,
    patch_json TEXT, state_json TEXT NOT NULL, choices_json TEXT NOT NULL, data_version TEXT NOT NULL,
    mode TEXT NOT NULL, usage_json TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE (thread_id, client_request_id));
CREATE TABLE IF NOT EXISTS feedback (
    turn_id TEXT PRIMARY KEY REFERENCES turns, thread_id TEXT NOT NULL, workspace TEXT NOT NULL,
    rating TEXT NOT NULL, updated_at TEXT NOT NULL);
"""


class SchemaError(Exception):
    """The file was written by another version of this program."""


@dataclass(frozen=True)
class TurnRecord:
    turn_id: str
    thread_id: str
    workspace: str
    parent_turn_id: str | None
    client_request_id: str
    payload_hash: str
    request_json: str
    result_json: str
    state: dict  # what was settled: campaign, scenario, regions, ad_ids, patch, pending question
    choices: dict  # choice ID -> what it stands for; never sent to the client
    data_version: str
    mode: str
    usage: dict


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class SqliteRepository:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection, connection:
            found = connection.execute("PRAGMA user_version").fetchone()[0]
            if found not in (0, SCHEMA_VERSION):
                raise SchemaError(f"the conversation file has schema {found}, this program reads {SCHEMA_VERSION}")
            connection.executescript(SCHEMA)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")  # readers are not held up by a turn being saved

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        return closing(connection)

    def _rows(self, query: str, args: tuple) -> list:
        with self._connect() as connection:
            return connection.execute(query, args).fetchall()

    def create_thread(self, thread_id: str, workspace: str) -> None:
        with self._connect() as connection, connection:
            connection.execute("INSERT INTO threads VALUES (?, ?, ?)", (thread_id, workspace, _now()))

    def thread_workspace(self, thread_id: str) -> str | None:
        rows = self._rows("SELECT workspace FROM threads WHERE thread_id = ?", (thread_id,))
        return rows[0]["workspace"] if rows else None

    def save_turn(self, turn: TurnRecord) -> bool:
        """False when the request key of this thread already has its turn: the first one stands."""
        state = turn.state
        values = {
            "turn_id": turn.turn_id, "thread_id": turn.thread_id, "workspace": turn.workspace,
            "parent_turn_id": turn.parent_turn_id, "client_request_id": turn.client_request_id,
            "payload_hash": turn.payload_hash, "request_json": turn.request_json, "result_json": turn.result_json,
            "campaign_id": state.get("campaign_id"), "scenario_id": state.get("scenario_id"),
            "regions_json": _json(state.get("regions") or []), "ad_ids_json": _json(state.get("ad_ids") or []),
            "patch_json": _json(state.get("patch") or {}), "state_json": _json(state),
            "choices_json": _json(turn.choices), "data_version": turn.data_version, "mode": turn.mode,
            "usage_json": _json(turn.usage), "created_at": _now(),
        }
        columns, marks = ", ".join(values), ", ".join("?" for _ in values)
        with self._connect() as connection, connection:
            added = connection.execute(f"INSERT OR IGNORE INTO turns ({columns}) VALUES ({marks})",
                                       tuple(values.values()))
            return added.rowcount == 1

    def turn(self, workspace: str, thread_id: str, turn_id: str) -> TurnRecord | None:
        rows = self._rows("SELECT * FROM turns WHERE workspace = ? AND thread_id = ? AND turn_id = ?",
                          (workspace, thread_id, turn_id))
        return _record(rows[0]) if rows else None

    def by_request(self, thread_id: str, client_request_id: str) -> TurnRecord | None:
        rows = self._rows("SELECT * FROM turns WHERE thread_id = ? AND client_request_id = ?",
                          (thread_id, client_request_id))
        return _record(rows[0]) if rows else None

    def rate(self, workspace: str, thread_id: str, turn_id: str, rating: str | None) -> None:
        """The user's thumb on an answer, kept apart from the turn, which is never changed. None takes it back."""
        with self._connect() as connection, connection:
            if rating is None:
                connection.execute("DELETE FROM feedback WHERE turn_id = ?", (turn_id,))
            else:
                connection.execute("INSERT OR REPLACE INTO feedback VALUES (?, ?, ?, ?, ?)",
                                   (turn_id, thread_id, workspace, rating, _now()))

    def ratings(self, workspace: str, thread_id: str) -> dict[str, str]:
        rows = self._rows("SELECT turn_id, rating FROM feedback WHERE workspace = ? AND thread_id = ?",
                          (workspace, thread_id))
        return {row["turn_id"]: row["rating"] for row in rows}

    def spent_today(self, workspace: str) -> float:
        """What the turns saved today (UTC) cost; a turn of unknown cost counts as nothing."""
        rows = self._rows("SELECT usage_json FROM turns WHERE workspace = ? AND created_at >= ?",
                          (workspace, _now()[:10]))
        return sum(json.loads(row["usage_json"]).get("cost_usd") or 0 for row in rows)

    def turns(self, workspace: str, thread_id: str) -> list[TurnRecord]:
        rows = self._rows("SELECT * FROM turns WHERE workspace = ? AND thread_id = ? ORDER BY rowid",
                          (workspace, thread_id))
        return [_record(row) for row in rows]

    def sessions(self, workspace: str) -> list[dict]:
        """Every conversation that has a turn, the one last asked in first."""
        rows = self._rows(
            "SELECT t.thread_id, t.created_at AS started_at, MAX(u.created_at) AS updated_at, COUNT(*) AS turns, "
            "(SELECT result_json FROM turns f WHERE f.thread_id = t.thread_id ORDER BY f.rowid LIMIT 1) AS first_result "
            "FROM threads t JOIN turns u ON u.thread_id = t.thread_id WHERE t.workspace = ? "
            "GROUP BY t.thread_id ORDER BY MAX(u.rowid) DESC", (workspace,))
        return [{"thread_id": row["thread_id"], "started_at": row["started_at"], "updated_at": row["updated_at"],
                 "turns": row["turns"], "first_question": json.loads(row["first_result"]).get("question", "")}
                for row in rows]


def _record(row) -> TurnRecord:
    return TurnRecord(
        turn_id=row["turn_id"], thread_id=row["thread_id"], workspace=row["workspace"],
        parent_turn_id=row["parent_turn_id"], client_request_id=row["client_request_id"],
        payload_hash=row["payload_hash"], request_json=row["request_json"], result_json=row["result_json"],
        state=json.loads(row["state_json"]), choices=json.loads(row["choices_json"]),
        data_version=row["data_version"], mode=row["mode"], usage=json.loads(row["usage_json"]),
    )
