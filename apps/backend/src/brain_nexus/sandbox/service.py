"""Sandbox service (PROTOTYPE): deterministic synthetic data + mock providers only.

All scope authority comes from the authenticated principal. All provider use goes
through ProviderGateway (mock only, synthetic cap). No live side effects.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import socket
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.config.settings import Settings
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.core import audit
from brain_nexus.core import approval_subjects
from brain_nexus.core.access_scope import ASKED, READING, whole_client
from brain_nexus.core.authz import WHOLE_BRAND, AuthError, DevTokenAuthenticator, Principal, is_client, property_in_scope, require_role
from brain_nexus.core.build_info import running_build
from brain_nexus.core.clients import BRAND_REQUIRED, is_client_person, is_platform_admin, operator_tenant
from brain_nexus.core.contracts import EventStatus, Scope, format_utc, utc_now_ms
from brain_nexus.core.separation import SELF_APPROVAL, SELF_APPROVAL_MESSAGE, is_self_decision, separation_state
from brain_nexus.infra.db import Database
from brain_nexus.memory import revocation
from brain_nexus.publishing import urgent
from brain_nexus.sandbox.api_state import ApiState
from brain_nexus.sandbox.models import (
    AgentItem,
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ApprovalItem,
    AuditItem,
    BrandItem,
    CalendarSlot,
    ChannelItem,
    ContentRequestCreate,
    ContentRequestCreated,
    ContentRequestOut,
    MediaMetadata,
    ReceiptItem,
    SpendProviderItem,
    SpendResponse,
    StepItem,
    WorkflowExecutionItem,
)

LOG = logging.getLogger("brain_nexus.sandbox")


def _could_not_run(what: str, e: Exception) -> SandboxError:
    """The caller learns whether the workflow server is away or something else failed; the log keeps the whole cause."""
    from brain_nexus.workflows.worker import WorkflowServerUnreachable

    LOG.error("%s could not run: %s", what, type(e).__name__, exc_info=e, extra={"event": "workflow_unavailable"})
    why = "the workflow server does not answer" if isinstance(e, WorkflowServerUnreachable) else type(e).__name__
    return SandboxError(503, "WORKFLOW_UNAVAILABLE", f"{what} could not run: {why}", retryable=True)


OFF_PLATFORMS = [
    ("instagram", "Instagram"),
    ("facebook", "Facebook"),
    ("x", "X"),
    ("linkedin", "LinkedIn"),
    ("telegram", "Telegram"),
    ("tiktok", "TikTok"),
    ("pinterest", "Pinterest"),
    ("threads", "Threads"),
]
PLANNING_PLATFORMS = {"whatsapp", "youtube"}

AGENTS = [
    ("content_writer", "Content writer", ["draft.copy", "draft.outline"], ["mock_provider", "prompt_registry"]),
    ("brand_editor", "Brand editor", ["review.tone", "review.brand_fit"], ["mock_provider", "brand_memory"]),
    ("fact_checker", "Fact checker", ["review.claims", "review.sources"], ["prompt_registry"]),
    ("sandbox_reviewer", "Sandbox reviewer", ["review.queue", "approval.request"], ["approval_queue"]),
    ("media_producer", "Media producer", ["media.image", "media.asset"], ["mock_provider", "sandbox_store"]),
]



CLIENT_ROLES = frozenset({"client_viewer"})  # client audience: approved W19 subset only

class SandboxError(Exception):
    def __init__(self, status: int, error_code: str, message: str, *, retryable: bool = False,
                 details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status = status
        self.error_code = error_code
        self.message = message
        self.retryable = retryable
        self.details = details


def platform_only(p: Principal, why: str = "this is about the installation itself and is kept by the platform team", *,
                  also: str | None = None) -> Principal:
    """Mission 45: what the installation itself is made of (its accounts, credentials, addresses, limits, workers, incidents) is
    for the administrators of the platform; a person's own data stays theirs. Everybody else is refused here, in the server,
    before anything is read. ``also="tools"``: a development token too, which is not a person; ``also="team"``: that, and
    whoever is signed in for the platform itself."""
    if not (is_platform_admin(p) or (also and p.session_id is None) or (also == "team" and p.scope.tenant_id == operator_tenant())):
        raise SandboxError(403, "PLATFORM_ONLY", why)
    return p


class _DecisionRefusedAudited(Exception):
    """Internal (Mission 39 lane H): a ``core.approval_decision`` refusal, audited after the rollback."""

    def __init__(self, row: dict[str, Any], refusal: Any):
        super().__init__(refusal.code)
        self.row, self.refusal = row, refusal


class _SelfDecisionRefused(Exception):
    """Internal: raised inside the decision transaction (rolled back, so the row is unchanged); the refusal is then
    audited in its own transaction, as the W24 claim conflict is."""

    def __init__(self, row: dict[str, Any]):
        super().__init__(SELF_APPROVAL)
        self.row = row


def _sha256_json(obj: Any) -> str:
    import json

    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _port_open(host: str, port: int, timeout: float = 0.2) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def channels_for_brand(brand_id: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for i in range(1, 8):
        rows.append({
            "channel_id": f"{brand_id}-whatsapp-{i}", "brand_id": brand_id, "platform": "whatsapp",
            "label": f"WhatsApp channel {i}", "planning_scope": True, "live_enabled": False,
            "state": "PLANNING_SCOPE_LIVE_OFF", "synthetic": True,
        })
    for i in range(1, 4):
        rows.append({
            "channel_id": f"{brand_id}-youtube-{i}", "brand_id": brand_id, "platform": "youtube",
            "label": f"YouTube channel {i}", "planning_scope": True, "live_enabled": False,
            "state": "PLANNING_SCOPE_LIVE_OFF", "synthetic": True,
        })
    for platform, label in OFF_PLATFORMS:
        rows.append({
            "channel_id": f"{brand_id}-{platform}", "brand_id": brand_id, "platform": platform,
            "label": label, "planning_scope": False, "live_enabled": False,
            "state": "OFF", "synthetic": True,
        })
    rows.append({
        "channel_id": f"{brand_id}-website", "brand_id": brand_id, "platform": "website",
        "label": "Website / website builder", "planning_scope": False, "live_enabled": False,
        "state": "PENDING_OWNER_DECISION", "synthetic": True,
    })
    return rows


class SandboxState:
    """The state FILE of an older installation (``BN_SANDBOX_STATE_FILE``; ``./dev.sh`` uses the git-ignored
    ``.local/data/sandbox_state.json``). Since Mission 45 the API keeps all this in the database
    (``sandbox.api_state.ApiState``) and only takes such a file over; it no longer writes one. The class also writes the
    file of ``scripts/sandbox_db.py import-state``. An unreadable file stops start-up instead of being overwritten.
    """

    VERSION = 1

    def __init__(self, path: str | None = None) -> None:
        self.lock = threading.RLock()
        self.idempotency: dict[tuple[str, str, str], tuple[str, int, dict[str, Any]]] = {}
        self.requests: dict[str, dict[str, Any]] = {}
        self.assets: dict[str, dict[str, Any]] = {}
        self.receipts: dict[str, dict[str, Any]] = {}
        self.workflows: list[dict[str, Any]] = []
        self.path = Path(path) if path else None
        if self.path is not None and self.path.is_file():
            self._load()

    @staticmethod
    def _encode(o: Any) -> Any:
        if isinstance(o, datetime):  # e.g. receipt created_at; restored by _decode
            return {"$datetime": o.isoformat()}
        raise TypeError(f"sandbox state: cannot store {type(o).__name__}")

    @staticmethod
    def _decode(d: dict[str, Any]) -> Any:
        if len(d) == 1 and "$datetime" in d:
            return datetime.fromisoformat(d["$datetime"])
        return d

    def _load(self) -> None:
        assert self.path is not None
        data = json.loads(self.path.read_text(encoding="utf-8"), object_hook=self._decode)
        if data.get("version") != self.VERSION:
            raise RuntimeError(f"unsupported sandbox state file version in {self.path}")
        self.requests = data["requests"]
        self.assets = data["assets"]
        self.receipts = data["receipts"]
        self.workflows = data["workflows"]
        self.idempotency = {(i["tenant_id"], i["operation"], i["key"]): (i["body_sha256"], i["status"], i["body"])
                            for i in data["idempotency"]}

    def save(self) -> None:
        if self.path is None:
            return
        with self.lock:
            data = {
                "version": self.VERSION, "synthetic": True,
                "requests": self.requests, "assets": self.assets, "receipts": self.receipts,
                "workflows": self.workflows,
                "idempotency": [{"tenant_id": t, "operation": o, "key": k, "body_sha256": v[0], "status": v[1],
                                 "body": v[2]} for (t, o, k), v in self.idempotency.items()],
            }
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            # Serialise before touching the file: a failure leaves the previous file intact.
            tmp.write_text(json.dumps(data, sort_keys=True, default=self._encode), encoding="utf-8")
            os.replace(tmp, self.path)


def whole_brand(p: Principal) -> None:
    """``core.clients.require_whole_brand`` for what is decided in a router."""
    if not property_in_scope(p, None):
        raise SandboxError(403, "SCOPE_DENIED", WHOLE_BRAND)


class SandboxService:
    def __init__(self, settings: Settings, db: Database, authn: DevTokenAuthenticator):
        self.settings = settings
        self.db = db
        self.authn = authn
        self.state = ApiState(db, settings.sandbox_state_file)
        self._brain = None

    @property
    def brain(self):
        """Central Brain V1 (sandbox). Created on first use; loads the pinned registry snapshot."""
        if self._brain is None:
            from brain_nexus.agents.central_brain.service import CentralBrain

            self._brain = CentralBrain(self.db, self.settings)
        return self._brain

    # ---- auth / errors -------------------------------------------------------------
    def principal(self, authorization: str | None, *, client_ok: bool = False) -> Principal:
        """Authenticate. A client principal (``client_viewer``; the most restrictive role wins, as in W19) may
        only use endpoints that opt in with ``client_ok`` (its context and the approved W19 cockpit view):
        every other endpoint serves internal records (executions, step outputs, approvals, audit)."""
        # ---- Batch 7 lane B: session-cookie principal resolution (staging/production: session only) ----
        from brain_nexus.sandbox.auth_router import session_principal
        # Mission 38 lane A: in-process automation_runner workload session (worker activity only; an HTTP request
        # never runs inside one, so this returns None for every network caller). See runner_identity.
        from brain_nexus.workflows.automation.runner_identity import workload_principal

        READING.set(None)  # Mission 45: set again below when this request reads with chosen access
        p = workload_principal(authorization)
        if p is not None:
            from brain_nexus.core.rate_limit import note_authenticated

            note_authenticated()  # Mission 40 recovery: a live in-process runner session is a verified credential
            return p
        p = session_principal(self, authorization)
        # ---- end Batch 7 lane B ----
        session = p is not None
        if p is None:
            try:
                p = self.authn.authenticate(authorization)
            except AuthError as e:
                raise SandboxError(401, e.code.value, e.message) from e
        from brain_nexus.core.access_refusals import note_person

        note_person(p)  # Mission 45 (O46): a refusal further down is counted for this person
        reading = None
        if session or p.rostered:  # Mission 38 lane E: the client team roster can only narrow an OIDC session
            from brain_nexus.core.clients import ClientError
            from brain_nexus.core.team import narrowed

            try:
                p, reading = narrowed(self.db, p, ASKED.get())
            except ClientError as e:
                raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        # Mission 38 lane H: tenant/brand in the request's structured-log context (ids only; config/logs.py).
        from brain_nexus.config.logs import bind as _bind_log_context

        _bind_log_context(tenant_id=p.scope.tenant_id, brand_id=p.scope.brand_id)
        # Mission 40 recovery: the presented credential is genuine; the rate limiter may give it its own bucket
        # (a client principal on a non-client endpoint is still authenticated: the 403 below is authorization).
        from brain_nexus.core.rate_limit import note_authenticated

        note_authenticated()
        if not client_ok and p.roles & CLIENT_ROLES:
            raise SandboxError(403, "FORBIDDEN", "a client principal may only read the approved cockpit view")
        from brain_nexus.core.client_read import narrow
        from brain_nexus.core.clients import ClientError

        try:  # Mission 43: a platform administrator reading one client (only on routers that declare client_scope)
            p = narrow(self.db, self.settings, p)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message) from None
        READING.set(reading)  # from here on the database shows this request only the granted brands and properties
        return p

    def _require_scope(self, p: Principal, tenant_id: str | None, brand_id: str | None,
                       property_id: str | None = None) -> None:
        s = p.scope
        if tenant_id is not None and tenant_id != s.tenant_id:
            raise SandboxError(403, "SCOPE_DENIED", "tenant is outside the authenticated scope")
        if s.brand_id is not None and brand_id is not None and brand_id != s.brand_id:
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        if s.property_id is not None and property_id is not None and property_id != s.property_id:
            raise SandboxError(403, "SCOPE_DENIED", "property is outside the authenticated scope")
        if p.brands is not None and not self._granted(p, brand_id, property_id):
            raise SandboxError(403, "SCOPE_DENIED", "this record is outside your access")

    @staticmethod
    def _granted(p: Principal, brand_id: str | None, property_id: str | None = None) -> bool:
        """Mission 45: a record that is not in the database, for a person with chosen access."""
        return p.brands is None or brand_id in p.brands or property_id in (p.properties or ())

    # ---- idempotency ---------------------------------------------------------------
    def _check_idem(self, p: Principal, op: str, key: str, body_hash: str):
        rec = self.state.replay(p.scope.tenant_id, op, key)
        if rec is None:
            return None
        if rec[0] != body_hash:
            raise SandboxError(409, "IDEMPOTENCY_CONFLICT", "idempotency key reused with a different request")
        return rec[1], rec[2]

    def _save_idem(self, p: Principal, op: str, key: str, body_hash: str, status: int, body: dict) -> None:
        self.state.remember(p.scope.tenant_id, op, key, body_hash, status, body)

    # ---- helpers -------------------------------------------------------------------
    def _brands_in_scope(self, conn: Connection, p: Principal) -> list[dict[str, Any]]:
        rows = conn.execute(text("SELECT brand_id, tenant_id, name FROM brands WHERE tenant_id=:t ORDER BY brand_id"),
                            {"t": p.scope.tenant_id}).mappings().all()
        out = [dict(r) for r in rows if p.scope.brand_id is None or r["brand_id"] == p.scope.brand_id]
        return out

    def _properties_in_scope(self, conn: Connection, p: Principal, brand_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(text("SELECT property_id, brand_id, slug, risk_class FROM properties WHERE tenant_id=:t"
                                 " AND brand_id=:b ORDER BY property_id"),
                            {"t": p.scope.tenant_id, "b": brand_id}).mappings().all()
        return [dict(r) for r in rows
                if p.scope.property_id is None or r["property_id"] == p.scope.property_id]

    def _regulated(self, conn: Connection, property_id: str | None) -> bool:
        if property_id is None:
            return False
        row = conn.execute(text("SELECT slug, risk_class FROM properties WHERE property_id=:p"),
                           {"p": property_id}).first()
        if row is None:
            return False
        return row[1] == "REGULATED" or row[0] in self.settings.regulated_properties

    # ---- endpoints -----------------------------------------------------------------
    def worker_probe(self):
        """Mission 40 recovery: the real worker heartbeat (Temporal's poller list in queue mode), cached per service."""
        probe = getattr(self, "_worker_probe", None)
        if probe is None:
            from brain_nexus.workflows.worker_heartbeat import HeartbeatProbe

            probe = self._worker_probe = HeartbeatProbe()
        return probe

    def system_health(self, *, workers: bool = True) -> dict[str, Any]:
        """``workers=False`` (``/readyz``) skips the worker probe: readiness is database + Temporal only."""
        db_ok = "ok"
        try:
            with self.db.scoped("sandbox-health", None) as conn:
                conn.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001 - health reports failure, never raises
            db_ok = "unavailable"
        rc = self.settings.runtime
        if rc is None:  # settings built without the central loader (unit tests)
            from brain_nexus.config.settings import load_runtime_config

            rc = load_runtime_config()
        temporal_ok = _port_open(*rc.temporal_host_port())
        objectstore_ok = _port_open(*rc.objectstore_host_port())
        watchdog_ok = _port_open(*rc.watchdog_host_port())
        status = "ok" if db_ok == "ok" and temporal_ok and objectstore_ok else "degraded"
        heartbeat, alive = self.worker_probe().read() if workers else ("not checked", None)
        if alive is False:  # queue dispatch and a worker queue nobody polls: workflow requests cannot run
            status = "degraded"
        return {
            "status": status, "service": "backend-prototype", "synthetic": True,
            "checked_at": format_utc(utc_now_ms()), "database": db_ok,
            "temporal": "ok" if temporal_ok else "unavailable",
            "objectstore": "ok" if objectstore_ok else "unavailable",
            "worker_heartbeat": heartbeat,
            "watchdog_last_seen": format_utc(utc_now_ms()) if watchdog_ok else None,
            "production": "HOLD", "live_publishing": False, "paid_usage": False, "spend_cap_minor": 0,
        }

    def context(self, p: Principal) -> dict[str, Any]:
        scopes: list[Scope] = []
        with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            brands = self._brands_in_scope(conn, p)
            for b in brands:
                props = self._properties_in_scope(conn, p, b["brand_id"])
                if p.scope.brand_id == b["brand_id"] and p.scope.property_id:
                    props = [x for x in props if x["property_id"] == p.scope.property_id]
                for prop in props:
                    scopes.append(Scope(tenant_id=p.scope.tenant_id, brand_id=b["brand_id"],
                                        property_id=prop["property_id"]))
                if not props:
                    scopes.append(Scope(tenant_id=p.scope.tenant_id, brand_id=b["brand_id"], property_id=None))
        if not scopes:
            scopes.append(p.scope)
        return {"actor_id": p.actor_id, "roles": sorted(p.roles), "scopes": scopes, "limited_to_property": p.scope.property_id, "build": running_build(), "synthetic": True}

    def brands(self, p: Principal) -> list[dict[str, Any]]:
        out = []
        with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            for b in self._brands_in_scope(conn, p):
                with self.db.scoped(p.scope.tenant_id, b["brand_id"]) as bconn:
                    count = bconn.execute(text("SELECT count(*) FROM memory_items WHERE brand_id=:b"),
                                          {"b": b["brand_id"]}).scalar_one()
                out.append({
                    "brand_id": b["brand_id"], "tenant_id": b["tenant_id"], "name": b["name"],
                    "voice_summary": f"Synthetic sandbox voice for {b['name']} (no client data).",
                    "memory_item_count": int(count), "synthetic": True,
                })
        return out

    def channels(self, p: Principal) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            for b in self._brands_in_scope(conn, p):
                out.extend(channels_for_brand(b["brand_id"]))
        return out

    def list_workflows(self, p: Principal) -> list[dict[str, Any]]:
        out = []
        for wf in self.state.all("workflow", p.scope.tenant_id, p.scope.brand_id):
            if p.scope.brand_id is not None and wf["brand_id"] != p.scope.brand_id:
                continue
            if not self._granted(p, wf["brand_id"]):
                continue
            out.append({k: v for k, v in wf.items() if k not in {"tenant_id", "brand_id"}})
        return out

    def list_agents(self, p: Principal) -> list[dict[str, Any]]:
        return [{
            "role_id": role, "name": name, "capabilities": caps, "tools": tools,
            "status": "SANDBOX_AVAILABLE", "last_run": None, "synthetic": True,
        } for role, name, caps, tools in AGENTS]

    def _approval_row_to_item(self, conn: Connection, row: dict[str, Any]) -> dict[str, Any]:
        subject = row["subject_ref"] or ""
        signal = "signal" in subject.lower()
        regulated = signal or row["risk_class"] == "regulated" or self._regulated(conn, row["property_id"])
        kind = "signal" if signal else ("regulated" if regulated else "content")
        hold_reason = "SIGNAL_HOLD" if signal else "REVOKED_BY_POLICY" if row["decision"] == "REVOKED" else (
            "REGULATED_APPROVAL_REQUIRED" if (regulated and row["decision"] == "PENDING") else None)
        return {
            "approval_id": str(row["approval_id"]), "brand_id": row["brand_id"],
            "property_id": row["property_id"], "subject_ref": subject, "title": subject,
            "asset_hash": row["asset_sha256"], "kind": kind, "regulated": regulated,
            "hold_reason": hold_reason, "decision": row["decision"],
            "approver_id": row["approver_id"], "approver_kind": row.get("approver_kind"),
            "note": row.get("decision_note"), "requested_at": format_utc(row["created_at"]),
            "revoked_reason": row.get("revoked_reason"),
            # Batch 4 lane A: read-time separation-of-duties view (R16-02); stored rows are never changed.
            "separation_of_duties": separation_state(row.get("author_id"), row["approver_id"]),
            "content_version": int(row.get("content_version") or 1),  # Mission 39 lane H
            "synthetic": True,
        }

    def list_approvals(self, p: Principal) -> list[dict[str, Any]]:
        out = []
        with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            rows = conn.execute(text(
                "SELECT approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id,"
                " approver_id, approver_role, approver_human, risk_class, level, decision, source, synthetic,"
                " expires_at, created_at, approver_kind, decision_note, revoked_reason, content_version FROM approvals"
                " ORDER BY created_at, approval_id"
            )).mappings().all()
            brands = {b["brand_id"]: b["name"] for b in self._brands_in_scope(conn, p)}
            pages = dict(conn.execute(text("SELECT property_id, name FROM properties WHERE tenant_id=:t"),
                                      {"t": p.scope.tenant_id}).tuples().all())
            for r in rows:
                if p.scope.brand_id is not None and r["brand_id"] != p.scope.brand_id:
                    continue
                if p.scope.property_id is not None and r["property_id"] not in (None, p.scope.property_id):
                    continue
                item = self._approval_row_to_item(conn, dict(r))
                item["viewer_is_author"] = is_self_decision(r["author_id"], p.actor_id)  # Batch 4 lane A
                item["brand_name"], item["property_name"] = brands.get(r["brand_id"]), pages.get(r["property_id"])
                out.append(item)
            approval_subjects.groups(conn, p.scope.tenant_id, out)  # Mission 44: what each one is about
            if is_client(p):  # the record of a working step is for the people who decide, not for a reader of the client
                for i in out:
                    if i["group"] == "working_step" and i["about"]:
                        i["about"]["words"] = None
            ends = urgent.until(conn, p.scope.tenant_id, [i["approval_id"] for i in out if i["decision"] == "PENDING"])
        for i in out:
            i["urgent_until"] = ends.get(i["approval_id"])
        return out

    def approval_rights(self, p: Principal, items: list[dict[str, Any]]) -> dict[str, Any]:
        """Mission 45: for each approval of a page, whether the caller may decide it, by the rules of the decision itself."""
        from brain_nexus.core.approval_decision import is_decider, why_not_all, why_not_publish
        from brain_nexus.core.work_people import deciding

        tid, may = p.scope.tenant_id, is_decider(p)
        with self.db.scoped(tid, p.scope.brand_id) as conn:
            rows = [dict(r) for r in conn.execute(text(
                "SELECT approval_id, tenant_id, brand_id, subject_ref, author_id, content_version FROM approvals"
                " WHERE tenant_id = :t AND approval_id = ANY(:a)"),
                {"t": tid, "a": [uuid.UUID(i["approval_id"]) for i in items if i["decision"] == "PENDING"]}).mappings()]
            why = why_not_all(conn, p, tid, rows)
        for i in items:  # an approval decided or withdrawn since the list was read is closed
            i["why_not"] = why.get(i["approval_id"], "CLOSED") if i["decision"] == "PENDING" else "CLOSED"
            i["why_not_publish"] = why_not_publish(p, i["why_not"])
        return deciding(self.db, p, tid, p.scope.brand_id, may=may, about=lambda: why)

    def stopped_approvals(self, p: Principal, items: list[dict[str, Any]]) -> int:
        """How many of the pending requests belong to a piece whose work stopped (Mission 46), counted as the content list counts it."""
        from brain_nexus.core import content_index
        from brain_nexus.core.access_scope import whole_client
        from brain_nexus.core.content_items import ContentCenter

        tid = p.scope.tenant_id
        asked = [i["about"]["content_id"] for i in items if i["decision"] == "PENDING" and i["about"]["content_id"]
                 and not i["subject_ref"].startswith("native:")]
        if not asked:
            return 0
        with whole_client():  # the index is kept for the whole client; ``asked`` is what this person may see
            content_index.refresh(ContentCenter(self.db, self.settings), tid)
        with self.db.scoped(tid) as conn:
            stopped = set(conn.execute(text("SELECT content_id FROM content_index WHERE tenant_id = :t AND content_id = ANY(:c)"
                                            " AND status IN ('held', 'failed', 'cancelled')"), {"t": tid, "c": asked}).scalars())
        return sum(1 for c in asked if c in stopped)

    def approval_previews(self, p: Principal, items: list[dict[str, Any]]) -> None:
        from brain_nexus.core.content_items import ContentCenter

        approval_subjects.previews(ContentCenter(self.db, self.settings), p, p.scope.tenant_id, p.scope.brand_id, items)

    def decide_approval(self, p: Principal, approval_id: str, body: ApprovalDecisionRequest,
                        correlation_id: str | None = None) -> dict[str, Any]:
        """The one place a human approval decision is recorded (every subject kind: legacy sandbox content,
        workflow ``task:`` approvals and Central Brain ``brain:`` outputs). The author can never decide its own
        submission (R16-02, ``core.separation``); the refusal changes nothing and is audited."""
        from brain_nexus.core import approval_decision as AD

        if not p.roles & AD.DECIDER_ROLES:  # Mission 39 lane H: sandbox_approver or financial_reviewer
            raise SandboxError(403, "FORBIDDEN", "only an approver or a financial reviewer can decide this")
        try:
            out = self._decide_approval(p, approval_id, body, correlation_id)
        except _SelfDecisionRefused as e:
            self._audit_decision_refused(p, e.row, SELF_APPROVAL, body, correlation_id)
            raise SandboxError(409, SELF_APPROVAL, SELF_APPROVAL_MESSAGE) from None
        except _DecisionRefusedAudited as e:  # Mission 39 lane H: every independent-approval refusal is audited
            self._audit_decision_refused(p, e.row, e.refusal.code, body, correlation_id)
            raise SandboxError(e.refusal.status, e.refusal.code, e.refusal.message, details=e.refusal.details) from None
        if out["decision"] != "PENDING":  # Mission 43: an automated run goes on by itself
            from brain_nexus.core import piece_control
            from brain_nexus.workflows.automation.continuation import after_decision

            after_decision(self.db, p.scope.tenant_id, out["approval_id"])
            piece_control.after_decision(self.db, self.settings, p.scope.tenant_id, out["approval_id"])  # Mission 45
        return out

    def _decide_approval(self, p: Principal, approval_id: str, body: ApprovalDecisionRequest,
                         correlation_id: str | None = None) -> dict[str, Any]:
        with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            row = conn.execute(text(
                "SELECT approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id,"
                " approver_id, approver_role, approver_human, risk_class, level, decision, source, synthetic,"
                " expires_at, created_at, approver_kind, decision_note, content_version FROM approvals"
                " WHERE approval_id=:a FOR UPDATE"
            ), {"a": uuid.UUID(approval_id)} if _is_uuid(approval_id) else {"a": approval_id}).mappings().first()
            if row is None:
                raise SandboxError(404, "NOT_FOUND", "approval not found")
            self._require_scope(p, row["tenant_id"], row["brand_id"], row["property_id"])
            subject = row["subject_ref"] or ""
            if row["decision"] == "REVOKED":
                raise SandboxError(409, "APPROVAL_REVOKED", "this approval was withdrawn: a newer version replaces it, the"
                                                          " piece was stopped or the brand policy changed")
            # M38 lane I: a tombstone outlives a restore that rolled this row back; a held derived package (built
            # from a revoked memory source / approval / consent) cannot be approved either.
            blocked = revocation.approval_block_db(self.db, row["tenant_id"], row["brand_id"], row["approval_id"])
            if blocked == "APPROVAL_REVOKED":
                raise SandboxError(409, "APPROVAL_REVOKED", "this approval was revoked (tombstoned); the content needs"
                                                          " a new draft and review")
            if blocked:
                raise SandboxError(409, "DERIVED_FROM_REVOKED", "this content was built from a revoked source and is"
                                                              " held; redraft it from current sources")
            # Mission 38 manual takeover fence (QA501-Q01-02): an approval an automated run requested before a takeover
            # (or while one is active) is void, whatever the takeover transaction managed to revoke.
            from brain_nexus.core import takeover as TK

            arun = TK.automated_run_for_approval(conn, row["tenant_id"], str(row["approval_id"]))
            if arun is not None and TK.is_stale(conn, row["tenant_id"], arun["brand_id"], arun, lock="share"):
                raise SandboxError(409, "APPROVAL_FENCED", "a manual takeover voided this automated approval request;"
                                                          " the content needs a new run or a human draft")
            from brain_nexus.agents.handoff.repository import expired as handoff_expired

            if body.decision == "approve" and handoff_expired(conn, row["approval_id"]):  # Mission 45 (T03)
                raise SandboxError(409, "HANDOFF_EXPIRED", "the due date of this handoff has passed; reject it and make a new one"
                                                           " from the present sources")
            from brain_nexus.core import piece_control

            if (holder := piece_control.held_by(conn, row["tenant_id"], approval_id=row["approval_id"])) is not None:
                raise SandboxError(409, "PIECE_TAKEN_OVER", "a person has taken over this piece; it is decided after it was"
                                                            " handed back", details={"holder": holder})  # Mission 45
            if is_self_decision(row["author_id"], p.actor_id):  # every subject kind, approve and reject
                raise _SelfDecisionRefused(dict(row))
            # Batch 7 integration (R16-02): a Central Brain approval's author is the drafting agent (agent:A15), so the
            # human who requested the run is resolved server-side from the execution and can never decide it either,
            # whatever roles that actor also holds (found by the B7 lane H scenario harness).
            if subject.startswith("brain:"):
                exec_id = subject.split(":", 2)[1] if subject.count(":") >= 1 else ""
                if _is_uuid(exec_id):
                    requester = conn.execute(text(
                        "SELECT actor_id FROM brain_executions WHERE execution_id=:e"), {"e": uuid.UUID(exec_id)}).scalar()
                    if is_self_decision(requester, p.actor_id):
                        raise _SelfDecisionRefused(dict(row))
            if row["decision"] != "PENDING":  # GO/REJECTED are final; only W26 policy revokes (system action)
                raise SandboxError(409, "ALREADY_DECIDED", f"this approval is already {row['decision']}")
            if "signal" in subject.lower():
                raise SandboxError(409, "SIGNAL_HOLD", "buy/sell signal content stays HOLD and cannot be approved")
            if row["asset_sha256"] != body.asset_hash:
                raise SandboxError(409, "ASSET_HASH_MISMATCH", "asset_hash does not match the approval asset")
            # Mission 39 lane H: the single deterministic decision function (core.approval_decision) records the
            # individual sign-off and decides GO only when the independent-approval requirement is satisfied
            # (dual_independent = two distinct humans; financial reviewer; expiry; content version binding).
            from brain_nexus.core import approval_decision as AD

            try:
                out = AD.decide(conn, p, dict(row), body.decision, asset_hash=body.asset_hash,
                                content_version=body.content_version, note=body.note,
                                regulated_slugs=self.settings.regulated_properties, for_publication=body.for_publication,
                                passport_sha256=body.passport_sha256, confirmed_checks=body.confirmed_checks)
            except AD.DecisionRefused as e:
                if e.code == SELF_APPROVAL:
                    raise _SelfDecisionRefused(dict(row)) from None
                raise _DecisionRefusedAudited(dict(row), e) from None
            decision = out.decision
            if decision != "PENDING":  # Mission 45 (TR06-04): a version on trial that is clearly worse is held at once
                from brain_nexus.agents.central_brain import prompt_trials

                prompt_trials.after_decision(conn, self.settings, self.brain.registry, row["tenant_id"], row["brand_id"], row["approval_id"])
                self._audit_decided(conn, p, dict(row), decision, body.for_publication, correlation_id)
        signoffs = out.state.view()
        if decision == "PENDING":  # a sign-off was recorded; more independent approval is required
            return {"approval_id": str(row["approval_id"]), "decision": "PENDING", "approver_id": p.actor_id,
                    "approver_kind": "SANDBOX_SYNTHETIC", "receipt": None, "synthetic": True,
                    "capacity": out.capacity, "signoff_id": out.signoff_id, "signoffs": signoffs}
        if subject.startswith("brain:"):  # Central Brain output: record the human decision in brand memory
            self.brain.on_approval_decision(p, str(row["approval_id"]), decision, body.note)
        receipt = None
        if decision == "GO":
            receipt = self._create_receipt(
                tenant_id=row["tenant_id"], brand_id=row["brand_id"] or "",
                property_id=row["property_id"], platform="sandbox",
                asset_sha256=row["asset_sha256"] or "", approval_id=str(row["approval_id"]),
            )
        return {
            "approval_id": str(row["approval_id"]), "decision": decision, "approver_id": p.actor_id,
            "approver_kind": AD.PUBLICATION_KIND if body.for_publication and decision == "GO" else "SANDBOX_SYNTHETIC",
            "receipt": receipt, "synthetic": True,
            "capacity": out.capacity, "signoff_id": out.signoff_id, "signoffs": signoffs,  # Mission 39 lane H
        }

    def _audit_decided(self, conn: Any, p: Principal, row: dict[str, Any], decision: str, for_publication: bool,
                       correlation_id: str | None) -> None:
        """Mission 45: a decision that counts stands in the audit chain under the name of the person who took it, in the same
        transaction; the entry leads to the piece where the approval belongs to one."""
        aid = str(row["approval_id"])
        ref = approval_subjects.content_ids(conn, row["tenant_id"], [aid]).get(aid) or f"approval:{aid}"
        env = audit.audit_envelope(
            tenant_id=row["tenant_id"], brand_id=row["brand_id"], property_id=row["property_id"],
            actor_id=p.actor_id, event_type="approval.decided", task_id=aid, correlation_id=correlation_id or f"approval-decision:{aid}",
            idempotency_key=f"approval-decided:{aid}", payload_ref=ref, status=EventStatus.accepted)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, {
            "approval_id": aid, "decision": decision, "subject_ref": row["subject_ref"], "author_id": row["author_id"],
            "asset_sha256": row["asset_sha256"], "for_publication": for_publication, "synthetic": bool(row["synthetic"])})

    def _audit_decision_refused(self, p: Principal, row: dict[str, Any], error_code: str,
                                body: ApprovalDecisionRequest, correlation_id: str | None) -> None:
        """A refused decision is a no-op recorded in the audit chain (status ``rejected``). Fail closed: an audit
        failure propagates instead of the 409."""
        aid = str(row["approval_id"])
        corr = correlation_id or f"approval-decision:{aid}"
        env = audit.audit_envelope(
            tenant_id=row["tenant_id"], brand_id=row["brand_id"], property_id=row["property_id"],
            actor_id=p.actor_id, event_type="approval.decision_refused", task_id=aid, correlation_id=corr,
            idempotency_key=f"approval-refused:{aid}:{uuid.uuid4()}", payload_ref=f"approval:{aid}",
            status=EventStatus.rejected)
        detail = {"approval_id": aid, "error_code": error_code, "requested_decision": body.decision,
                  "subject_ref": row["subject_ref"], "author_id": row["author_id"],
                  "decision_unchanged": row["decision"], "requirement": "R16-02", "synthetic": True}
        with self.db.scoped(row["tenant_id"], row["brand_id"]) as conn:
            audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    def _create_receipt(self, *, tenant_id: str, brand_id: str, property_id: str | None, platform: str,
                        asset_sha256: str, approval_id: str | None) -> dict[str, Any]:
        rid = str(uuid.uuid4())
        rec = {
            "receipt_id": rid, "delivery_ref": f"sandbox-{rid}", "platform": platform,
            "asset_sha256": asset_sha256, "delivery": "SANDBOX_NO_EXTERNAL_CALL",
            "approval_id": approval_id, "brand_id": brand_id, "created_at": utc_now_ms(),
            "synthetic": True, "_tenant_id": tenant_id, "_property_id": property_id,
        }
        self.state.put("receipt", tenant_id, brand_id or None, rid, rec)
        return {k: v for k, v in rec.items() if not k.startswith("_")} | {
            "created_at": format_utc(rec["created_at"])}

    def list_receipts(self, p: Principal) -> list[dict[str, Any]]:
        out = []
        for rec in self.state.all("receipt", p.scope.tenant_id, p.scope.brand_id):
            if p.scope.brand_id is not None and rec["brand_id"] != p.scope.brand_id:
                continue
            if not self._granted(p, rec["brand_id"], rec["_property_id"]):
                continue
            out.append({k: v for k, v in rec.items() if not k.startswith("_")} | {
                "created_at": format_utc(rec["created_at"])})
        return out

    def _record(self, p: Principal, kind: str, key: str, name: str) -> dict[str, Any]:
        rec = self.state.get(kind, p.scope.tenant_id, p.scope.brand_id, key)
        if rec is None and self.state.exists(kind, p.scope.tenant_id, key):
            raise SandboxError(403, "SCOPE_DENIED", f"this {name} is outside the authenticated scope")
        if rec is None:
            raise SandboxError(404, "NOT_FOUND", f"{name} not found")
        return rec

    def media_metadata(self, p: Principal, asset_id: str) -> dict[str, Any]:
        asset = self._record(p, "asset", asset_id, "asset")
        self._require_scope(p, asset["tenant_id"], asset["brand_id"], asset["property_id"])
        return {k: v for k, v in asset.items() if k != "content"}

    def media_content(self, p: Principal, asset_id: str) -> tuple[bytes, str]:
        asset = self._record(p, "asset", asset_id, "asset")
        self._require_scope(p, asset["tenant_id"], asset["brand_id"], asset["property_id"])
        return asset["content"].encode("utf-8"), asset["mime"]

    def spend(self, p: Principal) -> dict[str, Any]:
        with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            accts = conn.execute(text(
                "SELECT provider_id, synthetic, cap_microcredits, reserved_microcredits, consumed_microcredits"
                " FROM spend_accounts WHERE tenant_id=:t"), {"t": p.scope.tenant_id}).mappings().all()
            denied_rows = conn.execute(text(
                "SELECT event->'detail'->>'provider_id' AS provider_id, count(*) AS n FROM audit_log"
                " WHERE tenant_id=:t AND event->'envelope'->>'event_type'='provider.denied'"
                " GROUP BY 1"), {"t": p.scope.tenant_id}).mappings().all()
        denied = {r["provider_id"]: int(r["n"]) for r in denied_rows}
        providers: list[dict[str, Any]] = []
        reserved = settled = total_denied = 0
        seen: set[str] = set()
        for a in accts:
            seen.add(a["provider_id"])
            reserved += int(a["reserved_microcredits"])
            settled += int(a["consumed_microcredits"])
            total_denied += denied.get(a["provider_id"], 0)
            providers.append({
                "provider_id": a["provider_id"], "kind": "mock" if a["synthetic"] else "real",
                "cap_microcredits": int(a["cap_microcredits"]) if a["synthetic"] else 0,
                "reserved_microcredits": int(a["reserved_microcredits"]),
                "consumed_microcredits": int(a["consumed_microcredits"]),
                "calls_denied": denied.get(a["provider_id"], 0), "synthetic": True,
            })
        for pid, kind in (("mock", "mock"), ("openai", "real")):
            if pid in seen:
                continue
            total_denied += denied.get(pid, 0)
            providers.append({
                "provider_id": pid, "kind": kind,
                "cap_microcredits": self.settings.synthetic_cap_microcredits if kind == "mock" else 0,
                "reserved_microcredits": 0, "consumed_microcredits": 0,
                "calls_denied": denied.get(pid, 0), "synthetic": True,
            })
        providers.sort(key=lambda x: x["provider_id"])
        return {
            "currency": "INR", "spend_cap_minor": 0, "real_cap_microcredits": 0,
            "reserved_microcredits": reserved, "settled_microcredits": settled,
            "denied_attempts": total_denied, "providers": providers, "synthetic": True,
        }

    def audit_rows(self, p: Principal) -> dict[str, Any]:
        # the chain is checked as a whole; the entries of other brands are left out below
        with whole_client(), self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            rows = conn.execute(text(
                "SELECT tenant_id, chain_index, event, prev_hash, record_hash, key_id, created_at"
                " FROM audit_log WHERE tenant_id=:t ORDER BY chain_index"), {"t": p.scope.tenant_id}
            ).mappings().all()
        rows = [dict(r) for r in rows]
        key = self.settings.audit_hmac_key
        if key:
            ok, reason = audit.verify_chain_keys(rows, {self.settings.audit_key_id: key})
        else:
            ok, reason = False, "audit_key_missing"
        items: list[dict[str, Any]] = []
        for r in rows:
            env = r["event"].get("envelope", {})
            if p.scope.brand_id is not None and env.get("brand_id") not in (None, p.scope.brand_id):
                continue
            if p.scope.property_id is not None and env.get("property_id") not in (None, p.scope.property_id):
                continue
            if not self._granted(p, env.get("brand_id"), env.get("property_id")):
                continue
            created = r["created_at"]
            items.append({
                "chain_index": int(r["chain_index"]),
                "created_at": format_utc(created.replace(microsecond=(created.microsecond // 1000) * 1000)),
                "event_type": env.get("event_type", ""), "actor_id": env.get("actor_id", ""),
                "correlation_id": env.get("correlation_id", ""), "brand_id": env.get("brand_id"),
                "record_hash": r["record_hash"], "key_id": r["key_id"],
            })
        return {"items": items, "next_cursor": None, "chain_valid": ok, "chain_reason": reason, "synthetic": True}

    def calendar(self, p: Principal) -> list[dict[str, Any]]:
        base = datetime(2026, 12, 19, 9, 0, 0, tzinfo=timezone.utc)
        out: list[dict[str, Any]] = []
        for ch in self.channels(p):
            if not ch["planning_scope"]:
                continue
            for i in range(2):
                at = base + timedelta(hours=i * 6 + (0 if ch["platform"] == "whatsapp" else 1))
                out.append({
                    "slot_id": f"{ch['channel_id']}-slot-{i + 1}", "brand_id": ch["brand_id"],
                    "channel_id": ch["channel_id"], "platform": ch["platform"],
                    "scheduled_at": format_utc(at), "status": "PLANNED_SYNTHETIC", "synthetic": True,
                })
        return out

    DECIDED = {"GO": "APPROVED", "REJECTED": "REJECTED", "REVOKED": "WITHDRAWN"}

    def content_requests(self, p: Principal, limit: int, offset: int) -> dict[str, Any]:
        """Lines of a list; ``content_request`` has the draft and everything else of one."""
        lines, total = self.state.request_lines(p.scope.tenant_id, p.scope.brand_id, p.brands, p.properties, limit, offset)
        items = []
        for r in lines:
            decided = self.DECIDED.get(r.pop("decision") or "")
            items.append({**r, "engine": r["engine"] or "sandbox_workflow",
                          "status": decided if decided and r["status"] == "APPROVAL_PENDING" else r["status"]})
        return {"items": items, "total": total, "next_cursor": str(offset + limit) if offset + limit < total else None, "synthetic": True}

    def content_request(self, p: Principal, request_id: str) -> dict[str, Any]:
        rec = self._record(p, "request", request_id, "content request")
        self._require_scope(p, rec["tenant_id"], rec["brand_id"], rec["property_id"])
        out = {k: v for k, v in rec.items() if k not in {"tenant_id"}}
        if out.get("approval"):  # the record keeps the moment of the order; a person may have decided since
            with self.db.scoped(rec["tenant_id"], rec["brand_id"]) as conn:
                now = conn.execute(text("SELECT decision FROM approvals WHERE approval_id = CAST(:a AS uuid)"), {"a": out["approval"]["approval_id"]}).scalar()
            if (decided := self.DECIDED.get(now or "")) is not None:
                out["approval"] = {**out["approval"], "status": decided}
                if out["status"] == "APPROVAL_PENDING":
                    out["status"] = decided
        return out

    def require_client_executable(self, tenant_id: str, brand_id: str | None = None, *, new_work: bool = True) -> None:
        """Mission 37: a suspended / archived / onboarding client starts no new execution (history stays readable)."""
        from brain_nexus.core.clients import ClientError, ClientStore

        try:
            with self.db.scoped(tenant_id) as conn:
                ClientStore.require_executable(conn, tenant_id, brand=brand_id, new_work=new_work)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message) from None

    def create_content_request(self, p: Principal, body: ContentRequestCreate, idem_key: str,
                               correlation_id: str) -> tuple[int, dict[str, Any]]:
        dumped = body.model_dump(mode="json")
        if dumped.get("engine") == "sandbox_workflow":  # keep pre-existing idempotency hashes stable
            dumped.pop("engine")
        body_hash = _sha256_json({"op": "create_content_request", "body": dumped, "actor": p.actor_id})
        lock = self.state.key_lock(p.scope.tenant_id, "create_content_request", idem_key)
        with lock:
            prior = self._check_idem(p, "create_content_request", idem_key, body_hash)
            if prior is not None:
                return prior
            self._require_scope(p, p.scope.tenant_id, body.brand_id, body.property_id)
            self.require_client_executable(p.scope.tenant_id, body.brand_id)  # Mission 37: suspended clients start nothing
            with self.db.scoped(p.scope.tenant_id, body.brand_id) as conn:
                brand = conn.execute(text("SELECT brand_id FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                                     {"b": body.brand_id, "t": p.scope.tenant_id}).first()
                if brand is None:
                    raise SandboxError(403, "SCOPE_DENIED", "brand is not available in this scope")
                if body.property_id is not None:
                    prop = conn.execute(text("SELECT property_id, brand_id FROM properties WHERE property_id=:p"),
                                        {"p": body.property_id}).first()
                    if prop is None:
                        raise SandboxError(404, "NOT_FOUND", "property not found")
                    if prop[1] != body.brand_id:
                        raise SandboxError(403, "SCOPE_DENIED", "property does not belong to the brand")
                property_risk = self._regulated(conn, body.property_id)
            if body.platform not in PLANNING_PLATFORMS:
                raise SandboxError(403, "PLATFORM_DISABLED", "platform is not in the approved planning scope")
            valid_channels = {c["channel_id"] for c in channels_for_brand(body.brand_id)}
            if body.channel_id not in valid_channels:
                raise SandboxError(404, "NOT_FOUND", "channel not found for this brand")

            if body.engine == "central_brain":
                created = self._create_via_central_brain(p, body, idem_key, correlation_id, property_risk)
                self._save_idem(p, "create_content_request", idem_key, body_hash, 202, created)
                return 202, created
            from brain_nexus.workflows.dispatch import DispatchConflict, workflow_id_for

            # Mission 37 A2 (I-2): the workflow id is derived from tenant + operation + idempotency key, so a duplicate
            # that slips past the process-local idempotency store (restart, second API replica) attaches to the same
            # Temporal run instead of executing twice; the request id is derived from it for the same reason.
            workflow_id = workflow_id_for("sandbox-content", p.scope.tenant_id, f"create_content_request:{idem_key}")
            request_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"bn-proto:content-request:{workflow_id}"))
            started = utc_now_ms()
            try:
                result = self._run_workflow(p, body, workflow_id, idem_key, body_hash)
            except SandboxError:
                raise
            except DispatchConflict as e:
                raise SandboxError(409, "IDEMPOTENCY_CONFLICT",
                                   "idempotency key reused with a different request") from e
            except Exception as e:  # noqa: BLE001 - Temporal or provider failure -> retryable error
                raise _could_not_run("sandbox workflow", e) from e
            finished = utc_now_ms()
            draft = result.get("draft") or ""
            asset_id = str(uuid.uuid4())
            sha = hashlib.sha256(draft.encode("utf-8")).hexdigest()
            asset = {
                "asset_id": asset_id, "sha256": sha, "bytes": len(draft.encode("utf-8")), "mime": "text/plain",
                "tenant_id": p.scope.tenant_id, "brand_id": body.brand_id, "property_id": body.property_id,
                "storage_key": f"sandbox/{p.scope.tenant_id}/{body.brand_id}/{asset_id}.txt",
                "synthetic": True, "content": draft,
            }
            self.state.put("asset", p.scope.tenant_id, body.brand_id, asset_id, asset)
            approval_id = result.get("approval_id")
            status = result.get("status") or "APPROVAL_PENDING"
            steps = [
                StepItem(step="reserve_spend", status="COMPLETED", started_at=started, finished_at=started,
                         agent_role="system", error_code=None).model_dump(mode="json"),
                StepItem(step="generate_draft", status="COMPLETED", started_at=started, finished_at=finished,
                         agent_role="content_writer", error_code=None).model_dump(mode="json"),
                StepItem(step="request_approval", status="COMPLETED", started_at=finished, finished_at=finished,
                         agent_role="sandbox_reviewer", error_code=None).model_dump(mode="json"),
                StepItem(step="await_sandbox_approval", status="PENDING", started_at=None, finished_at=None,
                         agent_role="sandbox_reviewer", error_code=None).model_dump(mode="json"),
            ]
            record: dict[str, Any] = {
                "request_id": request_id, "workflow_id": workflow_id, "status": status,
                "brand_id": body.brand_id, "property_id": body.property_id, "platform": body.platform,
                "channel_id": body.channel_id, "brief": body.brief, "format": body.format,
                "steps": steps, "draft": draft,
                "claim_check": {"status": "PASSED", "synthetic_claims": True, "regulated_property": property_risk,
                                "note": "sandbox deterministic claim check; synthetic, not evidence"},
                "approval": ({"approval_id": str(approval_id), "status": "PENDING",
                              "asset_hash": result.get("draft_sha256") or sha} if approval_id else None),
                "assets": [asset_id], "receipt": None,
                "metrics": {"synthetic": True, "draft_attempt": result.get("draft_attempt", 1),
                            "units_reserved": 50},
                "optimization_proposal": {"synthetic": True,
                                          "summary": "Sandbox proposal: shorten the hook and add one source link."},
                "correlation_id": correlation_id, "created_at": format_utc(finished),
                "synthetic": True, "tenant_id": p.scope.tenant_id,
            }
            self.state.put("request", p.scope.tenant_id, body.brand_id, request_id, record)
            self.state.put("workflow", p.scope.tenant_id, body.brand_id, workflow_id, {
                "id": workflow_id, "type": "ContentTaskWorkflow", "status": status, "attempt": 1,
                "started_at": format_utc(started), "closed_at": format_utc(finished),
                "synthetic": True, "tenant_id": p.scope.tenant_id, "brand_id": body.brand_id,
            })
            created = {"request_id": request_id, "workflow_id": workflow_id, "status": status, "synthetic": True}
            self._save_idem(p, "create_content_request", idem_key, body_hash, 202, created)
            return 202, created

    # ---- Central Brain V1 -------------------------------------------------------------------------
    STUDIO_STEP_NAMES = {"C018": "editorial_brief", "C096": "generate_draft", "C036": "adapt_for_channel",
                         "C034": "claims_and_compliance",
                         # W09 short video (YouTube): specs and manifests only, nothing is rendered
                         "C021": "short_script", "C022": "storyboard", "C051": "shorts_cut",
                         "C031": "captions_qa", "C056": "cover_variants", "C027": "metadata_candidate",
                         "C039": "creative_qa",
                         # W08 long-form video (YouTube): shares C022 C031 C056 C027 C039 with W09
                         "C058": "chapter_script", "C052": "longform_cut",
                         # W10 static image / carousel: specifications only, nothing is rendered
                         "C023": "visual_concept", "C026": "copy_deck", "C024": "design_spec",
                         "C033": "accessibility_qa"}
    REVIEW_CAPS = ("C034", "C039")  # final verdict step (W12/W10 provenance+rights review / W09/W08 creative QA)
    ADAPT_CAPS = ("C036", "C027")

    def _brain_call(self, fn, *args):
        from brain_nexus.agents.central_brain.context import ContextScopeError
        from brain_nexus.agents.central_brain.store import IdempotencyConflict
        from brain_nexus.publishing.calendar import CalendarError

        try:
            return fn(*args)
        except CalendarError as e:
            raise SandboxError(e.status, e.code, e.message) from e
        except ContextScopeError as e:
            raise SandboxError(e.status, e.code, e.message) from e
        except IdempotencyConflict as e:
            raise SandboxError(409, "IDEMPOTENCY_CONFLICT", str(e)) from e
        except SandboxError:
            raise
        except Exception as e:  # noqa: BLE001 - Temporal unavailable etc. -> retryable
            raise _could_not_run("central brain", e) from e

    def _create_via_central_brain(self, p: Principal, body: ContentRequestCreate, idem_key: str,
                                  correlation_id: str, property_risk: bool) -> dict[str, Any]:
        from brain_nexus.agents.central_brain.contracts import ObjectiveRequest

        req = ObjectiveRequest(objective=body.brief[:2000], brand_id=body.brand_id, property_id=body.property_id,
                               platform=body.platform, channel_id=body.channel_id, format=body.format)
        _, view = self._brain_call(self.brain.submit, p, req, f"studio:{idem_key}", correlation_id)
        reg = self.brain.registry
        results = {s["step_id"]: s for s in view["steps"]}
        steps: list[dict[str, Any]] = []
        for ps in (view.get("plan") or {}).get("steps", []):
            r = results.get(ps["step_id"])
            agent = reg.agents[ps["role_id"]].name
            name = self.STUDIO_STEP_NAMES.get(ps["capability_id"] or "", "publish" if ps["role_id"] == "A29"
                                              else "community_feedback")
            status = r["status"] if r else ("BLOCKED_BY_POLICY" if ps["disposition"] == "BLOCKED_BY_POLICY"
                                            else "NOT_REACHED" if ps["disposition"] == "NOT_REACHED" else "SKIPPED")
            fin = r.get("created_at") if r else None
            steps.append(StepItem(step=name, status=status, started_at=None, finished_at=fin,
                                  agent_role=f"{ps['role_id']} {agent}",
                                  error_code=(r.get("failure") or {}).get("failure_class") if r else None
                                  ).model_dump(mode="json"))
        result = view.get("result") or {}
        approval_id = view.get("approval_id")
        if approval_id:
            steps.insert(len([s for s in steps if s["step"] in self.STUDIO_STEP_NAMES.values()]),
                         StepItem(step="request_approval", status="COMPLETED", started_at=None,
                                  finished_at=view["updated_at"], agent_role="central_brain",
                                  error_code=None).model_dump(mode="json"))
        review = next((s["output"] for s in view["steps"] if s["capability_id"] in self.REVIEW_CAPS), None)
        adapt = next((s["output"] for s in view["steps"] if s["capability_id"] in self.ADAPT_CAPS), None)
        failure = view.get("failure") or {}
        draft = result.get("payload") or ""
        request_id = str(uuid.uuid4())
        asset_ids: list[str] = []
        if draft:
            asset_id = str(uuid.uuid4())
            self.state.put("asset", p.scope.tenant_id, body.brand_id, asset_id, {
                "asset_id": asset_id, "sha256": result["payload_sha256"], "bytes": len(draft.encode("utf-8")),
                "mime": "text/plain", "tenant_id": p.scope.tenant_id, "brand_id": body.brand_id,
                "property_id": body.property_id,
                "storage_key": f"sandbox/{p.scope.tenant_id}/{body.brand_id}/{asset_id}.txt", "synthetic": True,
                "content": draft})
            asset_ids.append(asset_id)
        status = "APPROVAL_PENDING" if view["status"] == "AWAITING_APPROVAL" else view["status"]
        record: dict[str, Any] = {
            "request_id": request_id, "workflow_id": view["temporal_workflow_id"], "status": status,
            "brand_id": body.brand_id, "property_id": body.property_id, "platform": body.platform,
            "channel_id": body.channel_id, "brief": body.brief, "format": body.format, "steps": steps,
            "draft": draft or None,
            "claim_check": ({"status": review["decision"], "note": review["summary"],
                             "regulated_property": property_risk, "requires_qualified_human":
                                 review["requires_qualified_human"], "claims": review["claims"],
                             "findings": review["findings"], "synthetic_claims": True} if review else
                            {"status": view["status"], "note": failure.get("message") or "not reached",
                             "regulated_property": property_risk}),
            "approval": ({"approval_id": approval_id, "status": "PENDING", "asset_hash": result.get("payload_sha256")}
                         if approval_id else None),
            "assets": asset_ids, "receipt": None,
            "metrics": {"synthetic": True, "engine": "central_brain",
                        "units_reserved": ((view.get("plan") or {}).get("spend") or {}).get("max_units_total", 0)},
            "optimization_proposal": ({"synthetic": True, "summary": (
                f"{len(adapt['rounds'])} bounded adaptation round(s) for {body.platform}; checks: "
                + ", ".join(f"{k}={'ok' if v else 'fail'}" for k, v in adapt["checks"].items())),
                "rounds": adapt["rounds"]} if adapt else None),
            "correlation_id": correlation_id, "created_at": view["created_at"], "engine": "central_brain",
            "brain_execution_id": view["execution_id"], "spec_workflow_id": view.get("spec_workflow_id"),
            "media": result.get("media"), "synthetic": True, "tenant_id": p.scope.tenant_id,
        }
        self.state.put("request", p.scope.tenant_id, body.brand_id, request_id, record)
        self.state.put("workflow", p.scope.tenant_id, body.brand_id, view["temporal_workflow_id"], {
            "id": view["temporal_workflow_id"], "type": "CentralBrainWorkflow", "status": status, "attempt": 1,
            "started_at": view["created_at"], "closed_at": view["updated_at"], "synthetic": True,
            "tenant_id": p.scope.tenant_id, "brand_id": body.brand_id})
        return {"request_id": request_id, "workflow_id": view["temporal_workflow_id"], "status": status,
                "synthetic": True}

    def brain_registry(self, p: Principal) -> dict[str, Any]:
        reg = self.brain.registry
        order = {"EXECUTABLE": 0, "TESTED": 1, "IMPLEMENTED": 2, "REGISTERED": 3, "DEFINED": 4}
        views = sorted((reg.view(r) for r in reg.agents), key=lambda v: (order[v.status.value], v.role_id))
        return {"registry_sha256": reg.sha256, "source": reg.snapshot.get("source", {}), "counts": reg.counts(),
                "agents": [{"role_id": v.role_id, "name": v.name, "department": v.department,
                            "status": v.status.value, "spec_execution_status": v.spec_execution_status,
                            "allowed_tools": list(v.allowed_tools), "owned_capabilities": list(v.owned_capabilities),
                            "implemented_capabilities": list(v.implemented_capabilities),
                            "executable_capabilities": list(v.executable_capabilities)} for v in views],
                "routing": "deterministic_rules_v1", "llm_reasoning": False, "synthetic": True}

    def brain_submit(self, p: Principal, body: Any, idem_key: str, correlation_id: str) -> tuple[int, dict[str, Any]]:
        from brain_nexus.agents.central_brain.contracts import ObjectiveRequest

        req = ObjectiveRequest.model_validate(body.model_dump(mode="json"))
        created, view = self._brain_call(self.brain.submit, p, req, idem_key, correlation_id)
        return (202 if created else 200), view

    def _brain_view(self, p: Principal, row: dict[str, Any], **kw: Any) -> dict[str, Any]:
        """A run as this person may read it. A test run of the paid services is stored as a run too: its own page tells the people of a
        client no price, and neither does this way to it."""
        from brain_nexus.agents.central_brain.usage_pipeline import for_reader
        from brain_nexus.agents.central_brain.production_b9c import KIND as PRODUCTION
        from brain_nexus.core.client_words import record
        from brain_nexus.media.benchmark.runner import KIND
        from brain_nexus.sandbox.benchmark_router import for_client

        v = for_reader(self.brain.view(row, **kw), p)
        if not is_client_person(p):
            return v
        asked = v["objective"] or {}
        if asked.get("kind") == KIND:
            return record(for_client(v))
        # a run of a piece reads its own text run back through this address and keeps what it reads, so that one is given as it is stored
        return record(v) if asked.get("kind") == PRODUCTION or asked.get("b6f") else v

    def brain_list(self, p: Principal) -> list[dict[str, Any]]:

        rows = self.brain.store.list(p.scope.tenant_id, p.scope.brand_id)
        # a line of the list, not the whole record: fifty records with everything inside were megabytes; GET .../{id} has it all
        def line(r: dict[str, Any]) -> dict[str, Any]:
            v = self._brain_view(p, r, include_events=False)
            name = (v["plan"] or {}).get("workflow_name")
            return {**v, "context": None, "plan": {"workflow_name": name} if name else None, "steps": [], "result": None}

        return [line(r) for r in rows]

    def brain_get(self, p: Principal, execution_id: str) -> dict[str, Any]:
        row = self.brain.store.get(p.scope.tenant_id, p.scope.brand_id, execution_id)
        if row is None:
            raise SandboxError(404, "NOT_FOUND", "execution not found")
        v = self._brain_view(p, row)
        if isinstance(v["result"], dict):  # what a run keeps to be resumed is its own business: large, and no page reads it
            v["result"] = {k: x for k, x in v["result"].items() if k != "state"}
        return v

    def _run_workflow(self, p: Principal, body: ContentRequestCreate, workflow_id: str,
                      idem_key: str, request_sha256: str | None = None) -> dict[str, Any]:
        """Dispatch ContentTaskWorkflow (``BN_TEMPORAL_DISPATCH``: in-process worker, or the ``proto-core`` worker)."""
        from contextlib import asynccontextmanager

        from brain_nexus.workflows.activities import ContentActivities
        from brain_nexus.workflows.content_task import ContentTaskWorkflow
        from brain_nexus.workflows.dispatch import run_dispatch
        from brain_nexus.workflows.types import ContentTaskInput, ContentTaskResult
        from brain_nexus.workflows.worker import build_worker

        inp = ContentTaskInput(
            task_id=workflow_id, tenant_id=p.scope.tenant_id, brand_id=body.brand_id,
            property_id=body.property_id, actor_id=p.actor_id, brief=body.brief,
            idempotency_key=f"{idem_key}:{workflow_id}",
        )

        @asynccontextmanager
        async def _inprocess(client, queue: str):
            acts = ContentActivities(ProviderGateway(self.db, self.settings))
            with ThreadPoolExecutor(max_workers=4) as ex:
                async with build_worker(client, queue, acts, ex):
                    yield

        res: ContentTaskResult = run_dispatch(ContentTaskWorkflow.run, inp, workflow_id=workflow_id,
                                              result_type=ContentTaskResult, request_sha256=request_sha256,
                                              inprocess_worker=_inprocess)
        return {
            "status": res.status, "approval_id": res.approval_id, "draft_sha256": res.draft_sha256,
            "draft": res.draft, "draft_attempt": res.draft_attempt,
        }


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


# Mission 40 recovery S6A: the RC4 creative format variants (agents/central_brain/m40r_s6a_formats) run through the
# Central Brain executions API, whose result view shows the variant step's full output. The studio content-request
# view summarises a run by fixed capability roles (review = first C034/C039 step), which a variant does not fit, so a
# studio request naming a variant format is refused before anything is planned (never run as something else).
_s6a_create_via_central_brain_before = SandboxService._create_via_central_brain


def _s6a_create_via_central_brain(self: SandboxService, p: Principal, body: ContentRequestCreate, idem_key: str,
                                  correlation_id: str, property_risk: bool) -> dict[str, Any]:
    from brain_nexus.agents.central_brain.m40r_s6a_formats import BY_FORMAT

    v = BY_FORMAT.get(body.format or "")
    if v is not None:
        raise SandboxError(422, "FORMAT_UNSUPPORTED",
                           f"format {body.format!r} is a Central Brain format variant ({v.workflow_id} step {v.step}, "
                           f"{v.role_id} {v.capability_id}); submit it with POST /sandbox/v1/brain/executions")
    return _s6a_create_via_central_brain_before(self, p, body, idem_key, correlation_id, property_risk)


SandboxService._create_via_central_brain = _s6a_create_via_central_brain  # type: ignore[method-assign]
# end S6A


# Mission 41 S7: the remaining RC4 A28 / A38 placements (agents/central_brain/m41_s7_formats) run through the Central
# Brain executions API (W08 / W09 / W10 / W12 formats) or the workflow's own typed endpoint (``variant``: W04, W11,
# W13, W16 / W17 / W18). A studio content request naming one of these formats is refused before anything is planned,
# like the S6A formats (never run as something else).
_s7_create_via_central_brain_before = SandboxService._create_via_central_brain


def _s7_create_via_central_brain(self: SandboxService, p: Principal, body: ContentRequestCreate, idem_key: str,
                                 correlation_id: str, property_risk: bool) -> dict[str, Any]:
    from brain_nexus.agents.central_brain.m41_s7_formats import variant_for

    v = variant_for(body.format)
    if v is not None:
        raise SandboxError(422, "FORMAT_UNSUPPORTED",
                           f"format {body.format!r} is a Central Brain format variant ({v.workflow_id} step {v.step}, "
                           f"{v.role_id} {v.capability_id}); submit it with {v.entry}")
    return _s7_create_via_central_brain_before(self, p, body, idem_key, correlation_id, property_risk)


SandboxService._create_via_central_brain = _s7_create_via_central_brain  # type: ignore[method-assign]
# end Mission 41 S7
