"""/sandbox/v1/watchdog: read-only view of the independent T22 watchdog's state (PROTOTYPE, sandbox).

The watchdog is a separate process with its own SQLite state file (``./dev.sh watchdog``; it imports no
backend code and keeps running when the API is down). The API only *reads* that file:

* The path comes only from the environment (``BN_WATCHDOG_STATE``, the same variable W24 uses), read per
  request; no request parameter can name a file.
* The file must be a regular file within ``MAX_STATE_BYTES`` and carry the SQLite header; it is opened with
  ``mode=ro`` and ``PRAGMA query_only`` (SQLite may still touch the WAL ``-shm`` index for locking; the
  state itself is never written). Every query is bounded (``MAX_ROWS``).
* Only an allowlisted subset is returned: service ids, scopes, cadences, heartbeat times, open incident and
  freeze summaries. Never the probe targets (hosts/ports), named humans (``acked_by``/``resolved_by``),
  reasons, notification receipts, paths, PIDs, environment or tokens. Values that fail the allowlist
  patterns make the whole answer ``INVALID`` instead of being passed through.
* ``status`` is honest: ``MISSING`` (not configured / no file), ``INVALID`` (unreadable, oversized, not a
  watchdog state, malformed values, a future timestamp, no registered services), ``STALE`` (the newest
  entry the watchdog itself wrote is older than the longest registered cadence + grace, i.e. older than
  the watchdog's own detection window) or ``OK``. Staleness is measured from timestamps inside the file,
  never the file's mtime.
* Authenticated internal principals only; a client principal is refused (``principal(client_ok=False)``).
  The API never writes, signals, restarts or reconfigures the watchdog; ack/reset stay CLI-only.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Header

from brain_nexus.core.contracts import format_utc
from brain_nexus.sandbox.models import ResponseModel
from brain_nexus.sandbox.service import SandboxService, platform_only

WATCHDOG_ENV = "BN_WATCHDOG_STATE"
MAX_STATE_BYTES = 2 * 1024 * 1024 * 1024  # the journal only grows, by up to 1 MB a day; every query below goes through an index or a short table
MAX_ROWS = 100
FUTURE_TOLERANCE_MS = 60_000
SQLITE_MAGIC = b"SQLite format 3\x00"
FROZEN_ACTIONS = frozenset({"publish", "schedule", "approval_decision"})  # analytics.watchdog.freeze
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,119}$")
KIND_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
SEV_RE = re.compile(r"^SEV[0-9]$")
NOTE = ("Read-only view of the independent watchdog's own state file (monitoring only, no automatic restart). "
        "Ack and reset are CLI-only actions by a named human; the API never writes, signals or restarts the "
        "watchdog.")


class WatchdogServiceOut(ResponseModel):
    service_id: str
    scope: str
    cadence_s: int
    grace_s: int
    state: str
    last_heartbeat_at: str | None


class WatchdogIncidentOut(ResponseModel):
    incident_id: str
    service_id: str
    scope: str
    kind: str
    severity: str
    status: Literal["OPEN", "ACKED"]
    escalation_level: int
    acknowledged: bool
    service_recovered: bool
    opened_at: str


class WatchdogFreezeOut(ResponseModel):
    scope: str
    incident_id: str
    actions: list[str]
    frozen_at: str


class WatchdogStateOut(ResponseModel):
    status: Literal["OK", "MISSING", "STALE", "INVALID"]
    reason: str
    checked_at: str
    last_activity_at: str | None = None
    age_s: float | None = None
    stale_after_s: int | None = None
    services: list[WatchdogServiceOut] = []
    open_incidents: list[WatchdogIncidentOut] = []
    active_freezes: list[WatchdogFreezeOut] = []
    frozen: bool | None = None
    truncated: bool = False
    monitoring_only: Literal[True] = True
    auto_restart: Literal[False] = False
    read_only: Literal[True] = True
    note: str = NOTE
    synthetic: Literal[True] = True


class _Invalid(ValueError):
    pass


def _iso(ms: int) -> str:
    return format_utc(datetime.fromtimestamp(ms / 1000, tz=timezone.utc))


def _id(v: Any, what: str) -> str:
    if not isinstance(v, str) or not ID_RE.fullmatch(v):
        raise _Invalid(f"malformed {what}")
    return v


def _int(v: Any, what: str, lo: int = 0) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v < lo:
        raise _Invalid(f"malformed {what}")
    return v


def _ms(v: Any, what: str) -> int:
    return _int(v, what, 1)


def _base(status: str, reason: str, now_ms: int) -> dict[str, Any]:
    return {"status": status, "reason": reason, "checked_at": _iso(now_ms), "last_activity_at": None,
            "age_s": None, "stale_after_s": None, "services": [], "open_incidents": [], "active_freezes": [],
            "frozen": None, "truncated": False, "monitoring_only": True, "auto_restart": False, "read_only": True,
            "note": NOTE, "synthetic": True}


def _open(path: Path) -> sqlite3.Connection:
    """Read only. A server mounts the folder read only; there SQLite cannot make its lock files. Then, and only while no
    unfinished journal lies beside the file, the file itself is the whole state and is read as it is."""
    uri = path.resolve().as_uri()
    conn = sqlite3.connect(uri + "?mode=ro", uri=True, timeout=2)
    try:
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlite3.OperationalError:
        conn.close()
        if Path(f"{path}-wal").exists():
            raise
        conn = sqlite3.connect(uri + "?mode=ro&immutable=1", uri=True, timeout=2)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def read_last_challenge(path: str | None) -> tuple[bool, dict[str, Any] | None]:
    """(could it be read, the newest weekly challenge). ``None``: this watchdog was never put to the test."""
    if not path or not Path(path).is_file():
        return False, None
    try:
        conn = _open(Path(path))
        try:
            r = conn.execute("SELECT at_ms, kind, payload FROM events WHERE kind IN ('challenge.passed', 'challenge.failed')"
                             " ORDER BY seq DESC LIMIT 1").fetchone()
        finally:
            conn.close()
        if r is None:
            return True, None
        steps = json.loads(r["payload"])["steps"]
        return True, {"at": datetime.fromtimestamp(_ms(r["at_ms"], "challenge time") / 1000, tz=timezone.utc), "passed": r["kind"] == "challenge.passed",
                      "failed_steps": [_id(s["step"], "step") for s in steps if s["ok"] is not True][:20]}
    except (sqlite3.Error, ValueError, KeyError, TypeError):  # _Invalid is a ValueError
        return False, None


def read_alerts(path: str | None) -> dict[str, Any] | None:
    """Mission 48 (B-21): whom the watchdog can tell, and the receivers whose last two messages did not arrive. ``None``: it cannot be read."""
    if not path or not Path(path).is_file():
        return None
    try:
        conn = _open(Path(path))
        try:
            r = conn.execute("SELECT payload FROM events WHERE kind='alerts.setup' ORDER BY seq DESC LIMIT 1").fetchone()
            tries: dict[str, list[tuple[str, str]]] = {}
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='deliveries'").fetchone():  # a watchdog from before has none
                for d in conn.execute("SELECT sink, result, code FROM deliveries ORDER BY seq DESC LIMIT 500"):
                    tries.setdefault(str(d["sink"])[:60], []).append((str(d["result"]), str(d["code"])[:60]))
        finally:
            conn.close()
        s = json.loads(r["payload"]) if r else {}
        return {"on": s.get("on") is True, "somebody": s.get("somebody") is True,
                "broken": sorted((k, v[0][1]) for k, v in tries.items() if len(v) > 1 and all(x[0] != "delivered" for x in v[:2]))}
    except (sqlite3.Error, ValueError, KeyError, TypeError, AttributeError):
        return None


def _query(path: Path) -> dict[str, list[dict[str, Any]]]:
    conn = _open(path)
    # one look into the index for each service: the heartbeats themselves are never read through
    beats = "SELECT s.service_id, (SELECT max(h.at_ms) FROM heartbeats h WHERE h.service_id = s.service_id) AS last_ms FROM services s"
    try:
        q = {
            "services": "SELECT service_id, scope, cadence_s, grace_s, start_time_ms FROM services"
                        " ORDER BY service_id LIMIT ?",
            "beats": f"SELECT service_id, last_ms FROM ({beats}) WHERE last_ms IS NOT NULL ORDER BY service_id LIMIT ?",
            "newest": f"SELECT max(m) AS m FROM (SELECT max(last_ms) AS m FROM ({beats})"
                      " UNION ALL SELECT max(at_ms) FROM events) LIMIT ?",
            "incidents": "SELECT incident_id, service_id, scope, kind, severity, status, escalation_level,"
                         " acked_at_ms, service_recovered_at_ms, opened_at_ms FROM incidents"
                         " WHERE status != 'RESOLVED' ORDER BY opened_at_ms, incident_id LIMIT ?",
            "freezes": "SELECT scope, incident_id, actions, frozen_at_ms FROM freezes WHERE released_at_ms IS NULL"
                       " ORDER BY frozen_at_ms, freeze_id LIMIT ?",
        }
        return {k: [dict(r) for r in conn.execute(sql, (MAX_ROWS + 1,)).fetchall()] for k, sql in q.items()}
    finally:
        conn.close()


def read_watchdog_state(path: str | None, now_ms: int | None = None) -> dict[str, Any]:
    """The allowlisted, read-only watchdog state for the API. ``path`` is the operator's configured file."""
    now = int(time.time() * 1000) if now_ms is None else now_ms
    if not path:
        return _base("MISSING", f"{WATCHDOG_ENV} is not configured for the API; watchdog state unknown", now)
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        return _base("MISSING", "the configured watchdog state file does not exist or cannot be read", now)
    if not stat.S_ISREG(st.st_mode):
        return _base("INVALID", "the configured watchdog state is not a regular file", now)
    if st.st_size > MAX_STATE_BYTES:
        return _base("INVALID", f"the watchdog state exceeds the {MAX_STATE_BYTES} byte read bound", now)
    try:
        with p.open("rb") as f:
            head = f.read(len(SQLITE_MAGIC))
    except OSError:
        return _base("MISSING", "the configured watchdog state file cannot be opened", now)
    if head != SQLITE_MAGIC:
        return _base("INVALID", "the configured file is not a watchdog state (SQLite header missing)", now)
    try:
        rows = _query(p)
    except sqlite3.Error as e:
        return _base("INVALID", f"the watchdog state could not be read ({type(e).__name__})", now)
    try:
        out = _shape(rows, now)
    except _Invalid as e:
        return _base("INVALID", f"the watchdog state failed validation: {e}", now)
    return out


def _shape(rows: dict[str, list[dict[str, Any]]], now: int) -> dict[str, Any]:
    from brain_nexus.analytics.watchdog.detector import assess  # pure decision function; no I/O

    truncated = any(len(v) > MAX_ROWS for v in rows.values())
    beats = {_id(b["service_id"], "service_id"): _ms(b["last_ms"], "heartbeat time") for b in rows["beats"][:MAX_ROWS]}
    services = []
    for s in rows["services"][:MAX_ROWS]:
        svc = {"service_id": _id(s["service_id"], "service_id"), "scope": _id(s["scope"], "scope"),
               "cadence_s": _int(s["cadence_s"], "cadence_s", 1), "grace_s": _int(s["grace_s"], "grace_s"),
               "start_time_ms": _ms(s["start_time_ms"], "start time")}
        last = beats.get(svc["service_id"])
        f = assess(svc, last, now)
        services.append({"service_id": svc["service_id"], "scope": svc["scope"], "cadence_s": svc["cadence_s"],
                         "grace_s": svc["grace_s"], "state": f.kind if f else ("OK" if last else "AWAITING_FIRST"),
                         "last_heartbeat_at": _iso(last) if last else None})
    incidents = []
    for i in rows["incidents"][:MAX_ROWS]:
        if i["status"] not in ("OPEN", "ACKED"):
            raise _Invalid("malformed incident status")
        if not isinstance(i["kind"], str) or not KIND_RE.fullmatch(i["kind"]):
            raise _Invalid("malformed incident kind")
        if not isinstance(i["severity"], str) or not SEV_RE.fullmatch(i["severity"]):
            raise _Invalid("malformed incident severity")
        incidents.append({"incident_id": _id(i["incident_id"], "incident_id"),
                          "service_id": _id(i["service_id"], "service_id"), "scope": _id(i["scope"], "scope"),
                          "kind": i["kind"], "severity": i["severity"], "status": i["status"],
                          "escalation_level": _int(i["escalation_level"], "escalation_level"),
                          "acknowledged": i["acked_at_ms"] is not None,
                          "service_recovered": i["service_recovered_at_ms"] is not None,
                          "opened_at": _iso(_ms(i["opened_at_ms"], "opened time"))})
    freezes = []
    for z in rows["freezes"][:MAX_ROWS]:
        try:
            actions = json.loads(z["actions"]) if isinstance(z["actions"], str) and len(z["actions"]) <= 1024 \
                else None
        except ValueError:
            actions = None
        if not isinstance(actions, list) or not all(isinstance(a, str) and a in FROZEN_ACTIONS for a in actions):
            raise _Invalid("malformed freeze actions")
        freezes.append({"scope": _id(z["scope"], "scope"), "incident_id": _id(z["incident_id"], "incident_id"),
                        "actions": sorted(set(actions)), "frozen_at": _iso(_ms(z["frozen_at_ms"], "frozen time"))})
    newest = (rows["newest"] or [{}])[0].get("m")
    base = _base("OK", "", now)
    base.update(services=services, open_incidents=incidents, active_freezes=freezes, frozen=bool(freezes),
                truncated=truncated)
    if not services:
        base.update(status="INVALID", reason="no registered service definitions: the state shows no monitoring")
        return base
    window_s = max(s["cadence_s"] + s["grace_s"] for s in services)
    base["stale_after_s"] = window_s
    if newest is None:
        base.update(status="STALE", reason="the watchdog has recorded no heartbeat or journal entry yet")
        return base
    newest = _ms(newest, "activity time")
    if newest > now + FUTURE_TOLERANCE_MS:
        base.update(status="INVALID", reason="the newest watchdog entry is in the future (clock skew)",
                    last_activity_at=_iso(newest))
        return base
    age_s = round(max(0, now - newest) / 1000, 3)
    base.update(last_activity_at=_iso(newest), age_s=age_s)
    if age_s > window_s:
        base.update(status="STALE", reason=f"the newest watchdog entry is {age_s:.0f}s old (> {window_s}s, the "
                                           "longest registered cadence + grace): the watchdog may not be running")
    else:
        base.update(status="OK", reason="the watchdog state is current"
                    + (f"; {len(incidents)} open incident(s)" if incidents else ""))
    return base


def build_watchdog_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/watchdog")

    @r.get("/state", response_model=WatchdogStateOut)
    def state(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        platform_only(svc.principal(authorization), "the state of the servers is kept by the platform team")
        return read_watchdog_state(os.environ.get(WATCHDOG_ENV))

    return r


__all__ = ["build_watchdog_router", "read_last_challenge", "read_watchdog_state", "WATCHDOG_ENV", "MAX_STATE_BYTES", "MAX_ROWS"]
