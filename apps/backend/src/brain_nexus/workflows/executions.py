"""Execution history and graphs (Mission 43, operator-approved, beyond RC4; sandbox, pre-T00): the read side.

Every read runs in the client's own database scope (forced RLS); a brand-scoped person sees that brand only, a client
sees automation and production runs of its own brands, and a platform administrator names the client. Records of another
client or brand answer ``404``: their existence is not confirmed. Nothing here starts, changes or decides anything.
"""

from __future__ import annotations

import base64
import binascii
import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.content_items import run_root
from brain_nexus.core.clients import ClientError, ClientStore, is_client_person, is_platform_admin, sees_supplier_costs, target_tenant
from brain_nexus.core.plain_reasons import say
from brain_nexus.agents.central_brain import run_recovery
from brain_nexus.media import media_status, provider_hold
from brain_nexus.workflows import execution_graph as eg
from brain_nexus.workflows import execution_media as em

PRODUCTION = "production_run_b9c"
KINDS = ("automation", "production", "workflow")
MAX_PAGE = 100
AUDIT_EVERY_S = 600.0
_BRAIN = ("execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id, idempotency_key, spec_workflow_id,"
          " status, objective, context, plan, steps, result, failure, approval_id, created_at, updated_at")

# One shape for both record families. ``state`` uses the words of the graph; the SQL and ``execution_graph.brain_state``
# are compared by a test.
_AUTOMATION_SQL = """
SELECT 'automation' AS kind, r.run_id AS id, r.brand_id, a.name AS title, 'automation' AS workflow,
       r.automation_id::text AS automation_id, r.trigger, NULL::text AS correlation_id, r.created_by AS actor_id,
       CASE r.status WHEN 'queued' THEN 'queued' WHEN 'running' THEN CASE WHEN r.attempt > 1 THEN 'retrying' ELSE 'running' END
            WHEN 'awaiting_approval' THEN 'waiting_approval'
            WHEN 'held' THEN CASE WHEN r.error_code = 'PIECE_EDITED' THEN 'cancelled' ELSE 'held' END WHEN 'succeeded' THEN 'completed'
            WHEN 'failed' THEN 'failed' WHEN 'cancelled' THEN 'cancelled' ELSE 'skipped' END AS state,
       r.status AS stored_status, r.error_code, r.attempt, r.created_at,
       coalesce(r.finished_at, r.started_at, r.created_at) AS updated_at, NULL::text AS parent_kind, NULL::text AS parent_id,
       (r.trigger = 'test') AS test_run
  FROM automation_runs r JOIN automations a ON a.automation_id = r.automation_id
 WHERE r.tenant_id = :t"""
_BRAIN_SQL = f"""
SELECT CASE WHEN e.objective->>'kind' = 'production_run_b9c' THEN 'production' ELSE 'workflow' END AS kind,
       e.execution_id AS id, e.brand_id,
       left(coalesce(e.result->'state'->>'selected_topic', nullif(e.objective->>'topic', ''), nullif(e.objective->>'objective', ''), e.plan->>'workflow_name',
                     'Execution'), 200) AS title,
       coalesce(e.plan->>'workflow_id', e.spec_workflow_id, e.objective->>'pipeline', '') AS workflow,
       e.objective->'test'->>'automation_id' AS automation_id,
       CASE WHEN e.objective ? 'test' OR e.objective->>'test_run' = 'true' THEN 'test' END AS trigger, e.correlation_id, e.actor_id,
       CASE e.status WHEN 'RECEIVED' THEN 'queued' WHEN 'PLANNED' THEN 'queued' WHEN 'RUNNING' THEN
              CASE WHEN e.objective->>'kind' = 'production_run_b9c' THEN
                   CASE e.result->>'run_status' WHEN 'AWAITING_APPROVAL' THEN 'waiting_approval'
                        WHEN 'AWAITING_REVIEW' THEN 'waiting_approval' WHEN 'AWAITING_EVIDENCE' THEN 'waiting_dependency'
                        ELSE 'running' END ELSE 'running' END
            WHEN 'AWAITING_APPROVAL' THEN 'waiting_approval' WHEN 'PREPARED' THEN 'completed'
            WHEN 'HELD' THEN CASE WHEN {eg.PERSON_ENDED_SQL} THEN 'cancelled' ELSE 'held' END
            WHEN 'DENIED' THEN 'failed' WHEN 'FAILED' THEN 'failed' WHEN 'CANCELLED' THEN 'cancelled' ELSE 'held' END AS state,
       coalesce(e.result->>'run_status', e.status) AS stored_status, e.failure->>'code' AS error_code, 1 AS attempt,
       e.created_at, e.updated_at,
       CASE WHEN e.idempotency_key LIKE 'production-b9c:automation:%' THEN 'automation'
            WHEN e.correlation_id LIKE 'prod-________-%' THEN 'production' END AS parent_kind,
       CASE WHEN e.idempotency_key LIKE 'production-b9c:automation:%' THEN substr(e.idempotency_key, 27) END AS parent_id,
       coalesce(e.objective ? 'test' OR e.objective->>'test_run' = 'true', false) AS test_run
  FROM brain_executions e
 WHERE e.tenant_id = :t"""


MONEY = ("cost_microcredits", "reserved_microcredits", "actual_microcredits", "estimated_bound_microcredits")


def _sees_costs(p: Principal) -> bool:
    """The same people who see the supplier costs of a content item."""
    return sees_supplier_costs(p)


def _without_money(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: None if k in MONEY else _without_money(x) for k, x in v.items()}
    return [_without_money(x) for x in v] if isinstance(v, list) else v


def _uuid(v: Any) -> uuid.UUID:
    try:
        return uuid.UUID(str(v))
    except ValueError:
        raise ClientError(404, "EXECUTION_NOT_FOUND", "execution not found") from None


def _cursor(v: str | None) -> tuple[datetime, str] | None:
    if not v:
        return None
    try:
        at, i = json.loads(base64.urlsafe_b64decode(v.encode()))
        return datetime.fromisoformat(at), str(uuid.UUID(i))
    except (ValueError, TypeError, binascii.Error, UnicodeError):
        raise ClientError(422, "CURSOR_INVALID", "the page marker is not valid") from None


def in_words(g: eg.Graph) -> None:
    """Why a step stopped, as the people of the client read it: without codes and answers of programs. The record keeps them."""
    for n in g.nodes:
        n.reason = say(n.reason)
        d = n.detail
        if d.get("recovery"):
            d["recovery"] = say(d["recovery"])
        if d.get("stages"):
            d["stages"] = [{**x, "reason": say(x.get("reason"))} for x in d["stages"]]
    for e in g.timeline:
        e["text"] = say(e["text"])


class Executions:
    def __init__(self, db: Any, settings: Any, registry: Any):
        self.db, self.settings, self.registry = db, settings, registry
        self.clients = ClientStore(db, settings)
        self._seen: dict[tuple[str, str], float] = {}

    def _audit(self, p: Principal, tid: str, what: str) -> None:
        """A platform person's look into a client is audited: once per run and ten minutes, not for every poll."""
        if not is_platform_admin(p):
            return
        key, now = (p.actor_id, f"{tid}:{what}"), time.monotonic()
        if now - self._seen.get(key, -AUDIT_EVERY_S) < AUDIT_EVERY_S:
            return
        self.clients.ensure_operator()
        self.clients._audit_platform_read(p, "platform.executions.viewed", {"client": tid, "execution": what})
        if len(self._seen) > 5000:
            self._seen.clear()
        self._seen[key] = now

    # ---- history ---------------------------------------------------------------------------------------------------
    def history(self, p: Principal, tenant_id: str | None, *, brand_id: str | None = None, kind: str | None = None,
                state: str | None = None, workflow: str | None = None, role_id: str | None = None,
                automation_id: str | None = None, since: datetime | None = None, until: datetime | None = None,
                q: str | None = None, include_children: bool = False, cursor: str | None = None, limit: int = 50
                ) -> dict[str, Any]:
        tid, brand = target_tenant(p, tenant_id), p.scope.brand_id
        if brand and brand_id not in (None, brand):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        limit = max(1, min(int(limit), MAX_PAGE))
        client, at = is_client(p), _cursor(cursor)
        args: dict[str, Any] = {"t": tid, "n": limit + 1}
        parts = [_AUTOMATION_SQL, _BRAIN_SQL]
        if role_id and not client:  # agents work in Central Brain executions only
            parts = [_BRAIN_SQL + " AND EXISTS (SELECT 1 FROM brain_execution_events v WHERE v.execution_id = e.execution_id"
                                  " AND v.kind = 'step' AND v.role_id = :role)"]
            args["role"], include_children = role_id, True
        w = []

        def cond(sql: str, **kw: Any) -> None:
            w.append(sql)
            args.update(kw)

        if brand or brand_id:
            cond("h.brand_id = :b", b=brand or brand_id)
        if client:  # Mission 44: a draft test is internal work, not something of the client's
            cond("h.kind IN ('automation', 'production') AND NOT (h.kind = 'production' AND h.test_run)")
        if kind:
            cond("h.kind = :k", k=kind)
        if workflow and not client:
            cond("h.workflow = :w", w=workflow)
        if automation_id:
            cond("h.automation_id = :a", a=automation_id)
        if since:
            cond("h.created_at >= :since", since=since)
        if until:
            cond("h.created_at < :until", until=until)
        if q and q.strip():
            like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            cond("(h.title ILIKE :q OR h.id::text ILIKE :q OR h.workflow ILIKE :q"
                 + ("" if client else " OR h.correlation_id ILIKE :q") + ")", q=like)
        if not include_children:
            cond("h.parent_kind IS NULL")
        base = "SELECT * FROM (" + " UNION ALL ".join(parts) + ") h" + (" WHERE " + " AND ".join(w) if w else "")
        page = f"SELECT * FROM ({base}) p WHERE true" + (" AND p.state = :st" if state else "")
        if state:
            args["st"] = state
        if at:
            page += " AND (p.created_at, p.id) < (:cat, CAST(:cid AS uuid))"
            args.update(cat=at[0], cid=at[1])
        with self.db.scoped(tid, brand) as conn:
            rows = [dict(r) for r in conn.execute(text(page + " ORDER BY p.created_at DESC, p.id DESC LIMIT :n"),
                                                  args).mappings()]
            counts = {r[0]: r[1] for r in conn.execute(
                text(f"SELECT c.state, count(*) FROM ({base}) c GROUP BY 1"),
                {k: v for k, v in args.items() if k not in ("n", "st", "cat", "cid")})}
            real, live = self._real(conn, tid, [r["id"] for r in rows])
        self._audit(p, tid, "history")
        more, rows = len(rows) > limit, rows[:limit]
        nxt = None
        if more:
            nxt = base64.urlsafe_b64encode(json.dumps([rows[-1]["created_at"].isoformat(),
                                                       str(rows[-1]["id"])]).encode()).decode()
        return {"items": [{**self._row(r, client), "origin": "real_provider" if str(r["id"]) in real else "simulated",
                           "published_externally": str(r["id"]) in live} for r in rows], "next_cursor": nxt,
                "counts": [{"state": s, "count": counts[s]} for s in eg.STATES if counts.get(s)]}

    @staticmethod
    def _real(conn: Connection, tid: str, ids: list[Any]) -> tuple[set[str], set[str]]:
        """Which of these runs recorded a real provider request, and which one a real (non-synthetic) publication."""
        if not ids:
            return set(), set()
        keys = {f"production-b9c:automation:{i}": str(i) for i in ids}
        rows = conn.execute(text(
            "SELECT e.execution_id, e.idempotency_key, coalesce(e.result @? '$.stages[*].cost.real_requests ? (@ > 0)',"
            " false) AS real, EXISTS (SELECT 1 FROM publication_jobs j WHERE j.tenant_id=:t AND j.state='PUBLISHED' AND"
            " NOT j.synthetic AND j.approval_id::text = e.result->'state'->>'approval_id') AS live FROM brain_executions e"
            " WHERE e.tenant_id=:t AND (e.execution_id = ANY(:i) OR e.idempotency_key = ANY(:k))"),
            {"t": tid, "i": ids, "k": list(keys)}).mappings()
        real, live = set(), set()
        for r in rows:
            for i in {str(r["execution_id"]), keys.get(r["idempotency_key"])} - {None}:
                if r["real"]:
                    real.add(i)
                if r["live"]:
                    live.add(i)
        return real, live

    @staticmethod
    def _row(r: dict[str, Any], client: bool) -> dict[str, Any]:
        out = {"kind": r["kind"], "id": str(r["id"]), "brand_id": r["brand_id"], "title": r["title"],
               "workflow": r["workflow"], "automation_id": r["automation_id"], "trigger": r["trigger"],
               "state": r["state"], "stored_status": r["stored_status"], "error_code": r["error_code"],
               "attempt": r["attempt"], "created_at": eg.iso(r["created_at"]), "updated_at": eg.iso(r["updated_at"]),
               "duration_ms": eg.duration_ms(r["created_at"], r["updated_at"])
               if r["state"] not in ("queued", "running", "retrying") else None,
               "stalled": r["state"] in ("queued", "running", "retrying") and datetime.now(timezone.utc) - r["updated_at"] > eg.STALL_AFTER,
               "correlation_id": r["correlation_id"], "test_run": r["test_run"],
               "parent": {"kind": r["parent_kind"], "id": r["parent_id"]} if r["parent_id"] else None}
        if client:
            out.update(correlation_id=None, error_code=None, stored_status=None)
        return out

    # ---- one execution -----------------------------------------------------------------------------------------------
    def _load(self, p: Principal, tenant_id: str | None, kind: str, run_id: str, view: str
              ) -> tuple[dict[str, Any], eg.Graph]:
        from brain_nexus.workflows.automation.store import EXPLAIN

        if kind not in KINDS or (kind == "workflow" and is_client(p)):
            raise ClientError(404, "EXECUTION_NOT_FOUND", "execution not found")
        tid, rid, client = target_tenant(p, tenant_id), _uuid(run_id), is_client(p)
        with self.db.scoped(tid, p.scope.brand_id) as conn:
            if kind == "automation":
                return self._automation(conn, p, tid, rid, client, view, EXPLAIN)
            row = self._brain(conn, p, tid, rid)
            tested = (row["objective"] or {}).get("test")
            if (kind == "production") != ((row["objective"] or {}).get("kind") == PRODUCTION) or (client and tested):
                raise ClientError(404, "EXECUTION_NOT_FOUND", "execution not found")
            if kind == "production":
                g = self._production(conn, tid, row, client, EXPLAIN)
                parent = str(row["idempotency_key"] or "").removeprefix("production-b9c:automation:")
                hold = None if client else provider_hold.view(conn, p, row)
                return {"provider_hold": hold, **self._head(kind, row, eg.brain_state(row), client, title=((row["result"] or {}).get("state") or {}).get("selected_topic")
                                  or (row["objective"] or {}).get("topic"),
                                  workflow=(row["objective"] or {}).get("pipeline"),
                                  parent=("automation", parent) if parent != row["idempotency_key"] else None,
                                  content_id=self._content_id(conn, tid, row))}, g
            g = eg.brain_graph(row, registry=self.registry, events=self._events(conn, rid),
                               approval=self._approvals(conn, tid, [row.get("approval_id")]).get(
                                   str(row.get("approval_id"))))
            plan = row.get("plan") or {}
            parent = self._parent(conn, tid, row)
            head = self._head(kind, row, eg.brain_state(row), client, title=eg.named((row["objective"] or {}).get("objective"))
                              or plan.get("workflow_name"), workflow=plan.get("workflow_id"), parent=parent)
            return {**head, "unfinished": run_recovery.offer(p, row)}, g

    def graph(self, p: Principal, tenant_id: str | None, kind: str, run_id: str, view: str = "steps") -> dict[str, Any]:
        head, g = self._load(p, tenant_id, kind, run_id, view)
        if is_client_person(p):
            in_words(g)
        self._audit(p, head["tenant_id"], f"{kind}:{head['id']}")
        moving = head["state"] in ("queued", "running", "retrying") or any(
            n.state in ("running", "retrying") for n in g.nodes)
        idle = eg.duration_ms(head["updated_at"], eg.iso(datetime.now(timezone.utc)))
        stalled = moving and idle is not None and idle > eg.STALL_AFTER.total_seconds() * 1000
        now = [n.id for n in g.nodes if n.state in ("running", "retrying")]
        out = {**head, "costs_visible": _sees_costs(p), "files": em.files(g), "nodes": [n.brief() for n in g.nodes], "edges": g.edge_views(),
                "timeline": g.ordered_timeline(), "current": now,
                "next": [n.id for n in g.nodes if n.state == "queued"][:3],
                "moving": moving, "stalled": stalled, "origin": eg.origin(g), "revision": eg.revision(head["state"], g),
                "duration_ms": None if moving else eg.duration_ms(head["created_at"], head["updated_at"]),
                "totals": g.totals,
                "media_status": media_status.overall(a.get("media_status") for n in g.nodes for a in n.detail.get("assets") or [])}
        return out if out["costs_visible"] else _without_money(out)

    def node(self, p: Principal, tenant_id: str | None, kind: str, run_id: str, node_id: str, view: str = "steps"
             ) -> dict[str, Any]:
        head, g = self._load(p, tenant_id, kind, run_id, view)
        if is_client_person(p):
            in_words(g)
        self._audit(p, head["tenant_id"], f"{kind}:{head['id']}")
        n = g.by_id().get(node_id)
        if n is None:
            raise ClientError(404, "STEP_NOT_FOUND", "this execution has no such step")
        client = is_client(p)
        d = n.detail
        out = {**n.brief(), "purpose": d.get("purpose"), "facts": d.get("facts") or [], "checks": d.get("checks") or [],
               "assets": n.assets, "media": d.get("assets") or [], "stages": d.get("stages") or [],
               "approval": d.get("approval"), "content_id": head["content_id"], "origin": (d.get("provider") or {}).get("mode") or "none",
               "history": [e for e in g.ordered_timeline() if e["node"] == node_id]}
        if not client:
            out.update({k: d.get(k) for k in ("component", "inputs", "outputs", "agents", "provider", "cost", "attempts",
                                              "error_code", "recovery", "sources", "decision", "evidence_ids", "tools",
                                              "requests",
                                              "gate", "confidence")})
        return out if _sees_costs(p) else _without_money(out)

    # ---- rows --------------------------------------------------------------------------------------------------------
    @staticmethod
    def _head(kind: str, row: dict[str, Any], state: str, client: bool, *, title: Any, workflow: Any,
              parent: tuple[str, str] | None = None, content_id: str | None = None) -> dict[str, Any]:
        fail = row.get("failure") or {}
        return {"kind": kind, "id": str(row.get("execution_id") or row.get("run_id")), "tenant_id": row["tenant_id"],
                "brand_id": row["brand_id"], "title": str(title or "Execution")[:200], "workflow": workflow,
                "state": state, "error_code": None if client else row.get("error_code") or fail.get("code"),
                "created_at": eg.iso(row["created_at"]), "updated_at": eg.iso(row.get("updated_at") or row["created_at"]),
                "attempt": row.get("attempt") or 1,
                "correlation_id": None if client else row.get("correlation_id"),
                "started_by": None if client else row.get("actor_id") or row.get("created_by"),
                "parent": {"kind": parent[0], "id": parent[1]} if parent else None, "content_id": content_id,
                "automation_id": str(row["automation_id"]) if row.get("automation_id") else None,
                "test_run": bool(row.get("trigger") == "test" or (row.get("objective") or {}).get("test")
                                 or (row.get("objective") or {}).get("test_run")),  # Mission 44
                "client_view": client}

    def _brain(self, conn: Connection, p: Principal, tid: str, rid: uuid.UUID) -> dict[str, Any]:
        r = conn.execute(text(f"SELECT {_BRAIN} FROM brain_executions WHERE tenant_id=:t AND execution_id=:r"),
                         {"t": tid, "r": rid}).mappings().first()
        if r is None or p.scope.brand_id not in (None, r["brand_id"]):
            raise ClientError(404, "EXECUTION_NOT_FOUND", "execution not found")
        return dict(r)

    @staticmethod
    def _events(conn: Connection, rid: uuid.UUID) -> list[dict[str, Any]]:
        return [dict(r) for r in conn.execute(text(
            "SELECT seq, kind, from_status, to_status, step_id, role_id, capability_id, payload, created_at"
            " FROM brain_execution_events WHERE execution_id=:e AND kind IN ('step','step_started','step_leased','transition') ORDER BY seq"),
            {"e": rid}).mappings()]

    @staticmethod
    def _approvals(conn: Connection, tid: str, ids: list[Any]) -> dict[str, dict[str, Any]]:
        good = []
        for i in ids:
            try:
                good.append(uuid.UUID(str(i)))
            except ValueError:
                continue
        if not good:
            return {}
        return {str(r["approval_id"]): dict(r) for r in conn.execute(text(
            "SELECT approval_id, decision, approver_id, decision_note, revoked_reason FROM approvals WHERE tenant_id=:t"
            " AND approval_id = ANY(:a)"), {"t": tid, "a": good}).mappings()}

    def _production(self, conn: Connection, tid: str, row: dict[str, Any], client: bool, explain: dict[str, str],
                    cancelled: bool = False) -> eg.Graph:
        res = row.get("result") or {}
        state, waiting = res.get("state") or {}, res.get("waiting_for") or {}
        aid = waiting.get("approval_id") or state.get("approval_id")
        approvals = self._approvals(conn, tid, [aid])
        children: list[dict[str, Any]] = []
        jobs: list[dict[str, Any]] = []
        if not client:  # everything a production run starts carries ``prod-<first 8 of its id>-…`` as correlation id
            a = {"t": tid, "b": row["brand_id"], "c": f"prod-{str(row['execution_id'])[:8]}-%", "at": row["created_at"]}
            children = [dict(r) for r in conn.execute(text(
                f"SELECT {_BRAIN} FROM brain_executions WHERE tenant_id=:t AND brand_id=:b AND correlation_id LIKE :c"
                " AND created_at >= :at ORDER BY created_at LIMIT 40"), a).mappings()]
            for c in children:
                c["events"] = self._events(conn, c["execution_id"])
            jobs = [dict(r) for r in conn.execute(text(
                "SELECT job_id, job_type, state, stage, output_assets, error_code, error_detail, activity_attempts,"
                " worker_identity, reused_output, started_at, finished_at, created_at FROM media_jobs WHERE tenant_id=:t"
                " AND brand_id=:b AND correlation_id LIKE :c AND created_at >= :at ORDER BY created_at LIMIT 60"),
                a).mappings()]
        g = eg.production_graph(row, children=children, jobs=jobs, approvals=approvals, registry=self.registry,
                                publications=self._publications(conn, tid, aid, state.get("payload_sha256")),
                                client=client, cancelled=cancelled, explain=explain,
                                events=self._events(conn, row["execution_id"]))
        em.enrich(g, em.load(self.db, tid, row["brand_id"], row, [c["execution_id"] for c in children], g,
                             client=client), client=client)
        g.totals = None if client else eg.totals(g)
        return g

    @staticmethod
    def _publications(conn: Connection, tid: str, approval_id: Any, sha: Any) -> list[dict[str, Any]]:
        try:
            aid = uuid.UUID(str(approval_id))
        except ValueError:
            return []
        return [dict(r) for r in conn.execute(text(
            "SELECT job_id, platform, account_id, state, last_code, synthetic, receipt IS NOT NULL AS has_receipt,"
            " created_at, updated_at FROM publication_jobs WHERE tenant_id=:t AND (approval_id=:a OR asset_sha256=:s)"
            " ORDER BY created_at LIMIT 50"), {"t": tid, "a": aid, "s": sha if isinstance(sha, str) else ""}).mappings()]

    @staticmethod
    def _content_id(conn: Connection, tid: str, row: dict[str, Any]) -> str:
        r = conn.execute(text("SELECT content_id FROM content_revisions WHERE tenant_id=:t AND new_run_id=:r LIMIT 1"),
                         {"t": tid, "r": row["execution_id"]}).first()
        if r:
            return str(r[0])
        key = str(row["idempotency_key"] or "")
        if not key.startswith("production-b9c:automation:"):
            return f"pr-{row['execution_id']}"
        # the item of an automation is named after the first of its runs: a retry is its next version
        rid = key.removeprefix("production-b9c:automation:")
        own = conn.execute(text("SELECT idempotency_key FROM automation_runs WHERE tenant_id=:t AND run_id::text=:r"),
                           {"t": tid, "r": rid}).scalar()
        root = conn.execute(text("SELECT run_id FROM automation_runs WHERE tenant_id=:t AND idempotency_key=:k"),
                            {"t": tid, "k": run_root(own)}).scalar() if own else None
        return f"ar-{root or rid}"

    @staticmethod
    def _parent(conn: Connection, tid: str, row: dict[str, Any]) -> tuple[str, str] | None:
        c = str(row.get("correlation_id") or "")
        if not (c.startswith("prod-") and len(c) > 14 and c[13] == "-"):
            return None
        r = conn.execute(text("SELECT execution_id FROM brain_executions WHERE tenant_id=:t AND brand_id=:b AND"
                              " execution_id::text LIKE :p AND objective->>'kind' = :k AND created_at <= :at LIMIT 1"),
                         {"t": tid, "b": row["brand_id"], "p": c[5:13] + "-%", "k": PRODUCTION,
                          "at": row["created_at"]}).first()
        return ("production", str(r[0])) if r else None

    def _automation(self, conn: Connection, p: Principal, tid: str, rid: uuid.UUID, client: bool, view: str,
                    explain: dict[str, str]) -> tuple[dict[str, Any], eg.Graph]:
        r = conn.execute(text(
            "SELECT r.*, a.name AS automation_name, v.definition FROM automation_runs r JOIN automations a"
            " ON a.automation_id=r.automation_id LEFT JOIN automation_versions v ON v.automation_id=r.automation_id AND"
            " v.version=r.automation_version WHERE r.tenant_id=:t AND r.run_id=:r"), {"t": tid, "r": rid}).mappings().first()
        if r is None or p.scope.brand_id not in (None, r["brand_id"]):
            raise ClientError(404, "EXECUTION_NOT_FOUND", "execution not found")
        run = dict(r)
        fire = conn.execute(text("SELECT slot, source, outcome, reason, attempts FROM automation_schedule_fires WHERE"
                                 " tenant_id=:t AND run_id=:r ORDER BY created_at LIMIT 1"),
                            {"t": tid, "r": rid}).mappings().first()
        # the key links the production run while it is still going; the stored result only does once it has returned
        prow = conn.execute(text(f"SELECT {_BRAIN} FROM brain_executions WHERE tenant_id=:t AND idempotency_key=:k"),
                            {"t": tid, "k": f"production-b9c:automation:{rid}"}).mappings().first()
        if prow is not None:
            from brain_nexus.media.studio_choice import selection_of

            run["studio"] = selection_of(conn, tid, run["brand_id"], str(prow["execution_id"]))
        cancelled = run["status"] == "cancelled"
        prod = self._production(conn, tid, dict(prow), client, explain, cancelled) if prow else None
        state = {"queued": "queued", "running": "retrying" if run["attempt"] > 1 else "running",
                 "awaiting_approval": "waiting_approval", "held": "held", "succeeded": "completed", "failed": "failed",
                 "cancelled": "cancelled"}.get(run["status"], "skipped")
        root = conn.execute(text("SELECT run_id FROM automation_runs WHERE tenant_id=:t AND idempotency_key=:k"),
                            {"t": tid, "k": run_root(run["idempotency_key"])}).scalar()
        upd = max([x for x in (run["finished_at"], run["started_at"], run["created_at"],
                               prow["updated_at"] if prow else None) if x])
        head = self._head("automation", {**run, "updated_at": upd,
                                         "correlation_id": prow["correlation_id"] if prow else None}, state, client,
                          title=run["automation_name"], workflow="automation", content_id=f"ar-{root or rid}")
        head["production_run_id"] = str(prow["execution_id"]) if prow else None
        if view == "steps" and prod is not None and not client:
            trig = eg.Node("trigger", "Trigger", "trigger", "completed", started_at=eg.iso(run["created_at"]),
                           finished_at=eg.iso(run["started_at"] or run["created_at"]), sub=run["trigger"])
            trig.detail = {"purpose": "Starts the workflow.", "facts": eg.trigger_facts(run, dict(fire) if fire else None,
                                                                                         False)}
            prod.nodes.insert(0, trig)
            prod.edges.append(("trigger", "research"))
            prod.mark(run["created_at"], "trigger", "completed")
            return head, prod
        pubs = self._publications(conn, tid, (((prow["result"] or {}).get("state") or {}).get("approval_id")
                                              if prow else None), None)
        g = eg.automation_graph(run, run["definition"] or {}, prod, fire=dict(fire) if fire else None,
                                publications=pubs, client=client, explain=explain)
        g.totals = prod.totals if prod else None
        return head, g


__all__ = ["Executions", "KINDS"]
