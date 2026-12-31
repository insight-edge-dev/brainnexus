"""Alerts: one open alert per client and fingerprint (Mission 45, T22/T28; sandbox, pre-T00). Migration 0069.

* ``raise_alert``: new trouble opens an alert and notifies; the same trouble again only counts (no second alert, no second
  notice). A higher severity or the next level (30 days, then 15, …) is a new notice of the same alert.
* ``settle``: a check that could measure everything closes the alerts of its source it no longer finds. A check that could
  not measure never calls it, so "unknown" closes nothing.
* ``remind``: an alert nobody has seen is raised again, and a warning nobody saw three times becomes critical.

Every step is written to ``guardian_alert_events``. An alert text never carries content of a client or a secret.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.clients import row
from brain_nexus.core.guardian import SYSTEM
from brain_nexus.core.notifications import notify
from brain_nexus.core.redaction import redact

RANK = {"info": 0, "warning": 1, "critical": 2}
REMIND_AFTER = {"critical": timedelta(hours=1), "warning": timedelta(hours=24)}
ESCALATE_AT = 3  # notices of a warning nobody saw


@dataclass(frozen=True)
class Finding:
    """One trouble, as a check sees it now."""
    source: str
    kind: str
    fingerprint: str
    severity: str
    title: str
    detail: str = ""
    action: str = ""
    link: str | None = None
    subject_type: str | None = None
    subject_id: str | None = None
    brand_id: str | None = None
    level: str | None = None


def _event(conn: Connection, tenant: str, alert_id: Any, event: str, actor: str, **detail: Any) -> None:
    conn.execute(text("INSERT INTO guardian_alert_events (tenant_id, alert_id, event, detail, actor)"
                      " VALUES (:t, :a, :e, CAST(:d AS jsonb), :by)"),
                 {"t": tenant, "a": alert_id, "e": event, "by": actor[:128],
                  "d": json.dumps({k: v for k, v in detail.items() if v is not None}, default=str)})


def event(conn: Connection, tenant: str, alert_id: Any, name: str, **detail: Any) -> None:
    """One more line in the history of an alert, for what happened to its message."""
    _event(conn, tenant, alert_id, name, SYSTEM, **detail)


def _notify(conn: Connection, tenant: str, a: dict[str, Any], actor: str, note: str = "") -> None:
    n = int(a["notify_count"]) + 1
    notify(conn, tenant, f"guardian.{a['source']}", a["severity"], (note + a["title"])[:200],
           " ".join(x for x in (a["detail"], a["action"]) if x), "guardian_alert", str(a["alert_id"]), a["brand_id"],
           dedup_key=f"guardian:{a['alert_id']}:{n}")
    conn.execute(text("UPDATE guardian_alerts SET notify_count=:n, notified_at=clock_timestamp() WHERE alert_id=:a"),
                 {"n": n, "a": a["alert_id"]})
    _event(conn, tenant, a["alert_id"], "notified", actor, notice=n, severity=a["severity"])


def raise_alert(conn: Connection, tenant: str, f: Finding, actor: str = SYSTEM) -> str:
    """Open, repeat or raise the alert of this trouble. The transaction carries the claim of ``tenant``."""
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('guardian-alert:' || :t || ':' || :f))"),
                 {"t": tenant, "f": f.fingerprint})
    cur = conn.execute(text("SELECT * FROM guardian_alerts WHERE tenant_id=:t AND fingerprint=:f AND state='open'"),
                       {"t": tenant, "f": f.fingerprint}).mappings().first()
    vals = {"s": f.severity, "l": f.level, "ti": redact(f.title)[:200], "d": redact(f.detail)[:2000],
            "ac": redact(f.action)[:500], "li": f.link}
    if cur is None:
        aid = uuid.uuid4()
        conn.execute(text(
            "INSERT INTO guardian_alerts (alert_id, tenant_id, brand_id, source, kind, fingerprint, subject_type, subject_id,"
            " severity, level, title, detail, action, link) VALUES (:a, :t, :b, :so, :k, :f, :st, :si, :s, :l, :ti, :d, :ac, :li)"),
            {"a": aid, "t": tenant, "b": f.brand_id, "so": f.source, "k": f.kind, "f": f.fingerprint,
             "st": f.subject_type, "si": f.subject_id and f.subject_id[:200], **vals})
        _event(conn, tenant, aid, "opened", actor, severity=f.severity, level=f.level)
        new = True
    else:
        aid = cur["alert_id"]
        worse = RANK[f.severity] > RANK[cur["severity"]]
        # an alert that nobody saw may have been made critical by ``remind``: the check does not take that back
        kept = cur["severity"] if RANK[f.severity] < RANK[cur["severity"]] and cur["level"] == f.level else f.severity
        new = worse or (f.level is not None and f.level != cur["level"] and RANK[f.severity] >= RANK[cur["severity"]])
        conn.execute(text(
            "UPDATE guardian_alerts SET severity=:s, level=:l, title=:ti, detail=:d, action=:ac, link=:li,"
            " last_seen_at=clock_timestamp(), occurrences=occurrences+1, seen_at = CASE WHEN :new THEN NULL ELSE seen_at END,"
            " seen_by = CASE WHEN :new THEN NULL ELSE seen_by END WHERE alert_id=:a"), {**vals, "s": kept, "new": new, "a": aid})
        if new or kept != cur["severity"]:
            _event(conn, tenant, aid, "raised" if new else "lowered", actor, severity=kept, level=f.level,
                   before=cur["severity"], level_before=cur["level"])
    if new and f.severity != "info":
        _notify(conn, tenant, dict(conn.execute(text("SELECT * FROM guardian_alerts WHERE alert_id=:a"), {"a": aid}).mappings().one()),
                actor)
    return str(aid)


def resolve(conn: Connection, tenant: str, fingerprint: str, how: str, actor: str = SYSTEM) -> bool:
    r = conn.execute(text(
        "UPDATE guardian_alerts SET state='resolved', resolved_at=clock_timestamp(), resolved_by=:by, resolution=:h"
        " WHERE tenant_id=:t AND fingerprint=:f AND state='open' RETURNING alert_id"),
        {"t": tenant, "f": fingerprint, "by": actor, "h": redact(how)[:500]}).first()
    if r is not None:
        _event(conn, tenant, r[0], "resolved", actor, how=how)
    return r is not None


def settle(conn: Connection, tenant: str, source: str, found: Iterable[Finding], *, keep: Iterable[str] = (),
           how: str = "measured again: the trouble is gone") -> dict[str, int]:
    """Bring the alerts of one source in line with what a complete check found. ``keep``: fingerprints this check could not
    judge now."""
    now, opened = list(found), 0
    for f in now:
        raise_alert(conn, tenant, f)
        opened += 1
    stay = {f.fingerprint for f in now} | set(keep)
    gone = [r[0] for r in conn.execute(text("SELECT fingerprint FROM guardian_alerts WHERE tenant_id=:t AND source=:s AND"
                                            " state='open'"), {"t": tenant, "s": source}) if r[0] not in stay]
    for fp in gone:
        resolve(conn, tenant, fp, how)
    return {"open": opened, "resolved": len(gone)}


def seen(conn: Connection, tenant: str, alert_id: str, actor: str) -> dict[str, Any] | None:
    """A person saw it. The alert stays open until the trouble is gone."""
    r = conn.execute(text("UPDATE guardian_alerts SET seen_at=clock_timestamp(), seen_by=:by WHERE tenant_id=:t AND"
                          " alert_id=:a AND state='open' AND seen_at IS NULL RETURNING alert_id"),
                     {"t": tenant, "a": uuid.UUID(alert_id), "by": actor}).first()
    if r is not None:
        _event(conn, tenant, r[0], "seen", actor)
    return view_one(conn, tenant, alert_id)


def remind(conn: Connection, tenant: str, now: datetime | None = None) -> int:
    """Raise alerts nobody has seen again. A read notification counts as seen."""
    at = now or datetime.now(timezone.utc)
    n = 0
    for a in conn.execute(text(
            "SELECT a.*, (SELECT min(c.read_by) FROM client_notifications c WHERE c.tenant_id = a.tenant_id AND"
            " c.subject_type = 'guardian_alert' AND c.subject_id = a.alert_id::text AND c.read_at IS NOT NULL AND"
            " c.dedup_key = 'guardian:' || a.alert_id || ':' || a.notify_count) AS reader FROM guardian_alerts a"
            " WHERE a.tenant_id=:t AND a.state='open' AND a.seen_at IS NULL AND a.severity <> 'info'"
            " AND a.source NOT IN ('budget', 'expiry')"  # Mission 47/48: each step is said once; the page and the open alert keep saying it
            " ORDER BY a.first_seen_at LIMIT 500 FOR UPDATE OF a"), {"t": tenant}).mappings().all():
        if a["reader"]:
            seen(conn, tenant, str(a["alert_id"]), a["reader"])
            continue
        if a["notified_at"] is not None and at - a["notified_at"] < REMIND_AFTER[a["severity"]]:
            continue
        up = a["severity"] == "warning" and a["notify_count"] >= ESCALATE_AT
        if up:
            conn.execute(text("UPDATE guardian_alerts SET severity='critical' WHERE alert_id=:a"), {"a": a["alert_id"]})
            _event(conn, tenant, a["alert_id"], "raised", SYSTEM, severity="critical", before="warning",
                   why="nobody has seen the earlier notices")
        _notify(conn, tenant, {**a, "severity": "critical" if up else a["severity"]}, SYSTEM, "Not seen yet: ")
        n += 1
    return n


COLS = ("alert_id, tenant_id, brand_id, source, kind, subject_type, subject_id, severity, level, title, detail, action, link,"
        " state, first_seen_at, last_seen_at, occurrences, notified_at, notify_count, seen_at, seen_by, resolved_at,"
        " resolved_by, resolution")


def view_one(conn: Connection, tenant: str, alert_id: str) -> dict[str, Any] | None:
    r = conn.execute(text(f"SELECT {COLS} FROM guardian_alerts WHERE tenant_id=:t AND alert_id=:a"),
                     {"t": tenant, "a": uuid.UUID(alert_id)}).mappings().first()
    if r is None:
        return None
    return {**row(r), "events": [row(e) for e in conn.execute(text(
        "SELECT event, detail, actor, at FROM guardian_alert_events WHERE tenant_id=:t AND alert_id=:a ORDER BY seq LIMIT 500"),
        {"t": tenant, "a": uuid.UUID(alert_id)}).mappings()]}


def rows(conn: Connection, tenant: str, state: str, brands: set[str] | None = None, limit: int = 200) -> list[dict[str, Any]]:
    """``brands``: a member of one brand sees its alerts and those of no brand."""
    out = [row(r) for r in conn.execute(text(
        f"SELECT {COLS} FROM guardian_alerts WHERE tenant_id=:t AND (:s = 'all' OR state=:s) ORDER BY last_seen_at DESC LIMIT :l"),
        {"t": tenant, "s": state, "l": limit}).mappings()]
    return out if brands is None else [r for r in out if r["brand_id"] is None or r["brand_id"] in brands]


__all__ = ["Finding", "RANK", "event", "raise_alert", "remind", "resolve", "rows", "seen", "settle", "view_one"]
