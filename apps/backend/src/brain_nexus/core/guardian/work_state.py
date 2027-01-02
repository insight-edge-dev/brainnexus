"""Work that fails and sources that are no longer read (Mission 48, B-21; T28/T42, PROPOSED where it goes beyond RC4; sandbox, pre-T00).

Questions nobody asked before, answered from the rows the workers write:

* ``check_stuck``: which run counts as running although nothing has moved in it for longer than one step may take (``QUIET``), or than the
  whole run may take (``RUN_LIMIT``, after which Temporal ends its work and nobody goes on with it). It still holds a place of its client.

* ``check_failed``: how many runs of a client's automations and how many of its posts failed for good in the last day. One failed run is no
  alert (its own page says it); several of them together are.
* ``check_collection``: is every approved source still read as often as it was agreed. Asked only while collection is switched on
  (``BN_RESEARCH_COLLECTION=1``, or the way out of this very process). While it is off that is said ("off"), and nothing warns: nobody
  expects new knowledge then. A source is late after three of its intervals, or after the days a person entered for it.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import measure as ME

FAILED, COLLECTION, STUCK = "failed_work", "collection", "stuck_work"
SWITCH_ENV = "BN_RESEARCH_COLLECTION"
FEW, MANY = 3, 5            # failed runs of one day: a warning from here, critical from there
LATE, IN_A_ROW = 3, 3       # intervals without an answer; failures one after the other
QUIET = timedelta(minutes=90)     # one attempt of a step ends after an hour (workflows/automation/runs.py); the rest is time to start it again
RUN_LIMIT = timedelta(hours=4)    # the execution_timeout of a run there; automation_load() does not count an older one either
NETWORK = ["rss", "website_fetch", "public_api", "youtube_channel"]  # the rest a person brings in; nobody waits for it


def judge(failed: int, finished: int) -> str:
    """Pure. ``finished`` counts the failed ones too."""
    if failed >= MANY and failed * 2 > finished:
        return "critical"
    return "warning" if failed >= FEW and failed * 4 > finished else "ok"


def check_failed(db: Any, tenants: list[str], now: datetime | None = None) -> int:
    at, op = now or datetime.now(timezone.utc), operator_tenant()
    since, total, worst, n = at - timedelta(days=1), 0, "ok", 0
    for t in tenants:
        with db.scoped(t) as conn:
            failed, finished = conn.execute(text(
                "SELECT count(*) FILTER (WHERE status='failed'), count(*) FROM automation_runs WHERE tenant_id=:t AND status IN ('failed',"
                " 'succeeded') AND finished_at > :s"), {"t": t, "s": since}).one()
            posts = conn.execute(text("SELECT count(*) FROM publication_jobs WHERE tenant_id=:t AND state='FAILED_TERMINAL' AND updated_at > :s"),
                                 {"t": t, "s": since}).scalar() or 0
            found, state = [], judge(failed, finished)
            if state != "ok":
                found.append(AL.Finding(FAILED, "failed_work.runs", "failed:runs", state, f"{failed} of {finished} runs failed in the last day",
                                        "What was finished before stays. A run that failed is not started again by itself.",
                                        "Open one of the failed runs, read why it stopped, then start it again.", "/automations"))
            if posts:
                found.append(AL.Finding(FAILED, "failed_work.posts", "failed:posts", "warning", f"{posts} post(s) could not be published in the last day",
                                        "Every attempt that was allowed has been made. Nothing is sent again by itself.",
                                        "Open the post, read what the platform answered, and decide.", "/content/posts"))
            AL.settle(conn, t, FAILED, found, how="no more than a single failure in the last day")
        total, n = total + failed + posts, n + len(found)
        worst = max(worst, *(f.severity for f in found), key=lambda s: {"ok": -1, **AL.RANK}[s]) if found else worst
    with db.scoped(op) as conn:
        ME.store(conn, op, "failed_work", "all", float(total), "runs and posts", worst, "runs and posts of the last day", at)
    return n


# ---- runs without progress -------------------------------------------------------------------------------------------------------------
# A run started by an automation moves with its production; one started by a person is a production alone. What waits for a person or for a
# decision is no running work. ``started_at`` stays the first start when a stopped run goes on, so the newest movement counts.
_QUIET = (
    "SELECT * FROM (SELECT 'automation' AS kind, r.run_id::text AS id, r.brand_id, a.name, greatest(r.started_at, r.created_at, e.updated_at) AS moved"
    " FROM automation_runs r JOIN automations a ON a.automation_id = r.automation_id AND a.tenant_id = r.tenant_id LEFT JOIN brain_executions e ON"
    " e.tenant_id = r.tenant_id AND e.idempotency_key = 'production-b9c:automation:' || r.run_id::text WHERE r.tenant_id=:t AND r.status='running'"
    " UNION ALL SELECT 'production', e.execution_id::text, e.brand_id, coalesce(nullif(e.result->'state'->>'selected_topic', ''),"
    " nullif(e.objective->>'topic', ''), 'Content production'), e.updated_at FROM brain_executions e WHERE e.tenant_id=:t AND e.status='RUNNING' AND"
    " e.objective->>'kind'='production_run_b9c' AND coalesce(e.idempotency_key, '') NOT LIKE 'production-b9c:automation:%' AND"
    " coalesce(e.result->'waiting_for', 'null'::jsonb) = 'null'::jsonb) q WHERE moved < :q ORDER BY moved LIMIT 100")


def quiet_runs(conn: Any, tenant: str, now: datetime) -> list[dict[str, Any]]:
    """The caller has the client's claim."""
    return [dict(r) for r in conn.execute(text(_QUIET), {"t": tenant, "q": now - QUIET}).mappings()]


def _lasts(d: timedelta) -> str:
    m = int(d.total_seconds() // 60)
    return f"{m} minutes" if m < 120 else f"{m // 60} hours"


def check_stuck(db: Any, tenants: list[str], now: datetime | None = None) -> int:
    """One alert for each run, for its client. It ends when the run ends or moves again."""
    at, op, n, worst = now or datetime.now(timezone.utc), operator_tenant(), 0, "ok"
    for t in tenants:
        with db.scoped(t) as conn:
            found = []
            for r in quiet_runs(conn, t, at):
                over = at - r["moved"] > RUN_LIMIT
                auto = r["kind"] == "automation"
                found.append(AL.Finding(
                    STUCK, "stuck_work.run", f"stuck:{r['kind']}:{r['id']}", "critical" if over else "warning",
                    f"\"{r['name'][:120]}\" has made no progress for {_lasts(at - r['moved'])}",
                    ("It counts as running, but its time is over and nobody works on it any more." if over else "One step may take an hour. This one takes longer.")
                    + (" It uses one of the client's places meanwhile." if auto else ""),
                    "Look whether the workers run. " + ("If they do, open the run, cancel it and start it again." if auto else "If they do, it is handed to one again by itself; open it to see where it stands."),
                    f"/executions/{r['kind']}/{r['id']}", "run", r["id"], r["brand_id"]))
                worst = "critical" if over or worst == "critical" else "warning"
            AL.settle(conn, t, STUCK, found, how="the run ended or goes on")
        n += len(found)
    with db.scoped(op) as conn:
        ME.store(conn, op, STUCK, "all", float(n), "runs", worst, "runs of all clients", at)
    return n


# ---- sources ---------------------------------------------------------------------------------------------------------------------------
def collecting(environ: Mapping[str, str] | None = None) -> bool:
    from brain_nexus.sandbox.feed_reader import egress_enabled

    env = os.environ if environ is None else environ
    return (env.get(SWITCH_ENV) or "0").strip() == "1" or (environ is None and egress_enabled())


def late(r: Mapping[str, Any], now: datetime, on_since: datetime | None = None) -> str | None:
    """Pure. Why this source counts as not read, or nothing. ``moved``: it was read, tried or changed then."""
    if (r["failures"] or 0) >= IN_A_ROW:
        return f"failed {r['failures']} times in a row"
    allowed = timedelta(days=r["days"]) if r["days"] else LATE * timedelta(seconds=r["seconds"])
    if now - max(x for x in (r["last"], r["moved"], on_since) if x is not None) <= allowed:
        return None
    return "never read" if r["last"] is None else f"last read {r['last']:%d %b %H:%M} UTC"


_KNOWLEDGE = ("SELECT name, last_collected_at AS last, updated_at AS moved, coalesce(sandbox_interval_seconds, fetch_interval_minutes * 60) AS seconds, fresh_for_days AS days,"
              " consecutive_failures AS failures FROM knowledge_sources WHERE tenant_id=:t AND status='active' AND collector = ANY(:c) ORDER BY name")
_RESEARCH = ("SELECT name, last_collected_at AS last, updated_at AS moved, coalesce(sandbox_interval_seconds, coalesce(fetch_interval_minutes, 1440) * 60) AS seconds, NULL AS days,"
             " error_count AS failures FROM research_sources WHERE tenant_id=:t AND brand_id=:b AND status IN ('active', 'error') AND collector='rss' ORDER BY name")


def _finding(rows: list[dict[str, Any]], page: str, brand: str | None, now: datetime, on_since: datetime | None) -> AL.Finding | None:
    old = [(r["name"], why) for r in rows if (why := late(r, now, on_since))]
    if not old:
        return None
    return AL.Finding(COLLECTION, "collection.late", f"collection:late:{brand or '*'}", "critical" if len(old) == len(rows) and len(rows) > 1 else "warning",
                      f"{len(old)} of {len(rows)} sources are not read in time", "; ".join(f"{n[:80]}: {why}" for n, why in old[:5]) + (" and others" if len(old) > 5 else "")
                      + ". What was read before stays and gets older.", "Look whether the research worker runs, then open the source and read its last answer.", page, brand_id=brand)


def check_collection(db: Any, tenants: list[str], now: datetime | None = None, *, on: bool | None = None) -> int:
    """Knowledge shared by everybody belongs to the operator, the rest to its client."""
    at, op = now or datetime.now(timezone.utc), operator_tenant()
    on = collecting() if on is None else on
    sources = n_late = n = 0
    with db.scoped(op) as conn:
        was_off = conn.execute(text("SELECT max(measured_at) FROM guardian_measurements WHERE tenant_id=:t AND measure='collection' AND detail->>'on'='false'"), {"t": op}).scalar()
    for t in [op, *tenants]:
        with db.scoped(t) as conn:
            books = [(None, [dict(r) for r in conn.execute(text(_KNOWLEDGE), {"t": t, "c": NETWORK}).mappings()])]
            brands = [r[0] for r in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t AND status='active' ORDER BY brand_id"), {"t": t})]
        for b in brands if t != op else []:
            with db.scoped(t, b) as conn:
                books.append((b, [dict(r) for r in conn.execute(text(_RESEARCH), {"t": t, "b": b}).mappings()]))
        found = [f for b, rows in books if on and (f := _finding(rows, "/platform/sources" if t == op else "/intelligence/sources", b, at, was_off))]
        with db.scoped(t) as conn:
            AL.settle(conn, t, COLLECTION, found, how="the sources are read again" if on else "collection was switched off")
        sources += sum(len(rows) for _, rows in books)
        n_late += sum(1 for _, rows in books for r in rows if on and late(r, at, was_off))
        n += len(found)
    with db.scoped(op) as conn:
        ME.store(conn, op, "collection", "all", float(n_late) if on else None, "sources late", ("warning" if n_late else "ok") if on else "unknown", "table of sources", at, on=on,
                 text=f"of {sources} approved sources" if on else "Collection is switched off on this server.")
    return n


__all__ = ["QUIET", "RUN_LIMIT", "check_collection", "check_failed", "check_stuck", "collecting", "judge", "late", "quiet_runs"]
