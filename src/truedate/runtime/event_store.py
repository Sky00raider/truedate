"""Append-only SQLite (WAL) event store. UNIQUE(stream, seq).

Owner: Subhash | PRD: 11.1

One SQLite file holds the whole durable state of an agent:
- `events`  append-only log. `seq` is a global, gap-free, increasing position
            (so UNIQUE(stream, seq) holds trivially and one cursor reads everything).
- `blobs`   content-addressed raw bodies (vendor mail text, attachments). Events only
            carry a `body_ref`, so raw vendor text never travels with an event (PRD 12).
- `idem`    UNIQUE(idempotency_key) -> action_id. Written in the SAME transaction as the
            ActionProposed event, so "decided to send X" is recorded exactly once (PRD 11.2).

Crash model: every public write is one SQLite transaction. A kill (exception or kill -9)
inside a transaction rolls it back; a kill after commit loses nothing. `kill_hook` is a
test/chaos seam called right AFTER each commit, so chaos runs can kill the agent at
every commit boundary.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator, Optional

from truedate.contracts import Event, EventType, LLMUsage

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id     TEXT NOT NULL UNIQUE,
    stream       TEXT NOT NULL,
    type         TEXT NOT NULL,
    sim_time     TEXT NOT NULL,
    wall_time    TEXT NOT NULL,
    payload      TEXT NOT NULL,
    causation_id TEXT,
    llm          TEXT,
    UNIQUE(stream, seq)
);
CREATE INDEX IF NOT EXISTS events_stream ON events(stream, seq);
CREATE INDEX IF NOT EXISTS events_type ON events(type, seq);
CREATE TABLE IF NOT EXISTS blobs (
    ref  TEXT PRIMARY KEY,
    data BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS idem (
    key       TEXT PRIMARY KEY,
    action_id TEXT NOT NULL,
    seq       INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
"""


def _row_to_event(r: sqlite3.Row) -> Event:
    return Event(
        event_id=r["event_id"], seq=r["seq"], stream=r["stream"], type=EventType(r["type"]),
        sim_time=datetime.fromisoformat(r["sim_time"]), wall_time=datetime.fromisoformat(r["wall_time"]),
        payload=json.loads(r["payload"]), causation_id=r["causation_id"],
        llm=LLMUsage.model_validate_json(r["llm"]) if r["llm"] else None,
    )


class Tx:
    """A single atomic write. Obtain via `EventStore.transaction()`."""

    def __init__(self, store: "EventStore", conn: sqlite3.Connection):
        self._store, self._c = store, conn
        self.appended: list[Event] = []

    def append(self, event: Event) -> Event:
        payload = json.dumps(event.payload, sort_keys=True, default=str)
        llm = event.llm.model_dump_json() if event.llm else None
        cur = self._c.execute(
            "INSERT OR IGNORE INTO events(event_id, stream, type, sim_time, wall_time, payload, causation_id, llm)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (event.event_id, event.stream, event.type.value, event.sim_time.isoformat(),
             event.wall_time.isoformat(), payload, event.causation_id, llm))
        if cur.rowcount == 0:  # same event_id appended twice: return the stored one (idempotent append)
            row = self._c.execute("SELECT * FROM events WHERE event_id=?", (event.event_id,)).fetchone()
            return _row_to_event(row)
        stored = event.model_copy(update={"seq": cur.lastrowid})
        self.appended.append(stored)
        return stored

    def idem_lookup(self, key: str) -> Optional[str]:
        row = self._c.execute("SELECT action_id FROM idem WHERE key=?", (key,)).fetchone()
        return row["action_id"] if row else None

    def idem_claim(self, key: str, action_id: str, seq: int) -> None:
        self._c.execute("INSERT INTO idem(key, action_id, seq) VALUES (?,?,?)", (key, action_id, seq))

    def put_blob(self, data: bytes | str) -> str:
        return self._store._put_blob(self._c, data)


class EventStore:
    def __init__(self, path: str | Path, kill_hook: Optional[Callable[[list[Event]], None]] = None):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(_SCHEMA)
        self.kill_hook = kill_hook
        self._listeners: list[Callable[[Event], None]] = []

    # ---- writes --------------------------------------------------------------
    @contextmanager
    def transaction(self) -> Iterator[Tx]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            tx = Tx(self, self._conn)
            try:
                yield tx
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")
        for ev in tx.appended:
            for fn in list(self._listeners):
                fn(ev)
        if self.kill_hook and tx.appended:
            self.kill_hook(tx.appended)

    def append(self, event: Event) -> Event:
        with self.transaction() as tx:
            return tx.append(event)

    def append_many(self, events: list[Event]) -> list[Event]:
        with self.transaction() as tx:
            return [tx.append(e) for e in events]

    # ---- reads ---------------------------------------------------------------
    def read_stream(self, stream: str, after_seq: int = 0) -> list[Event]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events WHERE stream=? AND seq>? ORDER BY seq", (stream, after_seq)).fetchall()
        return [_row_to_event(r) for r in rows]

    def read_all(self, after_seq: int = 0, limit: Optional[int] = None) -> list[Event]:
        q = "SELECT * FROM events WHERE seq>? ORDER BY seq" + (" LIMIT ?" if limit else "")
        args = (after_seq, limit) if limit else (after_seq,)
        with self._lock:
            rows = self._conn.execute(q, args).fetchall()
        return [_row_to_event(r) for r in rows]

    def last_seq(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COALESCE(MAX(seq), 0) AS s FROM events").fetchone()
        return int(row["s"])

    def count(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) AS n FROM events").fetchone()["n"])

    def idem_lookup(self, key: str) -> Optional[str]:
        with self._lock:
            row = self._conn.execute("SELECT action_id FROM idem WHERE key=?", (key,)).fetchone()
        return row["action_id"] if row else None

    def idem_keys(self) -> dict[str, str]:
        with self._lock:
            return {r["key"]: r["action_id"] for r in self._conn.execute("SELECT key, action_id FROM idem")}

    # ---- blobs ---------------------------------------------------------------
    def _put_blob(self, conn: sqlite3.Connection, data: bytes | str) -> str:
        raw = data.encode() if isinstance(data, str) else data
        ref = "blob:" + hashlib.sha256(raw).hexdigest()
        conn.execute("INSERT OR IGNORE INTO blobs(ref, data) VALUES (?,?)", (ref, raw))
        return ref

    def put_blob(self, data: bytes | str) -> str:
        with self._lock:
            return self._put_blob(self._conn, data)

    def get_blob(self, ref: str) -> Optional[bytes]:
        with self._lock:
            row = self._conn.execute("SELECT data FROM blobs WHERE ref=?", (ref,)).fetchone()
        return bytes(row["data"]) if row else None

    # ---- live feed (SSE, projector) ------------------------------------------
    def subscribe(self, fn: Callable[[Event], None]) -> Callable[[], None]:
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn) if fn in self._listeners else None

    def close(self) -> None:
        with self._lock:
            self._conn.close()
