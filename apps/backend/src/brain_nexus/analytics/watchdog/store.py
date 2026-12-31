"""Watchdog state store: its own SQLite file, separate from the primary PostgreSQL failure domain.

The ``events`` journal and ``heartbeats`` are append-only (triggers refuse UPDATE/DELETE). Every
mutating operation runs in one ``BEGIN IMMEDIATE`` transaction, so the daemon and the operator CLI
(ack/reset) can safely share the file.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS services (
  service_id TEXT PRIMARY KEY, scope TEXT NOT NULL, target TEXT NOT NULL, cadence_s INTEGER NOT NULL,
  grace_s INTEGER NOT NULL, start_time_ms INTEGER NOT NULL, owner_role TEXT NOT NULL, severity TEXT NOT NULL,
  escalation TEXT NOT NULL, ack_timeout_s INTEGER NOT NULL, definition_sha256 TEXT NOT NULL,
  registered_at_ms INTEGER NOT NULL, registered_by TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS heartbeats (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, service_id TEXT NOT NULL REFERENCES services(service_id),
  at_ms INTEGER NOT NULL, source TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS heartbeats_service ON heartbeats(service_id, at_ms);
CREATE TABLE IF NOT EXISTS incidents (
  incident_id TEXT PRIMARY KEY, dedup_key TEXT NOT NULL, service_id TEXT NOT NULL, scope TEXT NOT NULL,
  kind TEXT NOT NULL, severity TEXT NOT NULL, owner_role TEXT NOT NULL, eta TEXT NOT NULL DEFAULT 'PENDING',
  status TEXT NOT NULL CHECK (status IN ('OPEN','ACKED','RESOLVED')), opened_at_ms INTEGER NOT NULL,
  acked_at_ms INTEGER, acked_by TEXT, escalation_level INTEGER NOT NULL DEFAULT 0, last_escalated_at_ms INTEGER,
  service_recovered_at_ms INTEGER, resolved_at_ms INTEGER, resolved_by TEXT, resolution_reason TEXT,
  suppressed_count INTEGER NOT NULL DEFAULT 0, synthetic INTEGER NOT NULL DEFAULT 1);
CREATE UNIQUE INDEX IF NOT EXISTS incidents_one_active ON incidents(dedup_key) WHERE status != 'RESOLVED';
CREATE TABLE IF NOT EXISTS freezes (
  freeze_id TEXT PRIMARY KEY, scope TEXT NOT NULL, incident_id TEXT NOT NULL REFERENCES incidents(incident_id),
  actions TEXT NOT NULL, frozen_at_ms INTEGER NOT NULL, released_at_ms INTEGER, released_by TEXT,
  release_reason TEXT);
CREATE TABLE IF NOT EXISTS notifications (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, incident_id TEXT, sink TEXT NOT NULL, event TEXT NOT NULL,
  target_role TEXT, at_ms INTEGER NOT NULL, receipt TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS deliveries (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, notification_seq INTEGER REFERENCES notifications(seq), sink TEXT NOT NULL,
  at_ms INTEGER NOT NULL, result TEXT NOT NULL CHECK (result IN ('delivered','failed','not_sent')), code TEXT NOT NULL,
  receipt TEXT, stand_in INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS deliveries_notification ON deliveries(notification_seq);
CREATE TRIGGER IF NOT EXISTS deliveries_no_update BEFORE UPDATE ON deliveries
  BEGIN SELECT RAISE(ABORT, 'deliveries are append-only'); END;
CREATE TRIGGER IF NOT EXISTS deliveries_no_delete BEFORE DELETE ON deliveries
  BEGIN SELECT RAISE(ABORT, 'deliveries are append-only'); END;
CREATE TABLE IF NOT EXISTS events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
  BEGIN SELECT RAISE(ABORT, 'events journal is append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
  BEGIN SELECT RAISE(ABORT, 'events journal is append-only'); END;
CREATE TRIGGER IF NOT EXISTS heartbeats_no_update BEFORE UPDATE ON heartbeats
  BEGIN SELECT RAISE(ABORT, 'heartbeats are append-only'); END;
CREATE TRIGGER IF NOT EXISTS heartbeats_no_delete BEFORE DELETE ON heartbeats
  BEGIN SELECT RAISE(ABORT, 'heartbeats are append-only'); END;
"""


class WatchdogStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._mem: sqlite3.Connection | None = None
        conn = self._connect()
        conn.executescript(SCHEMA)  # idempotent (IF NOT EXISTS); executescript manages its own commit
        if self.path == ":memory:":
            self._mem = conn  # one shared connection, or the in-memory database would vanish
        else:
            conn.close()

    def _connect(self) -> sqlite3.Connection:
        if self._mem is not None:
            return self._mem
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        if self.path != ":memory:":
            conn.execute("PRAGMA journal_mode=WAL")
        return conn

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            if self._mem is None:
                conn.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
        finally:
            if self._mem is None:
                conn.close()

    # ---- helpers --------------------------------------------------------------------------------
    @staticmethod
    def journal(conn: sqlite3.Connection, at_ms: int, kind: str, payload: dict[str, Any]) -> None:
        conn.execute("INSERT INTO events (at_ms, kind, payload) VALUES (?, ?, ?)",
                     (at_ms, kind, json.dumps(payload, sort_keys=True)))

    def events(self, kind: str | None = None) -> list[dict[str, Any]]:
        with self.read() as c:
            q, args = "SELECT seq, at_ms, kind, payload FROM events", ()
            if kind:
                q, args = q + " WHERE kind=?", (kind,)
            rows = c.execute(q + " ORDER BY seq", args).fetchall()
        return [{"seq": r["seq"], "at_ms": r["at_ms"], "kind": r["kind"], "payload": json.loads(r["payload"])}
                for r in rows]

    def rows(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        with self.read() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]
