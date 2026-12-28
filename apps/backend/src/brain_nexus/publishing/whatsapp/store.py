"""WhatsApp gateway bridge store (migration 0035_whatsapp_gateway; Mission 39 lane WA; EXPERIMENTAL / PROPOSED).

Deterministic code decides everything here (never an LLM): who may change the publishing mode, connect an account,
see a QR code, switch engines, engage a kill switch or clear an enforcement block (a **human ``tenant_admin``**);
which engine holds the publishing lease (DB row lock + monotonic fence); whether an ambiguous send is unresolved;
whether an enforcement signal blocks the account (for every engine). Every change is audited (HMAC chain) in the
same transaction and recorded in ``whatsapp_gateway_events``.

Lease semantics: one row per account (UNIQUE tenant+account) = exactly one engine can hold it. Acquire by the same
engine while live -> heartbeat (same fence); by another engine while live -> ``LEASE_HELD``; after expiry/release ->
fence + 1. The gateway refuses any send whose (engine, fence) is not the latest it observed.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.config.settings import Settings
from brain_nexus.core import audit
from brain_nexus.core.authz import NOT_YOUR_PROPERTY, Principal, account_in_scope, is_client, property_in_scope
from brain_nexus.core.contracts import EventStatus, format_utc
from brain_nexus.infra.db import Database
from brain_nexus.publishing.whatsapp.config import WhatsAppGatewayConfig
from brain_nexus.publishing.whatsapp.transport import GatewayCallError, GatewayTransport, GatewayUnavailable

MANAGE_ROLES = frozenset({"tenant_admin"})
ENGINES = ("baileys", "wwebjs")
DEST_RE = re.compile(r"^[0-9-]{5,60}@(newsletter|g\.us)$")
RESOLVING = ("RECONCILED_SENT", "RECONCILED_ABSENT", "HUMAN_RESOLVED")
BLOCKING = frozenset({"ENFORCEMENT_BANNED", "ENFORCEMENT_RESTRICTED", "ENFORCEMENT_TOS_BLOCK", "RATE_LIMITED"})
ACCT_COLS = ("account_id, brand_id, mode, engine, connection_state, test_account, destination_id, destination_type,"
             " enforcement_code, enforcement_at, enforcement_until, transport, synthetic, live_enabled, created_by,"
             " version, created_at, updated_at")


class WhatsAppError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def _iso(v: Any) -> Any:
    return format_utc(v) if isinstance(v, datetime) else (str(v) if isinstance(v, uuid.UUID) else v)


def _row(r: Any) -> dict[str, Any]:
    return {k: _iso(v) for k, v in dict(r).items()}


@dataclass
class WhatsAppGatewayStore:
    db: Database
    settings: Settings
    config: WhatsAppGatewayConfig
    transport: GatewayTransport
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    _cursor: dict[str, int] = field(default_factory=dict)

    # ---- authorization / audit ---------------------------------------------------------------------------
    @staticmethod
    def manager(p: Principal, sa: dict[str, Any] | None) -> None:
        """``sa``: the account that is changed; ``None``: something of the whole client."""
        if is_client(p) or not p.human:
            raise WhatsAppError(403, "HUMAN_REQUIRED", "only a human tenant administrator manages WhatsApp accounts")
        if p.scope.brand_id not in (None, sa and sa["brand_id"]):
            raise WhatsAppError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        if not p.roles & MANAGE_ROLES:
            raise WhatsAppError(403, "FORBIDDEN", "role tenant_admin is required")
        if not property_in_scope(p, sa and sa["property_id"]):
            raise WhatsAppError(403, "SCOPE_DENIED", NOT_YOUR_PROPERTY)

    @staticmethod
    def internal(p: Principal) -> None:
        if is_client(p):
            raise WhatsAppError(403, "FORBIDDEN", "client principals cannot use the WhatsApp gateway")

    def _audit(self, conn: Connection, tenant: str, brand: str | None, actor: str, event: str, ref: str,
               detail: dict[str, Any], ok: bool = True) -> None:
        env = audit.audit_envelope(
            tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type=event, task_id=ref,
            correlation_id=ref, idempotency_key=f"{ref}:{event}:{uuid.uuid4()}", payload_ref=f"whatsapp:{ref}",
            status=EventStatus.accepted if ok else EventStatus.rejected)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    def event(self, conn: Connection, tenant: str, brand: str | None, account: str | None, ev: str, actor: str, *,
              engine: str | None = None, code: str | None = None, detail: dict[str, Any] | None = None,
              ok: bool = True) -> None:
        conn.execute(text("INSERT INTO whatsapp_gateway_events (tenant_id, brand_id, account_id, event, engine, code,"
                          " detail, source, actor_id) VALUES (:t, :b, :a, :e, :en, :c, CAST(:d AS jsonb), 'backend',"
                          " :u)"), {"t": tenant, "b": brand, "a": account, "e": ev, "en": engine, "c": code,
                                    "d": json.dumps(detail or {}, default=str), "u": actor})
        self._audit(conn, tenant, brand, actor, f"whatsapp.{ev}", account or tenant,
                    {"engine": engine, "code": code, **(detail or {})}, ok=ok)

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            return self.transport.call(method, path, body)
        except GatewayCallError as e:
            raise WhatsAppError(e.status if 400 <= e.status < 600 else 502, e.code, e.message, e.details) from None
        except GatewayUnavailable:
            raise WhatsAppError(503, "GATEWAY_UNREACHABLE", "the WhatsApp gateway did not answer") from None

    # ---- accounts ----------------------------------------------------------------------------------------
    def social_account(self, conn: Connection, tenant: str, account_id: str, p: Principal | None = None) -> dict:
        r = conn.execute(text("SELECT account_id, brand_id, property_id, platform, handle, display_name, status"
                              " FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                         {"t": tenant, "a": account_id}).mappings().first()
        if r is None or r["platform"] != "whatsapp" or (p is not None and p.scope.brand_id not in (None, r["brand_id"])):
            raise WhatsAppError(404, "ACCOUNT_NOT_FOUND", "WhatsApp account not found")
        if p is not None and not account_in_scope(p, account_id):  # Mission 39 lane J: account-scoped members
            raise WhatsAppError(403, "ACCOUNT_SCOPE_DENIED", "account is outside the member's account scope")
        return dict(r)

    def ensure(self, conn: Connection, tenant: str, account_id: str, actor: str) -> dict[str, Any]:
        sa = self.social_account(conn, tenant, account_id)
        conn.execute(text(
            "INSERT INTO whatsapp_gateway_accounts (account_id, tenant_id, brand_id, transport, synthetic, created_by)"
            " VALUES (:a, :t, :b, :tr, :s, :u) ON CONFLICT (account_id) DO NOTHING"),
            {"a": account_id, "t": tenant, "b": sa["brand_id"], "tr": self.transport.name,
             "s": self.transport.synthetic, "u": actor})
        return self.account_row(conn, tenant, account_id, lock=True)

    def account_row(self, conn: Connection, tenant: str, account_id: str, *, lock: bool = False) -> dict[str, Any]:
        r = conn.execute(text(f"SELECT {ACCT_COLS} FROM whatsapp_gateway_accounts WHERE tenant_id=:t AND"
                              " account_id=:a" + (" FOR UPDATE" if lock else "")),
                         {"t": tenant, "a": account_id}).mappings().first()
        if r is None:
            raise WhatsAppError(404, "ACCOUNT_NOT_FOUND", "WhatsApp account not found")
        return dict(r)

    def lease_row(self, conn: Connection, tenant: str, account_id: str, *, lock: bool = False) -> dict | None:
        r = conn.execute(text("SELECT lease_id, engine, fence, holder, acquired_at, heartbeat_at, expires_at,"
                              " released_at, version FROM whatsapp_engine_leases WHERE tenant_id=:t AND account_id=:a"
                              + (" FOR UPDATE" if lock else "")), {"t": tenant, "a": account_id}).mappings().first()
        return dict(r) if r else None

    def view(self, conn: Connection, tenant: str, account_id: str) -> dict[str, Any]:
        a = self.account_row(conn, tenant, account_id)
        lease = self.lease_row(conn, tenant, account_id)
        now = self.clock()
        return _row(a) | {
            "lease": None if lease is None else _row(lease) | {
                "active": lease["released_at"] is None and lease["expires_at"] > now},
            "kill_switch": self.killed(conn, tenant, account_id),
            "blocked": self.blocked(conn, tenant, account_id),
            "unresolved_ambiguous": [str(x) for x in self.unresolved(conn, tenant, account_id)],
        }

    def list(self, p: Principal, brand: str | None) -> list[dict[str, Any]]:
        self.internal(p)
        with self.db.scoped(p.scope.tenant_id, brand) as conn:
            ids = [r[0] for r in conn.execute(text(
                "SELECT account_id FROM social_accounts WHERE tenant_id=:t AND platform='whatsapp'"
                + (" AND brand_id=:b" if brand else "") + " ORDER BY account_id"), {"t": p.scope.tenant_id, "b": brand})]
            out = []
            for aid in ids:
                if not account_in_scope(p, aid):  # Mission 39 lane J: account-scoped members see only their own
                    continue
                self.ensure(conn, p.scope.tenant_id, aid, "system:whatsapp-bridge")
                out.append(self.view(conn, p.scope.tenant_id, aid))
            return out

    def get(self, p: Principal, account_id: str) -> dict[str, Any]:
        self.internal(p)
        with self.db.scoped(p.scope.tenant_id) as conn:
            self.social_account(conn, p.scope.tenant_id, account_id, p)
            self.ensure(conn, p.scope.tenant_id, account_id, p.actor_id)
            return self.view(conn, p.scope.tenant_id, account_id)

    def configure(self, p: Principal, account_id: str, *, mode: str, engine: str | None, test_account: bool,
                  destination_id: str | None, destination_type: str | None, reason: str) -> dict[str, Any]:
        tenant = p.scope.tenant_id
        if mode not in ("manual", "experimental"):
            raise WhatsAppError(422, "VALIDATION_FAILED", "mode is manual or experimental")
        if mode == "experimental":
            ok, why = self.config.experimental_allowed()
            if not ok:
                raise WhatsAppError(403, why, "the experimental WhatsApp engines are hard-disabled here")
            if engine not in ENGINES:
                raise WhatsAppError(422, "VALIDATION_FAILED", "experimental mode needs engine baileys or wwebjs")
        if (destination_id is None) != (destination_type is None):
            raise WhatsAppError(422, "VALIDATION_FAILED", "destination_id and destination_type go together")
        if destination_type == "direct":
            raise WhatsAppError(403, "DESTINATION_REFUSED_BY_POLICY", "direct messages are refused by policy")
        if destination_id is not None and (destination_type not in ("channel", "group", "community")
                                           or not DEST_RE.match(destination_id)
                                           or (destination_type == "channel") != destination_id.endswith("@newsletter")):
            raise WhatsAppError(422, "DESTINATION_INVALID", "destination id does not match its type")
        with self.db.scoped(tenant) as conn:
            sa = self.social_account(conn, tenant, account_id, p)
            self.manager(p, sa)
            cur = self.ensure(conn, tenant, account_id, p.actor_id)
            if cur["engine"] and engine != cur["engine"] and mode == "experimental" and \
                    self.lease_active(conn, tenant, account_id):
                raise WhatsAppError(409, "USE_ENGINE_SWITCH", "an engine holds the lease: use the audited engine switch")
            conn.execute(text(
                "UPDATE whatsapp_gateway_accounts SET mode=:m, engine=:e, test_account=:ta, destination_id=:di,"
                " destination_type=:dt, version=version+1, updated_at=now() WHERE tenant_id=:t AND account_id=:a"),
                {"m": mode, "e": engine if mode == "experimental" else cur["engine"], "ta": test_account,
                 "di": destination_id, "dt": destination_type, "t": tenant, "a": account_id})
            self.event(conn, tenant, sa["brand_id"], account_id, "account.configured", p.actor_id, engine=engine,
                       code=mode.upper(), detail={"test_account": test_account, "destination_type": destination_type,
                                                  "reason": reason[:500]})
            return self.view(conn, tenant, account_id)

    # ---- kill switches / enforcement --------------------------------------------------------------------
    def killed(self, conn: Connection, tenant: str, account_id: str) -> str | None:
        r = conn.execute(text("SELECT scope FROM whatsapp_gateway_kill_switches WHERE tenant_id=:t AND engaged AND"
                              " ((scope='tenant' AND key=:t) OR (scope='account' AND key=:a)) ORDER BY scope DESC"
                              " LIMIT 1"), {"t": tenant, "a": account_id}).scalar()
        if r:
            return "KILL_SWITCH_TENANT" if r == "tenant" else "KILL_SWITCH_ACCOUNT"
        g = conn.execute(text("SELECT 1 FROM kill_switches WHERE enabled=false AND ((level='global' AND key='*') OR"
                              " (level='tenant' AND key=:t) OR (level='brand' AND key = (SELECT brand_id FROM"
                              " social_accounts WHERE tenant_id=:t AND account_id=:a)) OR"
                              " (level='platform' AND key='whatsapp'))"), {"t": tenant, "a": account_id}).first()
        return "KILL_SWITCH_PLATFORM" if g else None

    def set_kill(self, p: Principal, *, scope: str, account_id: str | None, engaged: bool, reason: str) -> dict:
        tenant = p.scope.tenant_id
        if scope not in ("tenant", "account"):
            raise WhatsAppError(422, "VALIDATION_FAILED", "scope is tenant or account")
        with self.db.scoped(tenant) as conn:
            if scope == "account":
                if not account_id:
                    raise WhatsAppError(422, "VALIDATION_FAILED", "account_id is required for scope account")
                sa = self.social_account(conn, tenant, account_id, p)
                self.manager(p, sa)
                brand, key = sa["brand_id"], account_id
            else:
                if p.scope.brand_id is not None:
                    raise WhatsAppError(403, "SCOPE_DENIED", "a tenant-wide switch needs a tenant-scoped principal")
                if p.accounts is not None and not engaged:  # Mission 39 lane J: engaging is always allowed (safety)
                    raise WhatsAppError(403, "ACCOUNT_SCOPE_DENIED", "an account-scoped member cannot release a"
                                        " tenant-wide kill switch")
                self.manager(p, None)
                brand, key = None, tenant
            conn.execute(text(
                "INSERT INTO whatsapp_gateway_kill_switches (tenant_id, scope, key, engaged, reason, set_by) VALUES"
                " (:t, :s, :k, :e, :r, :u) ON CONFLICT (tenant_id, scope, key) DO UPDATE SET engaged=EXCLUDED.engaged,"
                " reason=EXCLUDED.reason, set_by=EXCLUDED.set_by, set_at=now(),"
                " version=whatsapp_gateway_kill_switches.version+1"),
                {"t": tenant, "s": scope, "k": key, "e": engaged, "r": reason[:500], "u": p.actor_id})
            self.event(conn, tenant, brand, account_id, "kill_switch.set", p.actor_id,
                       code="ENGAGED" if engaged else "RELEASED", detail={"scope": scope, "reason": reason[:500]})
            accounts = [account_id] if scope == "account" else [r[0] for r in conn.execute(text(
                "SELECT account_id FROM whatsapp_gateway_accounts WHERE tenant_id=:t AND mode='experimental'"),
                {"t": tenant})]
        pushed = []
        for aid in accounts:  # best effort: the DB switch is authoritative and checked before every send
            try:
                self.call("POST", "/v1/kill", {"scope": "account", "engaged": engaged, "reason": reason[:500],
                                               "tenant_id": tenant, "account_id": aid})
                pushed.append(aid)
            except WhatsAppError:
                pass
        return {"scope": scope, "key": key, "engaged": engaged, "pushed_to_gateway": pushed}

    def blocked(self, conn: Connection, tenant: str, account_id: str) -> str | None:
        r = conn.execute(text("SELECT enforcement_code, enforcement_until FROM whatsapp_gateway_accounts WHERE"
                              " tenant_id=:t AND account_id=:a"), {"t": tenant, "a": account_id}).first()
        if not r or not r[0]:
            return None
        return None if r[1] is not None and r[1] <= self.clock() else r[0]

    def block(self, conn: Connection, tenant: str, account_id: str, code: str, *, actor: str,
              until: datetime | None = None, engine: str | None = None) -> None:
        """An enforcement / rate-limit signal from ANY engine blocks the account for EVERY engine."""
        conn.execute(text("UPDATE whatsapp_gateway_accounts SET enforcement_code=:c, enforcement_at=now(),"
                          " enforcement_until=:u, version=version+1, updated_at=now() WHERE tenant_id=:t AND"
                          " account_id=:a"), {"c": code[:64], "u": until, "t": tenant, "a": account_id})
        brand = self.account_row(conn, tenant, account_id)["brand_id"]
        self.event(conn, tenant, brand, account_id, "enforcement.blocked", actor, engine=engine, code=code[:64],
                   detail={"all_engines": True, "until": _iso(until)}, ok=False)

    def clear_block(self, p: Principal, account_id: str, reason: str) -> dict[str, Any]:
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            sa = self.social_account(conn, tenant, account_id, p)
            self.manager(p, sa)
            cur = self.ensure(conn, tenant, account_id, p.actor_id)
            if not cur["enforcement_code"]:
                raise WhatsAppError(409, "NOT_BLOCKED", "no enforcement block on this account")
            conn.execute(text("UPDATE whatsapp_gateway_accounts SET enforcement_code=NULL, enforcement_at=NULL,"
                              " enforcement_until=NULL, version=version+1, updated_at=now() WHERE tenant_id=:t AND"
                              " account_id=:a"), {"t": tenant, "a": account_id})
            self.event(conn, tenant, sa["brand_id"], account_id, "enforcement.cleared", p.actor_id,
                       code=cur["enforcement_code"], detail={"reason": reason[:500], "human_review": True})
        try:
            self.call("POST", "/v1/enforcement/clear", {"tenant_id": tenant, "account_id": account_id,
                                                        "reason": reason[:500]})
        except WhatsAppError:
            pass
        return self.get(p, account_id)

    # ---- ambiguity / leases -----------------------------------------------------------------------------
    def unresolved(self, conn: Connection, tenant: str, account_id: str) -> list[str]:
        """Gateway keys of AMBIGUOUS sends that are neither reconciled nor resolved by a human."""
        return [r[0] for r in conn.execute(text(
            "SELECT l.gateway_key FROM whatsapp_send_ledger l WHERE l.tenant_id=:t AND l.account_id=:a AND"
            " l.state='AMBIGUOUS' AND NOT EXISTS (SELECT 1 FROM whatsapp_send_ledger r WHERE r.tenant_id=l.tenant_id"
            " AND r.gateway_key=l.gateway_key AND r.seq>l.seq AND r.state = ANY(:res)) AND (l.job_id IS NULL OR"
            " EXISTS (SELECT 1 FROM publication_jobs j WHERE j.job_id=l.job_id AND j.state IN ('RECONCILE_REQUIRED',"
            " 'DELIVERING'))) ORDER BY l.seq"), {"t": tenant, "a": account_id, "res": list(RESOLVING)})]

    def lease_active(self, conn: Connection, tenant: str, account_id: str) -> bool:
        lease = self.lease_row(conn, tenant, account_id)
        return bool(lease and lease["released_at"] is None and lease["expires_at"] > self.clock())

    def acquire(self, conn: Connection, tenant: str, brand: str, account_id: str, engine: str,
                holder: str) -> dict[str, Any]:
        """The publishing lease (caller holds the account row lock). Exactly one engine at a time."""
        now = self.clock()
        exp = now + timedelta(seconds=self.config.lease_ttl_s)
        cur = self.lease_row(conn, tenant, account_id, lock=True)
        if cur is None:
            conn.execute(text("INSERT INTO whatsapp_engine_leases (lease_id, tenant_id, brand_id, account_id, engine,"
                              " fence, holder, acquired_at, heartbeat_at, expires_at) VALUES (:l, :t, :b, :a, :e, 1,"
                              " :h, :n, :n, :x)"), {"l": uuid.uuid4(), "t": tenant, "b": brand, "a": account_id,
                                                    "e": engine, "h": holder[:120], "n": now, "x": exp})
        else:
            live = cur["released_at"] is None and cur["expires_at"] > now
            if live and cur["engine"] != engine:
                raise WhatsAppError(409, "LEASE_HELD", "another engine holds the publishing lease",
                                    {"engine": cur["engine"], "expires_at": _iso(cur["expires_at"])})
            if live:  # heartbeat
                conn.execute(text("UPDATE whatsapp_engine_leases SET heartbeat_at=:n, expires_at=:x, holder=:h,"
                                  " version=version+1 WHERE tenant_id=:t AND account_id=:a"),
                             {"n": now, "x": exp, "h": holder[:120], "t": tenant, "a": account_id})
            else:  # expired / released: a new fence
                conn.execute(text("UPDATE whatsapp_engine_leases SET engine=:e, fence=fence+1, holder=:h,"
                                  " acquired_at=:n, heartbeat_at=:n, expires_at=:x, released_at=NULL,"
                                  " version=version+1 WHERE tenant_id=:t AND account_id=:a"),
                             {"e": engine, "h": holder[:120], "n": now, "x": exp, "t": tenant, "a": account_id})
        lease = self.lease_row(conn, tenant, account_id)
        assert lease is not None
        if cur is None or cur["fence"] != lease["fence"]:
            self.event(conn, tenant, brand, account_id, "lease.acquired", holder, engine=engine, code="LEASE_ACQUIRED",
                       detail={"fence": lease["fence"]})
        return lease

    def release(self, p: Principal, account_id: str) -> dict[str, Any]:
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            sa = self.social_account(conn, tenant, account_id, p)
            self.manager(p, sa)
            lease = self.lease_row(conn, tenant, account_id, lock=True)
            if lease is None or lease["released_at"] is not None:
                raise WhatsAppError(409, "NO_ACTIVE_LEASE", "no lease to release")
            conn.execute(text("UPDATE whatsapp_engine_leases SET released_at=now(), version=version+1 WHERE"
                              " tenant_id=:t AND account_id=:a"), {"t": tenant, "a": account_id})
            self.event(conn, tenant, sa["brand_id"], account_id, "lease.released", p.actor_id, engine=lease["engine"],
                       code="LEASE_RELEASED", detail={"fence": lease["fence"]})
            return self.view(conn, tenant, account_id)

    def switch_engine(self, p: Principal, account_id: str, to: str, reason: str) -> dict[str, Any]:
        """Human-only, audited, refused while any send is ambiguous, and never a way around an enforcement block."""
        tenant = p.scope.tenant_id
        if to not in ENGINES:
            raise WhatsAppError(422, "VALIDATION_FAILED", "engine is baileys or wwebjs")
        if len(reason.strip()) < 10:
            raise WhatsAppError(422, "REASON_REQUIRED", "an engine switch needs a reason (10+ characters)")
        ok, why = self.config.experimental_allowed()
        if not ok:
            raise WhatsAppError(403, why, "the experimental WhatsApp engines are hard-disabled here")
        with self.db.scoped(tenant) as conn:
            sa = self.social_account(conn, tenant, account_id, p)
            self.manager(p, sa)
            acct = self.ensure(conn, tenant, account_id, p.actor_id)
            refuse = None
            if acct["mode"] != "experimental":
                refuse = (409, "NOT_EXPERIMENTAL", "the account is on the manual work-order path")
            elif acct["engine"] == to:
                refuse = (409, "SAME_ENGINE", f"{to} is already the selected engine")
            elif (b := self.blocked(conn, tenant, account_id)):
                refuse = (423, "ACCOUNT_BLOCKED", f"an enforcement signal ({b}) blocks every engine; switching "
                          "engines is never used to evade it")
            elif (amb := self.unresolved(conn, tenant, account_id)):
                refuse = (409, "AMBIGUOUS_SEND_UNRESOLVED", f"{len(amb)} send(s) have an unknown outcome: reconcile "
                          "or resolve them first (never a blind switch)")
            if refuse is None:
                fence = self._switch(conn, p, tenant, sa["brand_id"], account_id, acct["engine"], to, reason)
        if refuse is not None:
            with self.db.scoped(tenant) as conn:  # the refusal is audited in its own transaction
                self.event(conn, tenant, sa["brand_id"], account_id, "engine.switch_refused", p.actor_id, engine=to,
                           code=refuse[1], detail={"reason": reason[:500]}, ok=False)
            raise WhatsAppError(*refuse)
        self.call("POST", "/v1/lease/observe", {"tenant_id": tenant, "account_id": account_id, "engine": to,
                                                "fence": fence})
        return self.get(p, account_id)

    def _switch(self, conn: Connection, p: Principal, tenant: str, brand: str, account_id: str, frm: str | None,
                to: str, reason: str) -> int:
        lease = self.lease_row(conn, tenant, account_id, lock=True)
        now = self.clock()
        exp = now + timedelta(seconds=self.config.lease_ttl_s)
        if lease is None:
            conn.execute(text("INSERT INTO whatsapp_engine_leases (lease_id, tenant_id, brand_id, account_id,"
                              " engine, fence, holder, acquired_at, heartbeat_at, expires_at) VALUES (:l, :t, :b,"
                              " :a, :e, 1, :h, :n, :n, :x)"),
                         {"l": uuid.uuid4(), "t": tenant, "b": brand, "a": account_id, "e": to,
                          "h": f"operator:{p.actor_id}"[:120], "n": now, "x": exp})
        else:
            conn.execute(text("UPDATE whatsapp_engine_leases SET engine=:e, fence=fence+1, holder=:h,"
                              " acquired_at=:n, heartbeat_at=:n, expires_at=:x, released_at=NULL,"
                              " version=version+1 WHERE tenant_id=:t AND account_id=:a"),
                         {"e": to, "h": f"operator:{p.actor_id}"[:120], "n": now, "x": exp, "t": tenant,
                          "a": account_id})
        conn.execute(text("UPDATE whatsapp_gateway_accounts SET engine=:e, connection_state='none',"
                          " version=version+1, updated_at=now() WHERE tenant_id=:t AND account_id=:a"),
                     {"e": to, "t": tenant, "a": account_id})
        new = self.lease_row(conn, tenant, account_id)
        assert new is not None
        self.event(conn, tenant, brand, account_id, "engine.switched", p.actor_id, engine=to,
                   code="ENGINE_SWITCHED", detail={"from": frm, "to": to, "fence": new["fence"],
                                                   "reason": reason[:500]})
        return int(new["fence"])

    # ---- lifecycle via the gateway ----------------------------------------------------------------------
    def connect(self, p: Principal, account_id: str) -> dict[str, Any]:
        tenant = p.scope.tenant_id
        ok, why = self.config.experimental_allowed()
        if not ok:
            raise WhatsAppError(403, why, "the experimental WhatsApp engines are hard-disabled here")
        with self.db.scoped(tenant) as conn:
            sa = self.social_account(conn, tenant, account_id, p)
            self.manager(p, sa)
            acct = self.ensure(conn, tenant, account_id, p.actor_id)
            if acct["mode"] != "experimental" or not acct["engine"]:
                raise WhatsAppError(409, "NOT_EXPERIMENTAL", "configure experimental mode and an engine first")
            if (k := self.killed(conn, tenant, account_id)):
                raise WhatsAppError(423, k, "a kill switch is engaged")
            if (b := self.blocked(conn, tenant, account_id)):
                raise WhatsAppError(423, "ACCOUNT_BLOCKED", f"an enforcement signal ({b}) blocks every engine")
            lease = self.acquire(conn, tenant, sa["brand_id"], account_id, acct["engine"], f"operator:{p.actor_id}")
            engine, test_account = acct["engine"], acct["test_account"]
        self.call("POST", "/v1/lease/observe", {"tenant_id": tenant, "account_id": account_id, "engine": engine,
                                                "fence": lease["fence"]})
        st = self.call("POST", "/v1/accounts/connect", {"tenant_id": tenant, "account_id": account_id,
                                                        "engine": engine, "test_account": test_account})
        self._record_state(tenant, account_id, st.get("state"), p.actor_id, "connect")
        return self.get(p, account_id) | {"gateway": _gateway_view(st)}

    def qr(self, p: Principal, account_id: str) -> dict[str, Any]:
        """The QR payload for the authorized human operator only. Never stored, logged or audited."""
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            sa = self.social_account(conn, tenant, account_id, p)
            self.manager(p, sa)
            if (k := self.killed(conn, tenant, account_id)):
                raise WhatsAppError(423, k, "a kill switch is engaged")
        r = self.call("POST", "/v1/accounts/qr", {"tenant_id": tenant, "account_id": account_id})
        with self.db.scoped(tenant) as conn:
            self.event(conn, tenant, sa["brand_id"], account_id, "qr.shown", p.actor_id, code="QR_SHOWN")  # no payload
        return {"account_id": account_id, "qr": r["qr"], "expires_at": r["expires_at"],
                "synthetic": self.transport.synthetic}

    def status(self, p: Principal, account_id: str) -> dict[str, Any]:
        self.internal(p)
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            self.social_account(conn, tenant, account_id, p)
            self.ensure(conn, tenant, account_id, p.actor_id)
        gw: dict[str, Any] | None
        try:
            gw = _gateway_view(self.call("POST", "/v1/accounts/status", {"tenant_id": tenant,
                                                                         "account_id": account_id}))
        except WhatsAppError as e:
            gw = {"error": e.code}
        self.sync_events()
        return self.get(p, account_id) | {"gateway": gw}

    def capabilities(self, p: Principal, account_id: str) -> dict[str, Any]:
        acct = self.get(p, account_id)
        engine = acct["engine"]
        items = [] if not engine else self.call("POST", "/v1/accounts/capabilities", {"engine": engine})["items"]
        return {"account_id": account_id, "engine": engine, "mode": acct["mode"], "items": items}

    def destinations(self, p: Principal, account_id: str) -> dict[str, Any]:
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            sa = self.social_account(conn, tenant, account_id, p)
            self.manager(p, sa)
        r = self.call("POST", "/v1/accounts/destinations", {"tenant_id": tenant, "account_id": account_id})
        return {"account_id": account_id, "items": [d for d in r["items"] if d.get("type") != "direct"]}

    def revoke(self, p: Principal, account_id: str, reason: str) -> dict[str, Any]:
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            sa = self.social_account(conn, tenant, account_id, p)
            self.manager(p, sa)
            self.ensure(conn, tenant, account_id, p.actor_id)
        gw_code = "REVOKED"
        try:
            self.call("POST", "/v1/accounts/revoke", {"tenant_id": tenant, "account_id": account_id})
        except WhatsAppError as e:
            if e.code != "ACCOUNT_NOT_FOUND":  # never connected at the gateway: nothing to delete there
                raise
            gw_code = "NOT_CONNECTED_AT_GATEWAY"
        with self.db.scoped(tenant) as conn:
            conn.execute(text("UPDATE whatsapp_engine_leases SET released_at=now(), version=version+1 WHERE"
                              " tenant_id=:t AND account_id=:a AND released_at IS NULL"), {"t": tenant, "a": account_id})
            conn.execute(text("UPDATE whatsapp_gateway_accounts SET connection_state='revoked', mode='manual',"
                              " version=version+1, updated_at=now() WHERE tenant_id=:t AND account_id=:a"),
                         {"t": tenant, "a": account_id})
            self.event(conn, tenant, sa["brand_id"], account_id, "session.revoked", p.actor_id, code=gw_code,
                       detail={"reason": reason[:500], "session_files_deleted": gw_code == "REVOKED",
                               "mode_reverted": "manual"})
        return self.get(p, account_id)

    def _record_state(self, tenant: str, account_id: str, state: Any, actor: str, why: str) -> None:
        if state not in ("init", "qr_pending", "connected", "disconnected", "revoked"):
            return
        with self.db.scoped(tenant) as conn:
            conn.execute(text("UPDATE whatsapp_gateway_accounts SET connection_state=:s, updated_at=now() WHERE"
                              " tenant_id=:t AND account_id=:a AND connection_state <> :s"),
                         {"s": state, "t": tenant, "a": account_id})

    # ---- gateway audit outbox ---------------------------------------------------------------------------
    def sync_events(self) -> int:
        """Pull the gateway's audit outbox into ``whatsapp_gateway_events`` (dedup on boot_id:seq). Connection
        states and enforcement signals update the account rows (a block from ANY engine blocks all engines)."""
        try:
            out = self.transport.call("GET", f"/v1/audit/outbox?after={self._cursor.get('seq', 0)}"
                                      if self._cursor.get("boot") else "/v1/audit/outbox?after=0")
        except (GatewayCallError, GatewayUnavailable):
            return 0
        boot = str(out.get("boot_id") or "unknown")
        if self._cursor.get("boot") != boot:  # gateway restarted: its sequence starts again
            self._cursor.clear()
        n = 0
        for e in out.get("events") or []:
            tenant, account = e.get("tenant_id"), e.get("account_id")
            self._cursor.update(boot=boot, seq=max(int(e["seq"]), self._cursor.get("seq", 0)))  # type: ignore[arg-type]
            if not tenant:
                continue  # gateway-wide events (global kill, fail-closed) have no tenant scope to land in
            with self.db.scoped(tenant) as conn:
                brand = conn.execute(text("SELECT brand_id FROM social_accounts WHERE tenant_id=:t AND"
                                          " account_id=:a"), {"t": tenant, "a": account}).scalar() if account else None
                ins = conn.execute(text(
                    "INSERT INTO whatsapp_gateway_events (tenant_id, brand_id, account_id, event, engine, code, detail,"
                    " source, gateway_event_id, actor_id) VALUES (:t, :b, :a, :e, :en, :c, CAST(:d AS jsonb),"
                    " 'gateway', :g, 'system:whatsapp-gateway') ON CONFLICT (tenant_id, gateway_event_id)"
                    " WHERE gateway_event_id IS NOT NULL DO NOTHING RETURNING seq"),
                    {"t": tenant, "b": brand, "a": account if brand else None, "e": str(e.get("type"))[:63],
                     "en": e.get("engine"), "c": str(e.get("code") or "")[:64] or None,
                     "d": json.dumps(_safe_detail(e.get("detail") or {})), "g": f"{boot}:{e['seq']}"}).first()
                if ins is None or brand is None:
                    continue
                n += 1
                state = str(e.get("code") or "").lower()
                if e.get("type") == "connection.state" and state in ("init", "qr_pending", "connected",
                                                                     "disconnected", "revoked"):
                    conn.execute(text("UPDATE whatsapp_gateway_accounts SET connection_state=:s, updated_at=now()"
                                      " WHERE tenant_id=:t AND account_id=:a"), {"s": state, "t": tenant, "a": account})
                elif e.get("type") == "enforcement.blocked" and e.get("code") in BLOCKING:
                    until = (e.get("detail") or {}).get("until")
                    self.block(conn, tenant, account, str(e["code"]), actor="system:whatsapp-gateway",
                               until=datetime.fromisoformat(until.replace("Z", "+00:00")) if until else None,
                               engine=e.get("engine"))
        return n

    def ledger(self, p: Principal, account_id: str, limit: int = 200) -> list[dict[str, Any]]:
        self.internal(p)
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            self.social_account(conn, tenant, account_id, p)
            return [_row(r) for r in conn.execute(text(
                "SELECT seq, job_id, attempt, path, engine, fence, gateway_key, content_sha256, state, code,"
                " message_id, detail, synthetic, actor_id, created_at FROM whatsapp_send_ledger WHERE tenant_id=:t"
                " AND account_id=:a ORDER BY seq DESC LIMIT :l"),
                {"t": tenant, "a": account_id, "l": max(1, min(limit, 500))}).mappings()]

    def events(self, p: Principal, account_id: str, limit: int = 200) -> list[dict[str, Any]]:
        self.internal(p)
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            self.social_account(conn, tenant, account_id, p)
            return [_row(r) for r in conn.execute(text(
                "SELECT seq, event, engine, code, detail, source, actor_id, created_at FROM whatsapp_gateway_events"
                " WHERE tenant_id=:t AND account_id=:a ORDER BY seq DESC LIMIT :l"),
                {"t": tenant, "a": account_id, "l": max(1, min(limit, 500))}).mappings()]


def _gateway_view(st: dict[str, Any]) -> dict[str, Any]:
    keep = ("engine", "state", "test_account", "healthy", "restarts", "last_error", "qr_available", "kill_switch",
            "blocked", "fence", "synthetic")
    return {k: st.get(k) for k in keep}


def _safe_detail(d: dict[str, Any]) -> dict[str, Any]:
    """Defence in depth: the gateway never emits QR or session material, but nothing that looks like it is stored."""
    return {k: v for k, v in d.items() if k.lower() not in ("qr", "payload", "session", "creds", "secret", "token")}


__all__ = ["WhatsAppGatewayStore", "WhatsAppError", "MANAGE_ROLES"]
