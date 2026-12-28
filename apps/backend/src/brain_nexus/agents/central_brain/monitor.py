"""Central Brain monitor: a read model over the stored execution records (Mission 43; PROPOSED beyond RC4; sandbox,
pre-T00).

It answers three questions from rows that exist and never from an expectation:

* ``overview``: which agents are registered, which have an executable path (``execution_audit``) and which really ran a
  step in the window, with the workflows each of them owns steps in and ran in;
* ``executions`` / ``explain``: for one execution, the sources and knowledge records it consulted, the memory it used,
  the routing decisions with their reason codes, the strategy, provider requests, checks and proposals;
* ``lineage``: Source -> Research -> Knowledge -> Retrieval -> Central Brain -> Brief -> Production -> Quality ->
  Approval -> Publication -> Performance -> Learning, each stage with the records behind it, or "not recorded".

Every field is chosen by name: prompts, drafts, step outputs, memory text and stage evidence bodies are never returned
(``WITHHELD``). A platform administrator reads any client (each read audited); everybody else reads its own tenant and
membership brand, and a client principal gets no routing, provider or agent detail. Synthetic records stay labelled.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain.execution_audit import audit
from brain_nexus.agents.central_brain.production_b9c import KIND as PRODUCTION
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.supporting_requests import roles_on_request
from brain_nexus.config.settings import Settings
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, operator_tenant, target_tenant
from brain_nexus.core.content_items import _costs_visible
from brain_nexus.core.contracts import format_utc
from brain_nexus.infra.db import Database

WITHHELD = ("prompts", "model reasoning", "draft and step outputs", "memory and knowledge text")
STATUSES = ("RECEIVED", "PLANNED", "RUNNING", "AWAITING_APPROVAL", "HELD", "DENIED", "FAILED", "CANCELLED")
FAMILY = re.compile(r"^prod-([0-9a-f]{8})-")  # the correlation prefix of what a production run delegates to
STATE = {"PASS": "completed", "HELD": "held", "BLOCKED": "held", "FAILED": "failed", "WAITING": "waiting_approval",
         "PENDING": "not_started", "NOT_APPLICABLE": "skipped"}
STEP_STATE = {"FAILED": "failed", "HELD": "held"}
EXEC_STATE = {"RECEIVED": "queued", "PLANNED": "queued", "RUNNING": "running", "AWAITING_APPROVAL": "waiting_approval",
              "PREPARED": "completed", "HELD": "held", "DENIED": "held", "FAILED": "failed", "CANCELLED": "cancelled"}
PRECEDENCE = ("failed", "held", "waiting_approval", "running", "queued", "completed", "skipped", "not_started")
CHECK_STAGES = {8, 9, 10, 15}
REVIEW_CAPS = frozenset({"C037", "C038", "C039"})  # claim, compliance and quality review capabilities
LINEAGE = (("source", "Sources"), ("research", "Research"), ("knowledge", "Knowledge"), ("retrieval", "Retrieval"),
           ("central_brain", "Central Brain"), ("brief", "Brief"), ("production", "Production"),
           ("quality", "Quality"), ("approval", "Approval"), ("publication", "Publication"),
           ("performance", "Performance"), ("learning", "Learning"))
MAX_REFS = 200
# Two different questions about the same agents, so both numbers are reported with their meaning (Mission 44).
COUNT_DEFINITIONS = {
    "registered": "Agents listed in the pinned registry. Being listed does not mean an agent can run.",
    "with_handler": "Agents that have working code for at least one capability (the registry's own count). Some of them "
                    "are not part of any workflow by default.",
    "executable": "Agents that a workflow step, a request format or an endpoint really reaches, and that the policy "
                  "allows. This is the number to use for 'which agents work today'.",
    "on_request_only": "Agents with working code that no workflow runs by default. An internal author can ask them for "
                       "advice on a finished run; giving them a fixed place in a workflow is an owner decision.",
    "recently_active": "Agents that recorded at least one step in the selected period."}
SCAN = 5000


def _s(v: Any, n: int = 300) -> str | None:
    return str(v)[:n] if v not in (None, "") else None


def _ts(v: Any) -> str | None:
    return format_utc(v) if isinstance(v, datetime) else _s(v, 40)


def _d(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else {}


def _l(v: Any) -> list[Any]:
    return v if isinstance(v, list) else []


def _worst(states: list[str]) -> str:
    return min(states, key=PRECEDENCE.index) if states else "not_started"


def _uuid(v: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(v))
    except ValueError:
        return None


@dataclass
class BrainMonitor:
    db: Database
    settings: Settings
    registry: CentralRegistry

    # ---- scope -------------------------------------------------------------------------------------------------------
    def _scopes(self, p: Principal, tenant_id: str | None, brand_id: str | None) -> list[tuple[str, str | None]]:
        if is_platform_admin(p) and not tenant_id:
            if brand_id:
                raise ClientError(422, "VALIDATION_FAILED", "tenant_id is required with brand_id")
            return [(t, None) for t in ClientStore(self.db, self.settings).tenant_ids() if t != operator_tenant()]
        tid = target_tenant(p, tenant_id)
        mine = None if is_platform_admin(p) else p.scope.brand_id
        if mine is not None and brand_id not in (None, mine):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        return [(tid, mine or brand_id)]

    def _audited(self, p: Principal, what: str, detail: dict[str, Any]) -> None:
        if is_platform_admin(p):
            cs = ClientStore(self.db, self.settings)
            cs.ensure_operator()
            cs._audit_platform_read(p, f"platform.brain_monitor.{what}", detail)

    # ---- agents and workflows ------------------------------------------------------------------------------------------
    def overview(self, p: Principal, *, tenant_id: str | None = None, brand_id: str | None = None, days: int = 7
                 ) -> dict[str, Any]:
        if is_client(p):
            raise ClientError(403, "FORBIDDEN", "the agent overview is internal")
        scopes = self._scopes(p, tenant_id, brand_id)
        since = datetime.now(timezone.utc) - timedelta(days=days)
        ran: dict[tuple[str, str], dict[str, Any]] = {}
        statuses: dict[str, dict[str, int]] = {}
        for tid, brand in scopes:
            args = {"t": tid, "b": brand, "since": since}
            brand_sql = " AND (CAST(:b AS text) IS NULL OR x.brand_id = :b)"
            with self.db.scoped(tid, brand) as conn:
                for r in conn.execute(text(
                        "SELECT v.role_id, coalesce(x.spec_workflow_id, '') AS wf, count(*) AS steps,"
                        " count(DISTINCT x.execution_id) AS executions, max(v.created_at) AS last_at,"
                        " count(*) FILTER (WHERE v.payload ? 'failure' OR v.payload->>'status' = 'FAILED') AS failed"
                        " FROM brain_execution_events v JOIN brain_executions x ON x.execution_id = v.execution_id"
                        " WHERE v.tenant_id=:t AND v.kind='step' AND v.role_id IS NOT NULL AND v.created_at >= :since"
                        + brand_sql + " GROUP BY 1, 2"), args).mappings():
                    a = ran.setdefault((r["role_id"], r["wf"]), {"steps": 0, "executions": 0, "failed": 0, "last": None})
                    for k in ("steps", "executions", "failed"):
                        a[k] += int(r[k])
                    a["last"] = max(x for x in (a["last"], r["last_at"]) if x is not None)
                for r in conn.execute(text(
                        "SELECT coalesce(x.spec_workflow_id, '') AS wf, x.status, count(*) AS n FROM brain_executions x"
                        " WHERE x.tenant_id=:t AND x.created_at >= :since" + brand_sql + " GROUP BY 1, 2"), args).mappings():
                    s = statuses.setdefault(r["wf"], {})
                    s[r["status"]] = s.get(r["status"], 0) + int(r["n"])
        paths = audit(self.registry)
        handlers = {r for r, _, _ in self.registry.variants}
        asked = roles_on_request(self.registry)
        owns: dict[str, set[str]] = {}
        for wid, wf in self.registry.workflows.items():
            for step in wf.steps:
                owns.setdefault(step.owner_id, set()).add(wid)
        agents = []
        for rid in sorted(self.registry.agents):
            view = self.registry.view(rid)
            mine = {w: a for (r, w), a in ran.items() if r == rid}
            agents.append({
                "role_id": rid, "name": view.name, "department": view.department,
                "path": paths["agents"][rid]["state"], "has_handler": rid in handlers,
                "on_request": rid in asked, "path_reason": _s(paths["agents"][rid]["why"]),
                "recently_active": bool(mine), "steps": sum(a["steps"] for a in mine.values()),
                "failed_steps": sum(a["failed"] for a in mine.values()),
                "last_active_at": _ts(max((a["last"] for a in mine.values()), default=None)),
                "owns_steps_in": sorted(owns.get(rid, ())), "ran_in": sorted(w for w in mine if w)})
        workflows = []
        for wid, wf in sorted(self.registry.workflows.items()):
            counts = statuses.get(wid, {})
            workflows.append({
                "workflow_id": wid, "name": wf.name, "path": paths["workflows"][wid]["state"],
                "executable_steps": paths["workflows"][wid]["executable_steps"], "steps": paths["workflows"][wid]["steps"],
                "agents": sorted({s.owner_id for s in wf.steps}), "executions": sum(counts.values()),
                "status_counts": [{"status": k, "count": v} for k, v in sorted(counts.items())]})
        self._audited(p, "overview", {"client": tenant_id, "days": days})
        return {"window_days": days, "since": _ts(since), "clients": len(scopes),
                "counts": {"registered": len(agents), "with_handler": sum(a["has_handler"] for a in agents),
                           "executable": sum(a["path"] == "EXECUTABLE" for a in agents),
                           "on_request_only": sum(a["on_request"] and a["path"] != "EXECUTABLE" for a in agents),
                           "recently_active": sum(a["recently_active"] for a in agents),
                           "executions": sum(sum(c.values()) for c in statuses.values())},
                "agents": agents, "workflows": workflows, "synthetic": True,
                "definitions": COUNT_DEFINITIONS,
                "note": "registered = in the pinned registry; executable = a plan step, format or endpoint reaches it and "
                        "policy allows it; recently active = it recorded a step in the window"}

    # ---- executions ------------------------------------------------------------------------------------------------------
    def executions(self, p: Principal, *, tenant_id: str | None = None, brand_id: str | None = None,
                   workflow_id: str | None = None, status: str | None = None, role_id: str | None = None,
                   limit: int = 50) -> dict[str, Any]:
        if status is not None and status not in STATUSES:
            raise ClientError(422, "VALIDATION_FAILED", "unknown status")
        where, args = "", {"n": limit + 1}
        if workflow_id:
            where, args["w"] = where + " AND spec_workflow_id = :w", workflow_id
        if status:
            where, args["st"] = where + " AND status = :st", status
        if role_id:
            if is_client(p):
                raise ClientError(403, "FORBIDDEN", "agent detail is internal")
            where += " AND execution_id IN (SELECT execution_id FROM brain_execution_events WHERE tenant_id=:t AND role_id=:r)"
            args["r"] = role_id
        # Mission 44: first the newest ids of every client (index only), then the stored results of the rows that are
        # shown; reading the results of every candidate took most of the time
        found: list[tuple[Any, Any, str, str | None]] = []
        for tid, brand in self._scopes(p, tenant_id, brand_id):
            with self.db.scoped(tid, brand) as conn:
                found += [(r[1], r[0], tid, brand) for r in conn.execute(text(
                    "SELECT execution_id, created_at FROM brain_executions WHERE tenant_id=:t"
                    + (" AND brand_id = :b" if brand else "") + where + " ORDER BY created_at DESC LIMIT :n"),
                    {**args, "t": tid, "b": brand})]
        found.sort(key=lambda r: r[0], reverse=True)
        shown: dict[tuple[str, str | None], list[Any]] = {}
        for _, eid, tid, brand in found[:limit + 1]:
            shown.setdefault((tid, brand), []).append(eid)
        rows: list[dict[str, Any]] = []
        for (tid, brand), ids in shown.items():
            with self.db.scoped(tid, brand) as conn:
                rows += [dict(r) for r in conn.execute(text(_HEAD + " WHERE tenant_id=:t AND execution_id = ANY(:ids)"),
                                                       {"t": tid, "ids": ids}).mappings()]
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        self._audited(p, "executions", {"client": tenant_id})
        return {"items": [_head(r) for r in rows[:limit]], "more": len(rows) > limit, "synthetic": True}

    def _find(self, p: Principal, execution_id: str, tenant_id: str | None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """The execution and every execution of the same piece of work (the production run and what it delegated)."""
        eid = _uuid(execution_id)
        if eid is None:
            raise ClientError(422, "VALIDATION_FAILED", "execution_id is not valid")
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            brand = conn.execute(text("SELECT brand_id FROM brain_executions WHERE tenant_id=:t AND execution_id=:e"),
                                 {"t": tid, "e": eid}).scalar()
        if brand is None or (not is_platform_admin(p) and p.scope.brand_id not in (None, brand)):
            raise ClientError(404, "NOT_FOUND", "execution not found in this scope")  # never says whose it is
        with self.db.scoped(tid, brand) as conn:
            base = _HEAD.replace("FROM", ", steps, plan, context, result, failure, approval_id FROM") + \
                " WHERE tenant_id=:t AND brand_id=:b AND "
            args = {"t": tid, "b": brand}
            row = dict(conn.execute(text(base + "execution_id=:e"), {**args, "e": eid}).mappings().one())
            m = FAMILY.match(row["correlation_id"] or "")
            key = str(eid)[:8] if row["kind"] == PRODUCTION else m.group(1) if m else None
            family = [row]
            if key:
                family = [dict(r) for r in conn.execute(text(
                    base + "((objective->>'kind' = :k AND starts_with(CAST(execution_id AS text), :x)) OR"
                    " starts_with(correlation_id, :c)) ORDER BY created_at LIMIT 60"),
                    {**args, "k": PRODUCTION, "x": key, "c": f"prod-{key}-"}).mappings()]
                if not any(r["execution_id"] == eid for r in family):
                    family.append(row)
        return row, family

    # ---- one execution -----------------------------------------------------------------------------------------------------
    def explain(self, p: Principal, execution_id: str, *, tenant_id: str | None = None) -> dict[str, Any]:
        row, family = self._find(p, execution_id, tenant_id)
        internal = not is_client(p)
        # a production run explains the work it delegated; any other execution explains itself
        scope = family if row["kind"] == PRODUCTION else [row]
        with self.db.scoped(row["tenant_id"], row["brand_id"]) as conn:
            refs, sources = _references(conn, row, scope)
            if not internal:
                refs = [{**r, "role_id": None, "capability_id": None} for r in refs]
            events = _events(conn, scope)
            providers = _providers(conn, row, scope) if internal else []
            if not _costs_visible(p):
                providers = [{**x, "cost_microcredits": None} for x in providers]
            learning = _learning(conn, row, scope)
        run = next((r for r in scope if r["kind"] == PRODUCTION), None)
        stages = _stages(run)
        topic_ev = _d(_d(stages.get(3, {}).get("evidence")).get("topic_choice"))
        plans = [r for r in scope if _d(r["plan"]).get("steps")]
        main = next((r for r in plans if str(r["execution_id"]) == _generation_id(run)), plans[-1] if plans else None)
        plan = _d(main["plan"]) if main else {}
        approval = _d(plan.get("approval"))
        routing = [self._routing(r, s) for r in plans for s in _l(_d(r["plan"]).get("steps"))] if internal else []
        codes = sorted({c for c in [_d(r["failure"]).get("code") for r in scope] if c} |
                       {c for s in stages.values() for c in [_d(s.get("error")).get("code")] if c})
        self._audited(p, "execution", {"client": row["tenant_id"], "execution_id": str(row["execution_id"])})
        used = [r for r in refs if r["usage"] != "context"]
        return {
            "execution": _head(row), "family": [{**_head(r), "relation": _relation(r, row, run)} for r in family],
            "decision": {
                "summary": self._summary(row, plan, stages, used, providers if internal else None),
                "workflow_id": plan.get("workflow_id"), "workflow_name": _s(plan.get("workflow_name")),
                "topic": _head(row)["topic"], "topic_reason": _s(topic_ev.get("reason")),
                "strategy_refs": [str(x)[:200] for x in _l(topic_ev.get("strategy_source"))][:10],
                "reason_codes": [str(c)[:80] for c in codes],
                "approval_level": _s(approval.get("level")), "approval_reasons": [str(x)[:300] for x in _l(approval.get("reasons"))],
                "missing_context": sorted({str(x)[:80] for r in plans for x in _l(_d(r["context"]).get("missing"))})},
            "sources": sources, "knowledge": refs,
            "context": [{"execution_id": str(r["execution_id"]), "key": _s(i.get("key"), 80), "status": _s(i.get("status"), 40),
                         "source": _s(i.get("source"), 200), "trust": _s(i.get("trust"), 40),
                         "records": len(_l(i.get("ref_ids")))}
                        for r in ([main] if main and internal else []) for i in _l(_d(r["context"]).get("items")) if isinstance(i, dict)],
            "memory": {"category": sum(r["level"] in ("shared", "client") for r in used),
                       "brand": sum(r["level"] == "brand" for r in used),
                       "written": [e["ref"] for e in events if e["kind"] == "memory" and e["ref"]]},
            "routing": routing, "providers": providers,
            "checks": _checks(scope, stages, events),
            "proposals": [e["proposal"] for e in events if e["proposal"]] + learning if internal else learning,
            "costs_visible": _costs_visible(p), "detail_level": "internal" if internal else "client", "withheld": list(WITHHELD), "synthetic": True}

    def _routing(self, r: dict[str, Any], step: dict[str, Any]) -> dict[str, Any]:
        d = _d(step.get("routing"))
        ran = next((s for s in _l(r["steps"]) if _d(s).get("step_id") == step.get("step_id")), {})
        role = str(step.get("role_id") or "")
        return {"execution_id": str(r["execution_id"]), "workflow_id": r["spec_workflow_id"], "step_id": _s(step.get("step_id"), 40),
                "role_id": role, "role_name": self.registry.view(role).name if role in self.registry.agents else None,
                "capability_id": step.get("capability_id"), "authorized": bool(d.get("authorized")),
                "status": str(ran.get("status") or "NOT_RUN"), "attempt": ran.get("attempt"),
                "selected_because": [str(x)[:300] for x in _l(d.get("selected_because"))],
                "rejected": [{"role_id": _s(x.get("role_id"), 40), "capability_id": _s(x.get("capability_id"), 40),
                              "reason": _s(x.get("reason"))} for x in _l(d.get("rejected")) if isinstance(x, dict)][:20],
                "restrictions": [str(x)[:300] for x in _l(d.get("restrictions"))]}

    @staticmethod
    def _summary(row: dict[str, Any], plan: dict[str, Any], stages: dict[int, dict[str, Any]], used: list[dict[str, Any]],
                 providers: list[dict[str, Any]] | None) -> str:
        """A deterministic sentence over the recorded facts (no model)."""
        parts = []
        if plan.get("workflow_id"):
            parts.append(f"Workflow {plan['workflow_id']} was planned with {len(_l(plan.get('steps')))} step(s).")
        elif row["kind"] != PRODUCTION:
            parts.append("No plan was recorded.")
        parts.append(f"{len({r['item_ref'] for r in used})} knowledge or memory record(s) were given to its steps, "
                     f"{len({r['item_ref'] for r in used if r['usage'] == 'cited'})} cited." if used else
                     "No knowledge or memory record was given to a step.")
        held = [s for s in stages.values() if s.get("status") in ("HELD", "BLOCKED", "FAILED")]
        if held:
            parts.append("Stopped or held at: " + ", ".join(str(s.get("name"))[:60] for s in held[:4]) + ".")
        if providers is not None:
            real = sum(not x["synthetic"] for x in providers)
            parts.append(f"{len(providers)} provider request(s), {real} real." if providers else "No provider request.")
        parts.append(f"Status {row['run_status'] or row['status']}.")
        return " ".join(parts)

    # ---- lineage -------------------------------------------------------------------------------------------------------------
    def lineage(self, p: Principal, execution_id: str, *, tenant_id: str | None = None) -> dict[str, Any]:
        row, family = self._find(p, execution_id, tenant_id)
        tid, brand = row["tenant_id"], row["brand_id"]
        run = next((r for r in family if r["kind"] == PRODUCTION), None)
        stages = _stages(run)
        state = _d(_d(run["result"]).get("state")) if run else {}
        gen_id = _generation_id(run)
        gen = next((r for r in family if str(r["execution_id"]) == gen_id), None) if run else row
        internal = not is_client(p)
        with self.db.scoped(tid, brand) as conn:
            refs, sources = _references(conn, row, family)
            events = _events(conn, family)
            runs = [dict(r) for r in conn.execute(text(
                "SELECT DISTINCT r.run_id, r.status, r.started_at, r.synthetic, r.new_count FROM client_intelligence_items i"
                " JOIN knowledge_collection_runs r ON r.run_id = i.run_id AND r.tenant_id = i.tenant_id"
                " WHERE i.tenant_id=:t AND CAST(i.item_id AS text) = ANY(:ids) LIMIT 50"),
                {"t": tid, "ids": [r["item_id"] for r in refs]}).mappings()]
            aids = list({u for u in (_uuid(x) for x in (state.get("approval_id"), (gen or row)["approval_id"])) if u})
            shas = list({x for x in (state.get("payload_sha256"), _d((gen or row)["result"]).get("payload_sha256"))
                         if isinstance(x, str)})
            approvals = [dict(r) for r in conn.execute(text(
                "SELECT approval_id, decision, created_at, content_version, synthetic FROM approvals WHERE tenant_id=:t AND"
                " approval_id = ANY(:a) ORDER BY created_at"), {"t": tid, "a": aids}).mappings()]
            intents = [dict(r) for r in conn.execute(text(
                "SELECT intent_id, state, scheduled_at, platform, synthetic FROM schedule_intents WHERE tenant_id=:t AND"
                " approval_id = ANY(:a) ORDER BY created_at"), {"t": tid, "a": aids}).mappings()]
            jobs = [dict(r) for r in conn.execute(text(
                "SELECT job_id, platform, state, platform_ref, receipt IS NOT NULL AS receipt, synthetic, updated_at"
                " FROM publication_jobs WHERE tenant_id=:t AND (approval_id = ANY(:a) OR asset_sha256 = ANY(:s))"
                " ORDER BY created_at LIMIT 50"), {"t": tid, "a": aids, "s": shas}).mappings()]
            videos = [j["platform_ref"] for j in jobs if j["state"] == "PUBLISHED"]  # a reference before the final receipt is no publication
            snaps = [dict(r) for r in conn.execute(text(
                "SELECT snapshot_id, period_start, period_end, synthetic, created_at FROM youtube_analytics_snapshots"
                " WHERE tenant_id=:t AND video_id = ANY(:v) ORDER BY created_at DESC LIMIT 20"),
                {"t": tid, "v": videos}).mappings()] if videos else []
            learning = _learning(conn, row, family)
        w16 = str(_d(state.get("w16")).get("execution_id") or "")
        nodes: dict[str, dict[str, Any]] = {}

        def put(key: str, ev: list[dict[str, Any]], st: str | None, summary: str) -> None:
            """``st`` None: nothing is recorded for this stage, and the stage says so."""
            nodes[key] = {"state": st, "recorded": st is not None, "count": len(ev), "summary": summary[:400],
                          "evidence": ev[:25]}

        def item(type_: str, id_: Any, label: Any, st: str | None = None, at: Any = None, synthetic: bool | None = None,
                 ) -> dict[str, Any]:
            return {"type": type_, "id": str(id_), "label": _s(label, 200), "state": st, "at": _ts(at), "synthetic": synthetic}

        put("source", [item("source", s["source_ref"], s["label"], None, None, s["synthetic"]) for s in sources],
            "completed" if sources else None,
            f"{len(sources)} source(s) behind the records used." if sources else "No source is recorded for this work.")
        research = [r for r in family if r["spec_workflow_id"] in ("W02", "W03")]
        ev = [item("execution", r["execution_id"], f"{r['spec_workflow_id']} research", EXEC_STATE[r["status"]],
                   r["created_at"], True) for r in research] + \
             [item("collection_run", r["run_id"], f"{r['new_count']} new record(s)",
                   {"completed": "completed", "failed": "failed"}.get(r["status"], "running"), r["started_at"],
                   r["synthetic"]) for r in runs]
        put("research", ev, _stage_state(stages, (1, 2)) if run else _worst([e["state"] for e in ev]) if ev else None,
            _reason(stages, (1,)) or (f"{len(ev)} research record(s)." if ev else "No research run is recorded."))
        by_item: dict[str, dict[str, Any]] = {}
        for r in refs:
            old = by_item.get(r["item_ref"])
            if old is None or _RANK[r["usage"]] > _RANK[old["usage"]]:
                by_item[r["item_ref"]] = r
        put("knowledge", [item("knowledge", r["item_ref"], r["title"] or f"{r['level']} record", None, r["created_at"],
                               r["synthetic"]) for r in by_item.values()], "completed" if by_item else None,
            ", ".join(f"{n} {lv}" for lv in ("shared", "client", "brand")
                      if (n := sum(r["level"] == lv for r in by_item.values()))) + " record(s)." if by_item else
            "No knowledge record is recorded for this work.")
        usage = {u: sum(r["usage"] == u for r in by_item.values()) for u in ("cited", "provided", "context")}
        put("retrieval", [item("retrieval", f"{r['execution_id']}:{r['step_id']}:{r['item_ref']}",
                               f"{r['usage']} · {r['purpose']}", None, r["created_at"], r["synthetic"]) for r in refs],
            "completed" if refs else None,
            f"{usage['cited']} cited, {usage['provided']} given to a step, {usage['context']} seen in planning only." if refs
            else "No retrieval is recorded.")
        planned = [r for r in family if _d(r["plan"]).get("steps")]
        put("central_brain", [item("execution", r["execution_id"], f"{r['spec_workflow_id']} · {len(r['plan']['steps'])} step(s)",
                                   EXEC_STATE[r["status"]], r["created_at"], True) for r in planned],
            _worst([EXEC_STATE[r["status"]] for r in planned]) if planned and not run else
            _stage_state(stages, (5,)) if run else None,
            f"{len(planned)} planned workflow(s): {', '.join(sorted({r['spec_workflow_id'] for r in planned if r['spec_workflow_id']}))}."
            if planned else "No plan is recorded.")
        briefs = [(r, s) for r in family for s in _l(r["steps"]) if _d(s).get("capability_id") == "C018"]
        put("brief", [item("step", f"{r['execution_id']}:{s['step_id']}", "Editorial brief", _step_state(s), s.get("created_at"),
                           True) for r, s in briefs] +
            [item("stage", f"{run['execution_id']}:{i}", stages[i].get("name"), STATE.get(stages[i].get("status"), "not_started"),
                  stages[i].get("finished_at"), True) for i in (3, 4) if run and i in stages],
            _stage_state(stages, (3, 4)) if run else _worst([_step_state(s) for _, s in briefs]) if briefs else None,
            _reason(stages, (3,)) or ("The editorial brief step ran." if briefs else "No brief is recorded."))
        made = [s for s in _l((gen or {}).get("steps")) if _d(s).get("capability_id") not in REVIEW_CAPS | {"C018"}]
        checks = _checks([gen] if gen else [], stages, events)
        put("production", [item("step", f"{gen['execution_id']}:{s['step_id']}", " ".join(
                x for x in (str(s.get("role_id") or "") if internal else "", str(s.get("capability_id") or "")) if x),
                _step_state(s), s.get("created_at"), True) for s in made] +
            [item("stage", f"{run['execution_id']}:{i}", stages[i].get("name"), STATE.get(stages[i].get("status"), "not_started"),
                  stages[i].get("finished_at"), True) for i in range(6, 15) if run and i in stages and i not in CHECK_STAGES],
            _stage_state(stages, (6, 7, 11, 12, 13, 14)) if run else _worst([_step_state(s) for s in made]) if made else None,
            _reason(stages, (14, 6)) or (f"{len(made)} step(s) ran." if made else "No production step is recorded."))
        put("quality", [item("check", c["id"], c["name"], c["state"], None, True) for c in checks],
            _worst([c["state"] for c in checks]) if checks else None,
            f"{len(checks)} check(s): {sum(c['state'] == 'completed' for c in checks)} passed." if checks else
            "No check is recorded.")
        decided = {"GO": "completed", "PENDING": "waiting_approval"}
        put("approval", [item("approval", a["approval_id"], f"{a['decision']} · version {a['content_version'] or 1}",
                              decided.get(a["decision"], "held"), a["created_at"], bool(a["synthetic"])) for a in approvals],
            decided.get(approvals[-1]["decision"], "held") if approvals else None,
            f"Independent decision: {approvals[-1]['decision']}." if approvals else "No approval is recorded.")
        verified = [j for j in jobs if j["state"] == "PUBLISHED" and not j["synthetic"] and j["platform_ref"] and j["receipt"]]
        put("publication", [item("schedule", i["intent_id"], f"{i['platform']} schedule {i['state'].lower()}, not published",
                                 "queued" if i["state"] == "PREPARED" else "cancelled", i["scheduled_at"], bool(i["synthetic"]))
                            for i in intents] +
            [item("publication", j["job_id"], f"{j['platform']} job {j['state'].lower()}", "completed" if j in verified else "held",
                  j["updated_at"], bool(j["synthetic"])) for j in jobs],
            "completed" if verified else "held" if jobs else "queued" if any(i["state"] == "PREPARED" for i in intents) else None,
            f"{len(verified)} verified publication(s)." if verified else
            "Nothing is published: live publishing is OFF and no verified receipt exists.")
        w16_row = next((r for r in family if str(r["execution_id"]) == w16), None)
        measured = snaps or w16_row
        put("performance", ([item("execution", w16, "W16 metric report", EXEC_STATE[w16_row["status"]], w16_row["created_at"], True)]
                            if w16_row else []) +
            [item("analytics", s["snapshot_id"], f"{s['period_start']} to {s['period_end']}", "completed", s["created_at"],
                  bool(s["synthetic"])) for s in snaps],
            (EXEC_STATE[w16_row["status"]] if w16_row else "completed") if measured else None,
            "Recorded observations; synthetic values are never a performance claim." if measured else
            "Performance is not reported.")
        written = [e for e in events if e["kind"] == "memory" and e["ref"]]
        put("learning", [item("proposal", x["id"], x["label"], x["state"], x["at"], True) for x in learning] +
            [item("memory", e["ref"], "content history, quarantined until reviewed", "waiting_approval", e["at"], True)
             for e in written],
            _worst([x["state"] for x in learning]) if learning else "waiting_approval" if written else None,
            f"{len(learning)} learning proposal(s); " + (f"{len(written)} memory record(s) wait for review." if written else
                                                         "no memory record was written.")
            if learning or written else "Nothing was proposed or learned from this work.")
        self._audited(p, "lineage", {"client": tid, "execution_id": str(row["execution_id"])})
        order = [k for k, _ in LINEAGE]
        return {"execution": _head(row), "root_execution_id": str((run or row)["execution_id"]),
                "nodes": [{"id": k, "label": label, **nodes[k]} for k, label in LINEAGE],
                "edges": [{"source": a, "target": b, "recorded": nodes[a]["recorded"] and nodes[b]["recorded"]}
                          for a, b in zip(order, order[1:], strict=False)],
                "missing": [k for k in order if not nodes[k]["recorded"]], "withheld": list(WITHHELD), "synthetic": True}


# ---- stored rows ----------------------------------------------------------------------------------------------------------
_HEAD = ("SELECT execution_id, tenant_id, brand_id, spec_workflow_id, status, correlation_id, created_at, updated_at,"
         " objective->>'kind' AS kind, objective->>'pipeline' AS pipeline, result->>'run_status' AS run_status,"
         " left(coalesce(result->'state'->>'selected_topic', objective->>'topic', normalized->'intent'->>'topic'), 200)"
         " AS topic, plan->>'workflow_name' AS workflow_name FROM brain_executions")
_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-")
_RANK = {"context": 0, "provided": 1, "cited": 2}


def _topic(r: dict[str, Any]) -> Any:
    """The topic a person reads. Work the platform starts itself (reading sources, checking signals, preparing a schedule)
    has a request that names ids, not a topic: there the name of the workflow is shown."""
    t = str(r["topic"] or "")
    return r["workflow_name"] or t if str(r["brand_id"]) in t or _ID.search(t) else r["topic"]


def _head(r: dict[str, Any]) -> dict[str, Any]:
    return {"execution_id": str(r["execution_id"]), "tenant_id": r["tenant_id"], "brand_id": r["brand_id"],
            "kind": "production_run" if r["kind"] == PRODUCTION else "workflow", "workflow_id": r["spec_workflow_id"],
            "pipeline": _s(r["pipeline"], 40), "status": r["status"], "run_status": _s(r["run_status"], 40),
            "state": EXEC_STATE[r["status"]] if r["status"] != "RUNNING" or not r["run_status"] else
            {"AWAITING_APPROVAL": "waiting_approval", "AWAITING_EVIDENCE": "waiting_dependency",
             "AWAITING_REVIEW": "waiting_approval", "COMPLETED": "completed", "COMPLETED_WITH_HOLDS": "held",
             "REJECTED": "held", "FAILED": "failed"}.get(r["run_status"], "running"),
            "topic": _s(_topic(r), 200), "created_at": _ts(r["created_at"]), "updated_at": _ts(r["updated_at"])}


def _relation(r: dict[str, Any], row: dict[str, Any], run: dict[str, Any] | None) -> str:
    if r["execution_id"] == row["execution_id"]:
        return "this"
    if r["kind"] == PRODUCTION:
        return "production_run"
    return "generation" if str(r["execution_id"]) == _generation_id(run) else "delegated"


def _generation_id(run: dict[str, Any] | None) -> str:
    return str(_d(_d(_d(run["result"]).get("state")).get("run")).get("execution_id") or "") if run else ""


def _stages(run: dict[str, Any] | None) -> dict[int, dict[str, Any]]:
    return {s["index"]: s for s in _l(_d(run["result"]).get("stages")) if isinstance(s, dict) and isinstance(s.get("index"), int)} \
        if run else {}


def _stage_state(stages: dict[int, dict[str, Any]], which: tuple[int, ...]) -> str | None:
    found = [STATE.get(str(stages[i].get("status")), "not_started") for i in which if i in stages]
    seen = [s for s in found if s != "not_started"]
    return _worst(seen) if seen else None


def _reason(stages: dict[int, dict[str, Any]], which: tuple[int, ...]) -> str | None:
    return next((_s(stages[i].get("reason"), 400) for i in which if i in stages and stages[i].get("reason")), None)


def _step_state(s: dict[str, Any]) -> str:
    return STEP_STATE.get(str(s.get("status")), "completed")


def _references(conn: Connection, row: dict[str, Any], scope: list[dict[str, Any]]
                ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The knowledge references of these executions, and the distinct sources behind them."""
    refs = [dict(r) for r in conn.execute(text(
        "SELECT k.execution_id, k.step_id, k.role_id, k.capability_id, k.usage, k.purpose, k.level, k.item_ref, k.item_id,"
        " k.title, k.node_path, k.source_label, k.source_kind, k.permission_basis, k.freshness, k.claim_support, k.synthetic,"
        " k.score, k.created_at, s.source_id, s.name AS source_name, s.source_type FROM knowledge_references k"
        " LEFT JOIN client_intelligence_items i ON k.level = 'client' AND i.tenant_id = k.tenant_id AND"
        " CAST(i.item_id AS text) = k.item_id"
        " LEFT JOIN knowledge_sources s ON s.source_id = i.source_id AND s.tenant_id = k.tenant_id"
        " WHERE k.tenant_id=:t AND k.brand_id=:b AND k.execution_id = ANY(:e) ORDER BY k.created_at, k.step_id, k.item_ref"
        " LIMIT :n"), {"t": row["tenant_id"], "b": row["brand_id"], "e": [r["execution_id"] for r in scope],
                       "n": MAX_REFS}).mappings()]
    sources: dict[str, dict[str, Any]] = {}
    for r in refs:
        key = str(r["source_id"]) if r["source_id"] else f"{r['level']}:{r['source_label'] or r['source_kind'] or 'unlabelled'}"
        s = sources.setdefault(key, {
            "source_ref": key[:260], "label": _s(r["source_name"] or r["source_label"], 200), "level": r["level"],
            "kind": _s(r["source_type"] or r["source_kind"], 64), "permission_basis": r["permission_basis"],
            "freshness": r["freshness"], "synthetic": bool(r["synthetic"]), "items": set()})
        s["items"].add(r["item_ref"])
    for ex in scope:  # the research workflows name the sources they admitted
        for s in _l(_d(ex["result"]).get("sources")) if ex["spec_workflow_id"] in ("W02", "W03") else []:
            if isinstance(s, dict) and s.get("source_id"):
                sources.setdefault(str(s["source_id"])[:200], {
                    "source_ref": str(s["source_id"])[:200], "label": _s(s.get("connector_id") or s["source_id"], 200),
                    "level": "research", "kind": _s(s.get("category"), 64), "permission_basis": _s(s.get("status"), 64),
                    "freshness": None, "synthetic": bool(s.get("synthetic", True)), "items": set()})
    out = [{**{k: r[k] for k in ("step_id", "role_id", "capability_id", "usage", "purpose", "level", "item_ref", "item_id",
                                 "node_path", "source_label", "permission_basis", "freshness", "claim_support", "synthetic",
                                 "score")},
            "execution_id": str(r["execution_id"]), "created_at": _ts(r["created_at"]),
            "title": None if r["level"] == "shared" else r["title"]}  # shared content may come from another client
           for r in refs]
    return out, [{**s, "items": len(s["items"])} for s in sources.values()]


def _events(conn: Connection, scope: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Policy, memory and proposal events, reduced to ids and codes."""
    out = []
    for e in conn.execute(text(
            "SELECT event_id, execution_id, kind, role_id, capability_id, payload, created_at FROM brain_execution_events"
            " WHERE tenant_id=:t AND execution_id = ANY(:e) AND (kind IN ('policy','memory') OR (kind = 'routing' AND"
            " (payload ? 'routing_proposal' OR payload ? 'proposed_annex'))) ORDER BY event_id LIMIT :n"),
            {"t": scope[0]["tenant_id"], "e": [r["execution_id"] for r in scope], "n": SCAN}).mappings():
        pl = _d(e["payload"])
        pid = pl.get("routing_proposal") or pl.get("proposed_annex")
        claims = _d(pl.get("summary")) if e["kind"] == "policy" and "claims_pipeline_sha256" in pl else {}
        out.append({
            "kind": e["kind"], "id": f"{e['execution_id']}:{e['event_id']}", "at": e["created_at"], "ref": _s(pl.get("memory_item_id"), 64),
            "claims": {k: v for k, v in claims.items() if isinstance(v, int)},
            "proposal": {"kind": "annex" if pl.get("proposed_annex") else "supporting", "id": _s(pid, 80),
                         "label": f"{e['role_id']} {e['capability_id']}", "status": _s(pl.get("proposal_status"), 60),
                         "state": "waiting_approval", "at": _ts(e["created_at"])} if pid else None})
    return out


def _providers(conn: Connection, row: dict[str, Any], scope: list[dict[str, Any]]) -> list[dict[str, Any]]:
    run = next((r for r in scope if r["kind"] == PRODUCTION), None)
    keys = [str(r["execution_id"]) for r in scope] + ([] if run else [row["correlation_id"]])
    held = [u for u in (_uuid(_d(s).get("reservation_id")) for r in scope for s in _l(r["steps"])) if u]
    return [{"request_id": str(r["request_id"]), "provider_id": r["provider_id"], "operation": r["operation"],
             "model_id": r["model_id"], "state": r["state"], "attempts": r["attempts"], "error_kind": r["error_kind"],
             "cost_microcredits": r["cost_microcredits"], "synthetic": bool(r["synthetic"]), "created_at": _ts(r["created_at"])}
            for r in conn.execute(text(
                "SELECT * FROM provider_requests WHERE tenant_id=:t AND (brand_id IS NULL OR brand_id=:b) AND"
                " (correlation_id = ANY(:k) OR reservation_id = ANY(:r) OR"
                " starts_with(correlation_id, coalesce(CAST(:p AS text), '-'))) ORDER BY created_at LIMIT 200"),
                {"t": row["tenant_id"], "b": row["brand_id"], "k": keys, "r": held,
                 "p": f"prod-{str(run['execution_id'])[:8]}-" if run else None}).mappings()]


def _learning(conn: Connection, row: dict[str, Any], scope: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Learning proposals that cite one of these executions as their source or as the content they measured."""
    states = {"ACTIVE": "completed", "REJECTED": "cancelled", "ROLLED_BACK": "cancelled", "SUPERSEDED": "completed",
              "HELD": "held"}
    return [{"kind": "learning", "id": str(r["proposal_id"]), "label": f"{r['kind']} v{r['version']}", "status": r["status"],
             "state": states.get(r["status"], "waiting_approval"), "at": _ts(r["proposed_at"])}
            for r in conn.execute(text(
                "SELECT proposal_id, kind, version, status, proposed_at FROM learning_proposals WHERE tenant_id=:t AND"
                " brand_id=:b AND (payload->'source'->>'execution_id' = ANY(:e) OR"
                " payload->'source'->'measured_content_execution_ids' ?| :e OR payload->'source'->'source_execution_ids' ?| :e)"
                " ORDER BY proposed_at LIMIT 50"),
                {"t": row["tenant_id"], "b": row["brand_id"], "e": [str(r["execution_id"]) for r in scope]}).mappings()]


def _checks(scope: list[dict[str, Any]], stages: dict[int, dict[str, Any]], events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for i in sorted(CHECK_STAGES & set(stages)):
        s = stages[i]
        out.append({"id": f"stage:{i}", "name": _s(s.get("name"), 120), "status": str(s.get("status")),
                    "state": STATE.get(str(s.get("status")), "not_started"), "reason": _s(s.get("reason"))})
    for r in scope:
        for s in _l(r["steps"]):
            if _d(s).get("capability_id") in REVIEW_CAPS:
                f = _d(s.get("failure"))
                out.append({"id": f"{r['execution_id']}:{s.get('step_id')}", "name": f"{s['capability_id']} review",
                            "status": str(s.get("status")), "state": _step_state(s), "reason": _s(f.get("code") or f.get("failure_class"))})
    for e in events:
        if e["claims"]:
            c = e["claims"]
            bad = c.get("blocks", 0) + c.get("prohibited", 0) + c.get("contradicted", 0)
            out.append({"id": e["id"], "name": "Claim check", "status": "HELD" if bad or c.get("holds") else "PASS",
                        "state": "held" if bad or c.get("holds") else "completed",
                        "reason": ", ".join(f"{k} {v}" for k, v in sorted(c.items()) if v) or "no claims"})
    return out


__all__ = ["LINEAGE", "WITHHELD", "BrainMonitor"]
