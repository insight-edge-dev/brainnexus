"""A history is read in parts (Mission 48; PROPOSED ADR-0089): one source and one month, quarter or year is one batch with its own state.

A stopped worker loses nothing: a page is stored when it was read, and the batch goes on with the pages that are still open. Work of every client is taken
in turn (``ci_waiting``), a few batches per client at the same time, so a history of ten years never stops the daily look of somebody else.
Temporal starts the passes (``workflows.company_research``); this table is the state that people see."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, row
from brain_nexus.core.taxonomy import uuid_or_422
from brain_nexus.intelligence import rules as R
from brain_nexus.intelligence.profiles import SYSTEM, WORK_USE, Research, need_use, window

LEASE = timedelta(minutes=5)
TRIES = 5
EACH = 2                 # batches of one client at the same time
MAX_BATCHES = 50_000     # of one job: ask for a coarser part or fewer sources
JOB = ("job_id, kind, state, profile_version, started_how, window_start, window_end, max_pages, reason, created_by, changed_by, created_at, updated_at, finished_at")
SOURCE_OPEN = ("s.state = 'approved' AND EXISTS (SELECT 1 FROM knowledge_sources k WHERE k.source_id = s.knowledge_source_id AND k.status = 'active')")
NO_BUDGET = {"month": "the pages of this month are used up", "job": "the pages of this work are used up"}


def backoff(n: int) -> timedelta:
    return min(timedelta(minutes=5 * 2 ** max(0, min(n, 12) - 1)), timedelta(days=1))


def pages_used(conn: Connection, now: datetime) -> int:
    return int(conn.execute(text("SELECT coalesce(sum(requests), 0) FROM ci_usage WHERE kind='page' AND at >= :m"),
                            {"m": now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)}).scalar_one())


class Jobs(Research):
    # ---- people ------------------------------------------------------------------------------------------------------------------------
    def start(self, p: Principal, tenant: str, brand: str, kind: str, *, source_ids: list[str] | None = None, date_from: Any = None, date_to: Any = None,
              max_pages: int | None = None, idempotency_key: str | None = None) -> dict[str, Any]:
        self.writer(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            if idempotency_key and (jid := conn.execute(text("SELECT job_id FROM ci_jobs WHERE idempotency_key=:k"), {"k": idempotency_key}).scalar()):
                return {**self._view(conn, str(jid)), "duplicate": True}
            jid = self._plan(conn, tenant, brand, kind, p.actor_id, "person", source_ids=source_ids, date_from=date_from, date_to=date_to, max_pages=max_pages,
                             key=idempotency_key)
            self.audit(conn, p, tenant, brand, "work_started", jid, {"job_id": jid, "kind": kind, "sources": len(source_ids or []) or "all"})
            return self._view(conn, jid)

    def _plan(self, conn: Connection, tenant: str, brand: str, kind: str, actor: str, how: str, *, source_ids: list[str] | None = None, date_from: Any = None,
              date_to: Any = None, max_pages: int | None = None, key: str | None = None) -> str:
        pr, now = self.need_profile(conn, lock=True), self.clock()
        if pr["status"] != "active":
            raise ClientError(409, "PROFILE_PAUSED", f"the research of this company is {pr['status']}")
        st = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tenant}).scalar()
        if st in ("suspended", "archived"):
            raise ClientError(403, f"CLIENT_{st.upper()}", f"this client is {st}: nothing new is read")
        s = pr["settings"]
        need_use(s, WORK_USE[kind])
        if conn.execute(text("SELECT 1 FROM ci_jobs WHERE kind=:k AND finished_at IS NULL"), {"k": kind}).first():
            raise ClientError(409, "WORK_OPEN", "this work is open already; pause, continue or cancel it")
        lo, hi = window(pr, now)
        if date_from:
            lo = max(lo, R.at(date_from))
        if date_to:
            hi = min(hi, R.at(date_to) + timedelta(days=1))
        if hi <= lo:
            raise ClientError(422, "RANGE_EMPTY", "this part of time is outside of the range in the profile")
        ids = [uuid_or_422(x, "source_ids") for x in source_ids or []]
        found = [str(r[0]) for r in conn.execute(text(f"SELECT s.source_id FROM ci_sources s WHERE {SOURCE_OPEN}" + (" AND s.source_id = ANY(CAST(:i AS uuid[]))" if ids else "")
                                                      + " ORDER BY s.relevance DESC, s.source_id"), {"i": ids}).all()]
        if not found or (ids and len(found) != len(set(ids))):
            raise ClientError(409, "NO_SOURCE", "no approved source is open for this; approve a source first")
        parts = R.windows(lo, hi, pr["part"]) if kind == "history" else [(lo, hi)]
        steps = {"history": ("list", "read", "undated"), "refresh": ("list", "read", "undated", "recheck"), "discovery": ("list",), "reread": ("recheck",)}[kind]
        if len(found) * (len(parts) + 2) > MAX_BATCHES:
            raise ClientError(422, "TOO_MANY_PARTS", "that are too many parts at once; choose quarters or years, or fewer sources")
        jid = str(conn.execute(text(
            "INSERT INTO ci_jobs (tenant_id, brand_id, kind, profile_version, started_how, window_start, window_end, max_pages, idempotency_key, created_by)"
            " VALUES (:t, :b, :k, :v, :h, :lo, :hi, :mp, :key, :a) RETURNING job_id"),
            {"t": tenant, "b": brand, "k": kind, "v": pr["version"], "h": how, "lo": lo, "hi": hi, "mp": max_pages or s.pages_history, "key": key, "a": actor}).scalar_one())
        conn.execute(text("UPDATE ci_documents SET state='found', state_why=NULL WHERE source_id = ANY(CAST(:i AS uuid[])) AND (state='failed' OR (state='outside'"
                          " AND published_at >= :lo AND published_at < :hi))"), {"i": found, "lo": lo, "hi": hi})
        for step in steps:
            for a, b in (parts if step == "read" else [(lo, hi)]):
                conn.execute(text("INSERT INTO ci_batches (tenant_id, brand_id, job_id, source_id, step, window_start, window_end) SELECT :t, :b, CAST(:j AS uuid), x, :s, :lo, :hi"
                                  " FROM unnest(CAST(:i AS uuid[])) x"), {"t": tenant, "b": brand, "j": jid, "s": step, "lo": a, "hi": b, "i": found})
        return jid

    def change(self, p: Principal, tenant: str, brand: str, job_id: str, action: str, reason: str) -> dict[str, Any]:
        """Pause, go on, cancel. A page that is being read is finished; the next one is not begun."""
        self.writer(p, tenant, brand)
        jid = uuid_or_422(job_id, "job_id")
        with self.scope(tenant, brand) as conn:
            r = conn.execute(text("SELECT state, kind FROM ci_jobs WHERE job_id=:j FOR UPDATE"), {"j": jid}).first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "this work does not exist")
            cur = r[0]
            if action == "go_on":
                need_use(self.need_profile(conn)["settings"], WORK_USE[r[1]])
            if cur not in {"pause": ("running", "budget"), "go_on": ("paused", "budget"), "cancel": ("running", "paused", "budget")}[action]:
                raise ClientError(409, "INVALID_STATE", f"this work is {cur}")
            new = {"pause": "paused", "go_on": "running", "cancel": "cancelled"}[action]
            conn.execute(text("UPDATE ci_jobs SET state=CAST(:n AS text), reason=:r, changed_by=:a, updated_at=now(), finished_at=CASE WHEN CAST(:n AS text)='cancelled' THEN now() END"
                              " WHERE job_id=:j"), {"n": new, "r": reason[:300], "a": p.actor_id, "j": jid})
            if new == "cancelled":
                conn.execute(text("UPDATE ci_batches SET state='cancelled', lease_until=NULL, finished_at=now() WHERE job_id=:j AND state IN ('waiting', 'running')"), {"j": jid})
            self.audit(conn, p, tenant, brand, "work_changed", jid, {"job_id": jid, "from": cur, "to": new, "reason": reason})
            return self._view(conn, jid)

    def retry(self, p: Principal, tenant: str, brand: str, job_id: str) -> dict[str, Any]:
        """The parts that failed, once more. What was read stays."""
        self.writer(p, tenant, brand)
        jid = uuid_or_422(job_id, "job_id")
        with self.scope(tenant, brand) as conn:
            j = conn.execute(text("SELECT kind, state FROM ci_jobs WHERE job_id=:j FOR UPDATE"), {"j": jid}).mappings().first()
            if j is None:
                raise ClientError(404, "NOT_FOUND", "this work does not exist")
            if j["state"] == "cancelled" or (j["state"] in ("done", "failed") and conn.execute(
                    text("SELECT 1 FROM ci_jobs WHERE kind=:k AND finished_at IS NULL"), {"k": j["kind"]}).first()):
                raise ClientError(409, "INVALID_STATE", "this work cannot go on; start it again")
            need_use(self.need_profile(conn)["settings"], WORK_USE[j["kind"]])
            n = conn.execute(text("UPDATE ci_batches SET state='waiting', attempts=0, next_try_at=NULL, finished_at=NULL WHERE job_id=:j AND state='failed'"), {"j": jid}).rowcount
            if not n:
                raise ClientError(409, "NOTHING_FAILED", "no part of this work failed")
            conn.execute(text("UPDATE ci_documents d SET state='found', state_why=NULL WHERE d.state='failed' AND EXISTS (SELECT 1 FROM ci_batches b WHERE b.job_id=:j AND"
                              " b.source_id=d.source_id AND b.state='waiting')"), {"j": jid})
            conn.execute(text("UPDATE ci_sources s SET failures=0, open_again_at=NULL WHERE EXISTS (SELECT 1 FROM ci_batches b WHERE b.job_id=:j AND b.source_id=s.source_id AND"
                              " b.state='waiting')"), {"j": jid})  # a person says that the site is there again
            conn.execute(text("UPDATE ci_jobs SET state='running', finished_at=NULL, updated_at=now(), changed_by=:a WHERE job_id=:j"), {"j": jid, "a": p.actor_id})
            self.audit(conn, p, tenant, brand, "work_retried", jid, {"job_id": jid, "parts": n})
            return self._view(conn, jid)

    def listing(self, p: Principal, tenant: str, brand: str, *, limit: int = 20) -> dict[str, Any]:
        self.reader(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            ids = conn.execute(text("SELECT job_id FROM ci_jobs ORDER BY (finished_at IS NULL) DESC, created_at DESC LIMIT :n"), {"n": limit}).scalars().all()
            return {"jobs": [self._view(conn, str(i)) for i in ids], "may_change": self.may_write(p, tenant, brand)}

    def batches(self, p: Principal, tenant: str, brand: str, job_id: str, *, state: str | None = None, limit: int = 200, offset: int = 0) -> dict[str, Any]:
        self.reader(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            out = self._view(conn, uuid_or_422(job_id, "job_id"))
            rows = [row(r) for r in conn.execute(text(
                "SELECT b.batch_id, b.source_id, s.name AS source, s.host, b.step, b.window_start, b.window_end, b.state, b.attempts, b.next_try_at, b.counts, b.error_code,"
                " b.error, b.started_at, b.finished_at FROM ci_batches b JOIN ci_sources s USING (source_id) WHERE b.job_id=:j AND (CAST(:st AS text) IS NULL OR b.state=:st)"
                " ORDER BY b.window_start DESC, s.name, b.step LIMIT :n OFFSET :o"), {"j": job_id, "st": state, "n": limit, "o": offset}).mappings()]
            total = conn.execute(text("SELECT count(*) FROM ci_batches WHERE job_id=:j AND (CAST(:st AS text) IS NULL OR state=:st)"), {"j": job_id, "st": state}).scalar_one()
        return {"job": out, "batches": rows, "total": total}

    @staticmethod
    def _view(conn: Connection, jid: str) -> dict[str, Any]:
        r = conn.execute(text(f"SELECT {JOB} FROM ci_jobs WHERE job_id=:j"), {"j": jid}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "this work does not exist")
        parts = {x[0]: x[1] for x in conn.execute(text("SELECT state, count(*) FROM ci_batches WHERE job_id=:j GROUP BY 1"), {"j": jid})}
        pages = conn.execute(text("SELECT coalesce(sum(requests), 0) FROM ci_usage WHERE job_id=:j AND kind='page'"), {"j": jid}).scalar_one()
        return {**row(r), "parts": parts, "parts_total": sum(parts.values()), "pages_used": int(pages)}

    # ---- the worker ----------------------------------------------------------------------------------------------------------------------
    def due(self, limit: int = 50) -> dict[str, int]:
        """What time brings: a look that is due, a budget that is open again, work whose last part is done."""
        done = {"refresh": 0, "budget": 0, "keeping": 0, "finish": 0, "refused": 0}
        with self.db.engine.begin() as conn:
            rows = [tuple(r) for r in conn.execute(text("SELECT tenant_id, brand_id, what FROM ci_due(:n)"), {"n": limit})]
        for tenant, brand, what in rows:
            try:
                getattr(self, f"_{what}")(tenant, brand)
                done[what] += 1
            except ClientError:  # said below: the next look is planned all the same
                done["refused"] += 1
        return done

    def _refresh(self, tenant: str, brand: str) -> None:
        now = self.clock()
        with self.scope(tenant, brand) as conn:
            pr = self.need_profile(conn, lock=True)
            if pr["frequency"] == "manual" or pr["status"] != "active" or pr["next_refresh_at"] is None or pr["next_refresh_at"] > now:
                return
            conn.execute(text("UPDATE ci_profiles SET next_refresh_at=:n, last_refresh_at=:now"), {"n": now + R.FREQUENCY[pr["frequency"]], "now": now})
            try:
                with conn.begin_nested():
                    jid = self._plan(conn, tenant, brand, "refresh", SYSTEM, "schedule", max_pages=pr["settings"].pages_month, key=f"refresh:{pr['next_refresh_at'].isoformat()}")
                self.audit(conn, None, tenant, brand, "work_started", jid, {"job_id": jid, "kind": "refresh"})
            except ClientError as e:
                self.audit(conn, None, tenant, brand, "look_skipped", brand, {"why": e.code}, ok=False)

    def _budget(self, tenant: str, brand: str) -> None:
        with self.scope(tenant, brand) as conn:
            s = self.need_profile(conn)["settings"]
            if pages_used(conn, self.clock()) < s.pages_month:
                conn.execute(text("UPDATE ci_jobs SET state='running', reason=NULL, updated_at=now() WHERE state='budget' AND max_pages > (SELECT coalesce(sum(u.requests), 0) FROM"
                                  " ci_usage u WHERE u.job_id = ci_jobs.job_id AND u.kind='page')"))

    def _keeping(self, tenant: str, brand: str) -> None:
        from brain_nexus.intelligence.keeping import sweep

        with self.scope(tenant, brand) as conn:
            pr, now = self.need_profile(conn, lock=True), self.clock()
            conn.execute(text("UPDATE ci_profiles SET kept_at=:n"), {"n": now})
            if n := sweep(conn, pr["settings"].keep_text_days, now):
                self.audit(conn, None, tenant, brand, "texts_ended", brand, {"texts": n, "after_days": pr["settings"].keep_text_days})

    def _finish(self, tenant: str, brand: str) -> None:
        with self.scope(tenant, brand) as conn:
            for jid, bad, good in conn.execute(text(
                    "SELECT j.job_id, count(*) FILTER (WHERE b.state='failed'), count(*) FILTER (WHERE b.state='done') FROM ci_jobs j LEFT JOIN ci_batches b USING (job_id)"
                    " WHERE j.state='running' GROUP BY 1 HAVING count(*) FILTER (WHERE b.state IN ('waiting', 'running')) = 0")).all():
                conn.execute(text("UPDATE ci_jobs SET state=:s, reason=:r, finished_at=now(), updated_at=now() WHERE job_id=:j AND state='running'"),
                             {"s": "failed" if bad and not good else "done", "r": f"{bad} parts failed" if bad else None, "j": jid})
                self.audit(conn, None, tenant, brand, "work_finished", str(jid), {"job_id": str(jid), "parts_failed": bad, "parts_done": good}, ok=not bad)

    def waiting(self, limit: int = 10, each: int = EACH) -> list[tuple[str, str, str]]:
        with self.db.engine.begin() as conn:
            return [(r[0], r[1], str(r[2])) for r in conn.execute(text("SELECT tenant_id, brand_id, batch_id FROM ci_waiting(:n, :e)"), {"n": limit, "e": each})]

    def claim(self, tenant: str, brand: str, batch_id: str, worker: str) -> dict[str, Any] | None:
        """Take one batch for a limited time. None: somebody else has it, or it may not be read now."""
        with self.scope(tenant, brand) as conn:
            b = conn.execute(text(
                "SELECT b.batch_id, b.job_id, b.source_id, b.step, b.window_start, b.window_end, b.attempts, j.kind, j.max_pages FROM ci_batches b JOIN ci_jobs j USING (job_id)"
                f" JOIN ci_sources s USING (source_id) WHERE b.batch_id=:b AND j.state='running' AND {SOURCE_OPEN} AND (b.state='waiting' OR (b.state='running' AND"
                " b.lease_until < now())) FOR UPDATE OF b SKIP LOCKED"), {"b": batch_id}).mappings().first()
            if b is None:
                return None
            # one page after the other for a source, whoever reads it: the row of the source is the lock while this is decided
            conn.execute(text("SELECT 1 FROM ci_sources WHERE source_id=:s FOR UPDATE"), {"s": b["source_id"]})
            if conn.execute(text("SELECT 1 FROM ci_batches WHERE source_id=:s AND batch_id<>:b AND state='running' AND lease_until >= now()"),
                            {"s": b["source_id"], "b": batch_id}).first():
                return None
            conn.execute(text("UPDATE ci_batches SET state='running', lease_until=now() + :l, worker=:w, attempts=attempts+1, started_at=coalesce(started_at, now()), error_code=NULL,"
                              " error=NULL WHERE batch_id=:b"), {"l": LEASE, "w": worker, "b": batch_id})
            return {**dict(b), "tenant_id": tenant, "brand_id": brand, "attempts": b["attempts"] + 1, "worker": worker}

    def keep(self, b: dict[str, Any]) -> str | None:
        """Before every page: is this work still ours and still wanted? None: go on; otherwise the reason to stop."""
        with self.scope(b["tenant_id"], b["brand_id"]) as conn:
            j = conn.execute(text(
                f"SELECT j.state, (SELECT p.status FROM ci_profiles p) AS profile, EXISTS (SELECT 1 FROM ci_sources s WHERE s.source_id=b.source_id AND {SOURCE_OPEN}) AS open,"
                " (SELECT t.status FROM tenants t WHERE t.tenant_id=b.tenant_id) AS client, b.worker, b.state AS batch"
                " FROM ci_batches b JOIN ci_jobs j USING (job_id) WHERE b.batch_id=:b FOR UPDATE OF b"), {"b": b["batch_id"]}).mappings().one()
            if j["batch"] != "running" or j["worker"] != b["worker"]:
                return "taken"
            if j["state"] != "running" or j["profile"] != "active" or not j["open"] or j["client"] in ("suspended", "archived"):
                return "stopped"
            s = self.need_profile(conn)["settings"]
            used = int(conn.execute(text("SELECT coalesce(sum(requests), 0) FROM ci_usage WHERE job_id=:j AND kind='page'"), {"j": b["job_id"]}).scalar_one())
            why = "job" if used >= b["max_pages"] else "month" if pages_used(conn, self.clock()) >= s.pages_month else None
            if why:
                conn.execute(text("UPDATE ci_jobs SET state='budget', reason=:r, updated_at=now() WHERE job_id=:j AND state='running'"), {"r": NO_BUDGET[why], "j": b["job_id"]})
                self.audit(conn, None, b["tenant_id"], b["brand_id"], "budget_used_up", str(b["job_id"]), {"job_id": str(b["job_id"]), "which": why}, ok=False)
                return "stopped"
            conn.execute(text("UPDATE ci_batches SET lease_until=now() + :l WHERE batch_id=:b"), {"l": LEASE, "b": b["batch_id"]})
        return None

    def end(self, b: dict[str, Any], how: str, counts: dict[str, int], *, code: str | None = None, message: str | None = None, again: datetime | None = None) -> str:
        """``done``; ``waiting`` (goes on later); ``failed`` after the last try."""
        if how == "waiting" and code and b["attempts"] >= TRIES:
            how = "failed"
        with self.scope(b["tenant_id"], b["brand_id"]) as conn:
            conn.execute(text(
                "UPDATE ci_batches SET state=CAST(:s AS text), lease_until=NULL, worker=NULL, next_try_at=:n, error_code=:c, error=:m, attempts=CASE WHEN CAST(:c AS text) IS NULL THEN"
                " greatest(attempts - 1, 0) ELSE attempts END, finished_at=CASE WHEN CAST(:s AS text)='waiting' THEN NULL ELSE now() END, counts=(SELECT coalesce(jsonb_object_agg(k,"
                " coalesce((counts->>k)::int, 0) + coalesce((CAST(:x AS jsonb)->>k)::int, 0)), '{}') FROM (SELECT jsonb_object_keys(counts) k UNION SELECT jsonb_object_keys(CAST(:x AS"
                " jsonb))) q) WHERE batch_id=:b AND worker=:w AND state='running'"),
                {"s": how, "n": again, "c": code and code[:64], "m": message and message[:300], "x": json.dumps(counts), "b": b["batch_id"], "w": b["worker"]})
            if how == "done" and b["step"] == "list" and b["kind"] == "history":  # parts of time without any page are done with it
                conn.execute(text(
                    "UPDATE ci_batches r SET state='done', finished_at=now(), counts='{\"found\": 0}' WHERE r.job_id=:j AND r.source_id=:s AND r.step='read' AND r.state='waiting' AND"
                    " NOT EXISTS (SELECT 1 FROM ci_documents d WHERE d.source_id=r.source_id AND d.state='found' AND d.hint_at >= r.window_start AND d.hint_at < r.window_end)"),
                    {"j": b["job_id"], "s": b["source_id"]})
        return how


__all__ = ["EACH", "Jobs", "LEASE", "TRIES", "backoff", "pages_used"]
