"""Mission 41 lane H: owner toggles, the write side and the four-state status (RC4 QA501-Q03-03, task T15;
sandbox, pre-T00). Migration ``0045_rc4_governance``; the gates read through ``core.owner_toggles``.

For every governed scope four states are reported and never conflated:
* ``requested``: what an owner asked for (the newest ``owner_toggle_events`` row of that exact scope; none = not
  recorded), with any broader OFF it inherits;
* ``approved``: the independent approval records that already exist (provider activation records, the platform
  scope registry, the approved automation version, the client / brand lifecycle). A toggle is never one of them;
* ``staged``: staged limits, the staging-evaluation authorization and the bounded GO (providers); sandbox-only
  delivery (platforms); armed schedules and the client's run limits (automations);
* ``live``: the effective state, computed from those records, the env flags and the kill switches, with every
  blocking code. ``LIVE`` only when real execution would be admitted now; ``SANDBOX_ONLY`` when sandbox work is
  admitted and real work is not; ``OFF`` when nothing is admitted. Missing data is ``not reported``, never zero.

OFF is an explicit human action (scope, actor, reason, audit, idempotency key). In the same transaction it cancels
the scope's queued automation runs and pauses its schedules (``AutomationStore.owner_toggle_off``), cancels its
publication jobs that have not started (``PublishingEngine.cancel_for_owner_toggle``) and releases its open spend
reservations that no call has used (``release_reservation``). Work already in flight (a running run, a DELIVERING
job, a SENT provider request) is refused at its next gate. OFF deletes nothing. ON only records the request: nothing
resumes and nothing becomes live by itself (a human resumes a paused schedule; live still needs every approval and
GO record). A toggle carries no cap and cannot raise one.

Who: a human tenant-wide ``tenant_admin`` of the client, or a platform admin naming the client (writes); internal
principals of the client read (a brand-scoped one sees its own brand only). Client viewers and machine principals
are refused. Cross-client access is refused by the code and again by FORCE RLS.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import audit
from brain_nexus.core import owner_toggles as OT
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, is_platform_admin, require_client_admin, row, target_tenant
from brain_nexus.core.contracts import EventStatus, format_utc
from brain_nexus.infra.db import Database

NOT_REPORTED = "not reported"
PROVIDER_ROUTES = ("openai", "elevenlabs", "heygen", "cloudinary")  # the real provider routes shown by default
ACTIVATION_KINDS = ("OWNER_VERIFY", "PROVIDER_APPROVE", "BILLING_APPROVE")
_KEY_LIMIT = 200  # ids listed per effect (counts are always complete)


def _iso(v: Any) -> Any:
    """The wire format (RFC 3339 UTC, milliseconds); None stays None."""
    return format_utc(v) if isinstance(v, datetime) else v


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def known_providers() -> list[str]:
    from brain_nexus.connectors.provider_gateway import DEFAULT_REGISTRY

    return sorted(set(DEFAULT_REGISTRY) | {"cloudinary"})


def known_platforms() -> list[str]:
    from brain_nexus.publishing.platforms.descriptors import DESCRIPTORS

    return sorted(DESCRIPTORS)


@dataclass
class OwnerToggles:
    db: Database
    settings: Settings

    # ---- authorization --------------------------------------------------------------------------------------
    @staticmethod
    def _reader(p: Principal, tenant_id: str | None, brand_id: str | None) -> tuple[str, str | None]:
        if is_client(p) or not p.human:
            raise ClientError(403, "FORBIDDEN", "owner toggles are read by human internal principals of the client")
        tid = target_tenant(p, tenant_id)
        if not is_platform_admin(p) and p.scope.brand_id is not None:
            if brand_id not in (None, p.scope.brand_id):
                raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
            brand_id = p.scope.brand_id
        return tid, brand_id

    # ---- write ------------------------------------------------------------------------------------------------
    def set(self, p: Principal, body: dict[str, Any], idempotency_key: str | None) -> dict[str, Any]:
        tid = target_tenant(p, body.get("tenant_id"))
        require_client_admin(p, tid)  # human tenant-wide tenant_admin of this client, or a platform admin
        if not idempotency_key or not 8 <= len(idempotency_key) <= 200:
            raise ClientError(400, "IDEMPOTENCY_KEY_REQUIRED", "an Idempotency-Key header (8-200 characters) is required")
        kind, key = body.get("scope_kind"), (body.get("scope_key") or "*")
        brand, requested = body.get("brand_id"), body.get("requested")
        reason = (body.get("reason") or "").strip()
        if kind not in OT.KINDS:
            raise ClientError(422, "VALIDATION_FAILED", "scope_kind must be one of " + ", ".join(OT.KINDS))
        if requested not in ("ON", "OFF"):
            raise ClientError(422, "VALIDATION_FAILED", "requested must be ON or OFF")
        if not 3 <= len(reason) <= 500:
            raise ClientError(422, "VALIDATION_FAILED", "a reason (3-500 characters) is required")
        if kind == "all" and key != "*":
            raise ClientError(422, "VALIDATION_FAILED", "scope_kind 'all' takes scope_key '*'")
        if kind == "provider" and key != "*" and key not in known_providers():
            raise ClientError(422, "VALIDATION_FAILED", "unknown provider route", {"known": known_providers()})
        if kind == "platform" and key != "*" and key not in known_platforms():
            raise ClientError(422, "VALIDATION_FAILED", "unknown platform", {"known": known_platforms()})
        req = {"tenant_id": tid, "brand_id": brand, "scope_kind": kind, "scope_key": key, "requested": requested,
               "reason": reason}
        req_sha = _sha(req)
        with self.db.scoped(tid) as conn:
            OT.lock_exclusive(conn, tid)  # waits for in-progress gate transactions; serializes toggles per client
            prior = conn.execute(text("SELECT * FROM owner_toggle_events WHERE tenant_id=:t AND idempotency_key=:k"),
                                 {"t": tid, "k": idempotency_key}).mappings().first()
            if prior is not None:
                if prior["request_sha256"] != req_sha:
                    raise ClientError(409, "IDEMPOTENCY_CONFLICT", "this Idempotency-Key was used for another request")
                return {**self._event_view(prior), "created": False}
            if brand is not None and conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                                                  {"b": brand, "t": tid}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found for this client")
            if kind == "automation" and key != "*":
                try:
                    aid = uuid.UUID(key)
                except ValueError:
                    raise ClientError(422, "VALIDATION_FAILED", "scope_key is an automation id or '*'") from None
                a_brand = conn.execute(text("SELECT brand_id FROM automations WHERE tenant_id=:t AND automation_id=:a"),
                                       {"t": tid, "a": aid}).scalar()
                if a_brand is None:
                    raise ClientError(404, "NOT_FOUND", "automation not found for this client")
                if brand not in (None, a_brand):
                    raise ClientError(422, "VALIDATION_FAILED", "the automation belongs to another brand")
                brand = a_brand  # an automation toggle is recorded on the automation's own brand
                key = str(aid)
            eid = str(uuid.uuid4())
            toggle = {"event_id": eid, "scope": OT.scope_label(brand, kind, key)}
            effects = (self._off(conn, p, tid, brand, kind, key, toggle) if requested == "OFF" else
                       {"note": "ON records the request only: nothing resumes and nothing becomes live by itself"})
            try:
                with conn.begin_nested():
                    ev = conn.execute(text(
                        "INSERT INTO owner_toggle_events (event_id, tenant_id, brand_id, scope_kind, scope_key,"
                        " requested, reason, actor_id, actor_user, actor_human, idempotency_key, request_sha256,"
                        " effects) VALUES (:e, :t, :b, :k, :key, :r, :why, :a, :u, true, :idem, :sha,"
                        " CAST(:fx AS jsonb)) RETURNING *"),
                        {"e": eid, "t": tid, "b": brand, "k": kind, "key": key, "r": requested, "why": reason,
                         "a": p.actor_id, "u": p.user_id, "idem": idempotency_key, "sha": req_sha,
                         "fx": json.dumps(effects, default=str)}).mappings().one()
            except IntegrityError:
                raise ClientError(409, "IDEMPOTENCY_CONFLICT", "a concurrent request used this Idempotency-Key") from None
            self._audit(conn, tid, brand, p.actor_id, f"owner_toggle.{requested.lower()}", eid,
                        {"scope_kind": kind, "scope_key": key, "brand_id": brand, "reason": reason,
                         "effects": _counts(effects)})
            out = {**self._event_view(ev), "created": True}
        if requested == "OFF" and effects.get("paused_schedules"):
            from brain_nexus.workflows.automation.store import AutomationStore

            AutomationStore(self.db, self.settings)._sync(tid, effects["paused_schedules"])  # DB -> Temporal
        return out

    def _off(self, conn: Any, p: Principal, tid: str, brand: str | None, kind: str, key: str,
             toggle: dict[str, Any]) -> dict[str, Any]:
        from brain_nexus.connectors.provider_gateway import release_reservation
        from brain_nexus.publishing.engine.registry import AdapterRegistry
        from brain_nexus.publishing.engine.service import PublishingEngine
        from brain_nexus.workflows.automation.store import AutomationStore

        fx: dict[str, Any] = {"toggle": toggle["event_id"], "scope": toggle["scope"], "cancelled_runs": [],
                              "paused_schedules": [], "cancelled_jobs": [], "released_reservations": [],
                              "released_microcredits": 0, "in_flight_left_to_next_gate": {}}
        if kind in ("all", "automation"):
            d = AutomationStore(self.db, self.settings).owner_toggle_off(
                conn, tid, brand, None if key == "*" else key, toggle, p.actor_id)
            fx["cancelled_runs"], fx["paused_schedules"] = d["cancelled_runs"], d["paused_schedules"]
            fx["replaced_cascade_causes"] = d["replaced_cascade_causes"]
            fx["in_flight_left_to_next_gate"]["running_runs"] = d["running_runs_left_to_next_gate"]
        if kind in ("all", "platform"):
            eng = PublishingEngine(self.db, self.settings, AdapterRegistry())
            fx["cancelled_jobs"] = eng.cancel_for_owner_toggle(
                conn, tenant=tid, brand=brand, platform=None if key == "*" or kind == "all" else key,
                actor=p.actor_id, toggle=toggle)
            fx["in_flight_left_to_next_gate"]["delivering_jobs"] = int(conn.execute(text(
                "SELECT count(*) FROM publication_jobs WHERE tenant_id=:t AND state='DELIVERING'"
                " AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND (CAST(:pl AS text) IS NULL OR platform=:pl)"),
                {"t": tid, "b": brand, "pl": None if key == "*" or kind == "all" else key}).scalar_one())
        if kind in ("all", "provider"):
            prov = None if key == "*" or kind == "all" else key
            # an open reservation that no call has used: no request SENT / settled / uncertain under it and no
            # legacy invocation recorded for it. One that a call used is settled by its owner (the spend that
            # happened stays recorded); its next request is refused at the gateway.
            rids = conn.execute(text(
                "SELECT r.reservation_id, r.amount_microcredits FROM spend_reservations r WHERE r.tenant_id=:t"
                " AND r.state='RESERVED' AND (CAST(:b AS text) IS NULL OR r.brand_id=:b)"
                " AND (CAST(:p AS text) IS NULL OR r.provider_id=:p)"
                " AND NOT EXISTS (SELECT 1 FROM provider_requests q WHERE q.reservation_id = r.reservation_id"
                "   AND q.state IN ('SENT', 'SUCCEEDED', 'UNCERTAIN', 'RECONCILED'))"
                " AND NOT EXISTS (SELECT 1 FROM audit_log l WHERE l.event->'envelope'->>'event_type'='provider.invoked'"
                "   AND l.event->'detail'->>'reservation_id' = CAST(r.reservation_id AS text))"
                " ORDER BY r.created_at FOR UPDATE OF r"), {"t": tid, "b": brand, "p": prov}).all()
            for rid, amount in rids:
                if release_reservation(conn, rid):
                    fx["released_reservations"].append(str(rid))
                    fx["released_microcredits"] += int(amount)
            fx["in_flight_left_to_next_gate"]["sent_requests"] = int(conn.execute(text(
                "SELECT count(*) FROM provider_requests WHERE tenant_id=:t AND state='SENT'"
                " AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND (CAST(:p AS text) IS NULL OR provider_id=:p)"),
                {"t": tid, "b": brand, "p": prov}).scalar_one())
        for k in ("cancelled_runs", "paused_schedules", "cancelled_jobs", "released_reservations"):
            fx[f"{k}_count"] = len(fx[k])
            fx[k] = fx[k][:_KEY_LIMIT]
        return fx

    def _audit(self, conn: Any, tenant: str, brand: str | None, actor: str, event: str, ref: str,
               detail: dict[str, Any]) -> None:
        env = audit.audit_envelope(
            tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type=event, task_id=ref,
            correlation_id=ref, idempotency_key=f"{ref}:{event}:{uuid.uuid4()}", payload_ref=f"owner_toggle:{ref}",
            status=EventStatus.accepted)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    @staticmethod
    def _event_view(r: Any) -> dict[str, Any]:
        d = row(r)
        return {k: d.get(k) for k in ("event_id", "tenant_id", "brand_id", "scope_kind", "scope_key", "requested",
                                      "reason", "actor_id", "created_at", "effects")} | {
            "event_id": str(d["event_id"]), "scope": OT.scope_label(d.get("brand_id"), d["scope_kind"], d["scope_key"])}

    # ---- read: the four states ----------------------------------------------------------------------------
    def status(self, p: Principal, tenant_id: str | None = None, brand_id: str | None = None) -> dict[str, Any]:
        from brain_nexus.connectors import activation_b91 as act
        from brain_nexus.connectors import gateway_policy as gp
        from brain_nexus.connectors import staging_usage as su
        from brain_nexus.connectors.provider_gateway import APPROVED_DECISIONS, DEFAULT_REGISTRY
        from brain_nexus.publishing.platforms.descriptors import DESCRIPTORS

        tid, only_brand = self._reader(p, tenant_id, brand_id)
        with self.db.scoped(tid) as conn:
            client_status = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
            if client_status is None:
                raise ClientError(404, "NOT_FOUND", "client not found")
            brands = [dict(r) for r in conn.execute(text(
                "SELECT brand_id, name, status FROM brands WHERE tenant_id=:t AND (CAST(:b AS text) IS NULL OR"
                " brand_id=:b) ORDER BY brand_id"), {"t": tid, "b": only_brand}).mappings()]
            if only_brand and not brands:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            latest = {(r["brand_id"], r["scope_kind"], r["scope_key"]): dict(r) for r in conn.execute(text(
                "SELECT DISTINCT ON (coalesce(brand_id, ''), scope_kind, scope_key) * FROM owner_toggle_events"
                " WHERE tenant_id=:t ORDER BY coalesce(brand_id, ''), scope_kind, scope_key, seq DESC"),
                {"t": tid}).mappings()}
            kills = {(r[0], r[1]) for r in conn.execute(text("SELECT level, key FROM kill_switches WHERE enabled=false"))}
            shutdown = su.shutdown_active(conn, tid, None)
            providers = {}
            for prov in PROVIDER_ROUTES:
                recs = {k: act.latest(conn, tid, prov, k) for k in (*ACTIVATION_KINDS, "GO")}
                auth = su.active_authorization(conn, tid, prov)
                providers[prov] = (recs, auth)
            automations = [dict(r) for r in conn.execute(text(
                "SELECT a.automation_id, a.brand_id, a.name, a.status, a.approved_version, v.approved_by,"
                " v.approved_at FROM automations a LEFT JOIN automation_versions v ON v.automation_id = a.automation_id"
                " AND v.version = a.approved_version WHERE a.tenant_id=:t AND (CAST(:b AS text) IS NULL OR"
                " a.brand_id=:b) ORDER BY a.created_at LIMIT 200"), {"t": tid, "b": only_brand}).mappings()]
            sched = {}
            for r in conn.execute(text("SELECT automation_id, status, count(*) AS n FROM automation_schedules"
                                       " WHERE tenant_id=:t GROUP BY automation_id, status"), {"t": tid}).mappings():
                sched.setdefault(str(r["automation_id"]), {})[r["status"]] = int(r["n"])
            limits = conn.execute(text("SELECT max_concurrent_runs, spend_limit_microcredits FROM client_entitlements"
                                       " WHERE tenant_id=:t"), {"t": tid}).mappings().first()
            events = [self._event_view(r) for r in conn.execute(text(
                "SELECT * FROM owner_toggle_events WHERE tenant_id=:t AND (CAST(:b AS text) IS NULL OR brand_id IS NULL"
                " OR brand_id=:b) ORDER BY seq DESC LIMIT 50"), {"t": tid, "b": only_brand}).mappings()]

        real_enabled = gp.real_execution_enabled(None)
        brand_status = {b["brand_id"]: b["status"] for b in brands}

        def requested(b: str | None, kind: str, key: str) -> dict[str, Any]:
            """The newest event of this exact scope, plus the broadest OFF it inherits (core.owner_toggles.off_ref
            applies the same scopes)."""
            own = latest.get((b, kind, key))
            ancestors: list[tuple[str | None, str, str]] = []
            for c in ((None, "all", "*"), (b, "all", "*"), (None, kind, "*"), (b, kind, "*"), (None, kind, key)):
                if c != (b, kind, key) and c not in ancestors:
                    ancestors.append(c)
            inherited = None
            for c in ancestors:
                e = latest.get(c)
                if e is not None and e["requested"] == "OFF":
                    inherited = {"event_id": str(e["event_id"]), "scope": OT.scope_label(*c), "reason": e["reason"]}
                    break
            state = own["requested"] if own else "NOT_RECORDED"
            return {"state": state, "event_id": str(own["event_id"]) if own else None,
                    "actor_id": own["actor_id"] if own else None, "reason": own["reason"] if own else None,
                    "recorded_at": _iso(own["created_at"]) if own else None, "inherited_off": inherited,
                    "effective": "OFF" if state == "OFF" or inherited else state}

        def kill_codes(*pairs: tuple[str, str]) -> list[str]:
            out = []
            for lvl, k in (("global", "*"), ("tenant", tid), *pairs):
                if (lvl, k) in kills:
                    out.append(f"KILL_SWITCH_{lvl.upper()}")
            return out

        def live(real_blockers: list[str], sandbox_blockers: list[str], *, sandbox: bool = True) -> dict[str, Any]:
            """LIVE only when real work would be admitted now; SANDBOX_ONLY when only sandbox work is; else OFF.
            A real provider route takes no sandbox work (``sandbox_work`` NOT_APPLICABLE)."""
            real = sorted(set(real_blockers + sandbox_blockers))
            if not sandbox:
                return {"state": "LIVE" if not real else "OFF", "real_admitted": not real,
                        "sandbox_work": "NOT_APPLICABLE", "real_blocked_by": real, "sandbox_blocked_by": []}
            sb = sorted(set(sandbox_blockers))
            return {"state": "LIVE" if not real else ("SANDBOX_ONLY" if not sb else "OFF"), "real_admitted": not real,
                    "sandbox_work": "REFUSED" if sb else "ADMITTED", "real_blocked_by": real, "sandbox_blocked_by": sb}

        def base_blockers(b: str | None, req: dict[str, Any]) -> list[str]:
            out = [] if client_status == "active" else [f"CLIENT_{str(client_status).upper()}"]
            if b is not None and brand_status.get(b) not in (None, "active"):
                out.append("BRAND_NOT_ACTIVE")
            if req["effective"] == "OFF":
                out.append(OT.OFF_CODE)
            return out

        env_codes = [] if real_enabled else ["REAL_EXECUTION_DISABLED"]
        scopes: list[dict[str, Any]] = []
        # client and brands
        for b in [None, *[x["brand_id"] for x in brands]]:
            if only_brand and b is None:
                continue
            req = requested(b, "all", "*")
            lc = client_status if b is None else brand_status.get(b)
            scopes.append({
                "scope": {"kind": "client" if b is None else "brand", "scope_kind": "all", "scope_key": "*",
                          "brand_id": b, "label": OT.scope_label(b, "all", "*")},
                "requested": req,
                "approved": {"state": str(lc).upper(), "source": "client lifecycle (platform admin)" if b is None
                             else "brand lifecycle (client admin)"},
                "staged": {"state": "NOT_APPLICABLE"},
                "live": live(env_codes, base_blockers(b, req) + kill_codes())})
        # provider routes
        extra = sorted({(k[0], k[2]) for k in latest if k[1] == "provider" and k[0] is not None
                        and (only_brand is None or k[0] == only_brand)})
        for b, prov in [(None, x) for x in PROVIDER_ROUTES] + [(b, x) for b, x in extra if x in PROVIDER_ROUTES]:
            recs, auth = providers[prov]
            have = [k for k in ACTIVATION_KINDS if recs.get(k)]
            spec = DEFAULT_REGISTRY.get(prov)
            go = recs.get("GO")
            bill = recs.get("BILLING_APPROVE") or {}
            req = requested(b, "provider", prov)
            missing = [c for k, c in (("OWNER_VERIFY", "OWNER_VERIFICATION_PENDING"),
                                      ("PROVIDER_APPROVE", "PROVIDER_APPROVAL_MISSING"),
                                      ("BILLING_APPROVE", "BILLING_APPROVAL_MISSING")) if not recs.get(k)]
            real = env_codes + missing + ([] if go else ["HUMAN_GO_MISSING"]) + \
                ([] if auth else ["STAGING_AUTHORIZATION_MISSING"]) + (["STAGING_SHUTDOWN"] if shutdown else [])
            if prov != "cloudinary" and (spec is None or spec.decision not in APPROVED_DECISIONS):
                real.append("PROVIDER_NOT_APPROVED_IN_REGISTRY")
            scopes.append({
                "scope": {"kind": "provider", "scope_kind": "provider", "scope_key": prov, "brand_id": b,
                          "label": OT.scope_label(b, "provider", prov)},
                "requested": req,
                "approved": {"state": "APPROVED" if len(have) == len(ACTIVATION_KINDS) else
                             ("PARTIAL" if have else "NOT_APPROVED"),
                             "records": {k.lower(): ({"actor_id": recs[k]["actor_id"],
                                                      "recorded_at": _iso(recs[k]["created_at"]),
                                                      "expires_at": _iso(recs[k]["expires_at"])}
                                                     if recs.get(k) else None) for k in ACTIVATION_KINDS},
                             "registry_decision": spec.decision if spec else NOT_REPORTED,
                             "source": "provider activation records (owner verify, provider approve, billing approve)"},
                "staged": {"state": "STAGED" if (go and auth) else ("PARTIAL" if (go or auth) else "NOT_STAGED"),
                           "staging_authorization": ({"expires_at": _iso(auth.get("expires_at")),
                                                      "allowed_models": list(auth.get("allowed_models") or [])}
                                                     if auth else None),
                           "go": ({"actor_id": go["actor_id"], "expires_at": _iso(go["expires_at"]),
                                   "max_requests": go["max_requests"]} if go else None),
                           "staged_limits": ({k: bill.get(k) for k in ("max_microcredits", "per_request_max_microcredits",
                                                                       "per_run_max_microcredits",
                                                                       "daily_max_microcredits", "max_requests")}
                                             if bill else NOT_REPORTED)},
                "live": live(real + kill_codes(("provider", prov)), base_blockers(b, req), sandbox=False)})
        # publishing platforms
        extra = sorted({(k[0], k[2]) for k in latest if k[1] == "platform" and k[0] is not None
                        and (only_brand is None or k[0] == only_brand)})
        for b, pl in [(None, x) for x in sorted(DESCRIPTORS)] + [(b, x) for b, x in extra if x in DESCRIPTORS]:
            d = DESCRIPTORS[pl]
            req = requested(b, "platform", pl)
            planning = d.state == "ENABLED_PLANNING"
            sandbox_block = base_blockers(b, req) + kill_codes(("platform", pl)) + \
                ([] if planning else [f"PLATFORM_{d.state}"])
            scopes.append({
                "scope": {"kind": "platform", "scope_kind": "platform", "scope_key": pl, "brand_id": b,
                          "label": OT.scope_label(b, "platform", pl)},
                "requested": req,
                "approved": {"state": "APPROVED_FOR_PLANNING" if planning else "NOT_APPROVED", "descriptor": d.state,
                             "source": "platform scope registry (publishing.platforms.descriptors)"},
                "staged": {"state": "SANDBOX_DELIVERY_ONLY" if planning else "NOT_STAGED",
                           "canary": NOT_REPORTED},
                "live": live(["LIVE_PUBLISHING_OFF"], sandbox_block)})
        # automations
        for a in automations:
            aid, b = str(a["automation_id"]), a["brand_id"]
            req = requested(b, "automation", aid)
            s = sched.get(aid, {})
            block = base_blockers(b, req)
            if a["status"] != "active":
                block.append("AUTOMATION_NOT_ACTIVE")
            if not a["approved_version"]:
                block.append("APPROVAL_REQUIRED")
            scopes.append({
                "scope": {"kind": "automation", "scope_kind": "automation", "scope_key": aid, "brand_id": b,
                          "label": a["name"]},
                "requested": req,
                "approved": {"state": "APPROVED" if a["approved_version"] else "NOT_APPROVED",
                             "version": a["approved_version"], "approved_by": a["approved_by"],
                             "approved_at": _iso(a["approved_at"]),
                             "source": "approved automation version (an approver other than its author)"},
                "staged": {"state": "SCHEDULED" if s.get("active") else "NOT_SCHEDULED", "schedules": s,
                           "limits": (dict(limits) if limits else NOT_REPORTED)},
                "live": live(["SANDBOX_AUTOMATION_ONLY"], block + kill_codes())})
        return {"tenant_id": tid, "brand_id": only_brand, "generated_at": format_utc(datetime.now(timezone.utc)),
                "env": {"real_execution_enabled": real_enabled, "staging_shutdown": shutdown},
                "scopes": scopes, "events": events,
                "rules": ["ON records the request only: it never resumes work and never makes anything live",
                          "a toggle carries no cap and cannot raise one",
                          "OFF cancels queued work and releases unused reservations; in-flight work is refused at "
                          "its next gate; history is never deleted"]}


def _counts(fx: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in fx.items() if k.endswith("_count") or k in ("released_microcredits",
                                                                          "in_flight_left_to_next_gate", "note")}


__all__ = ["NOT_REPORTED", "OwnerToggles", "PROVIDER_ROUTES", "known_platforms", "known_providers"]
