"""Publish authorization gate (PROTOTYPE). The sole delivery path in this prototype.

Order (first failure wins; every outcome audited):
  1. scope from the authenticated principal; actor must hold role ``publisher``
  2. idempotency: per (tenant, idempotency_key) under an advisory lock. A prior ALLOW is
     sticky -> duplicate, never a second delivery. Same key + different asset/route -> DENY.
  3. platform allowlist (planning scope) and platform kill switch
  4. property required; REGULATED property (ADR-0020, PROPOSED) needs a named human
     ``release_human`` GO bound to the exact asset hash, distinct from author and caller,
     unexpired, non-synthetic -> otherwise HOLD
  4b. Mission 39 lane H: any request naming an approval, and EVERY request from a workload / runner identity
     (scheduled Temporal fires, background workers), must hold a publish authorization from
     ``core.approval_decision.publish_authorization`` (GO bound to this asset hash, unexpired, not fenced by a
     manual takeover, and the brand's independent-approval requirement satisfied, e.g. two distinct humans for
     ``dual_independent``) -> otherwise HOLD
  5. live mode: evidence must be non-synthetic; then live publishing is OFF -> DENY, unless ``publishing.live_upload`` finds every permission
     for exactly this upload (Mission 47, PROPOSED; closed by default)
  6. sandbox mode: mock delivery, receipt ``synthetic: true`` (can never satisfy a gate)

Mission 39 lane YT: ``publish(..., delivery=...)`` lets the universal publishing engine (``publishing.engine``) hand
the gate a per-call sandbox delivery (a platform adapter on a mock transport). The gate still runs every check above
first, still refuses live mode, and still records the decision; a delivery is only ever invoked in sandbox mode, and
its receipt must be ``synthetic`` (a non-synthetic receipt is refused and recorded as a DENY). The delivery's
``gate_reason`` (e.g. ``SANDBOX_DELIVERY_AMBIGUOUS``) is recorded as the ALLOW reason.

Mission 44: nothing is sent while a database transaction is open. ``publish`` authorizes and **reserves** the key
(``DELIVERY_RESERVED``, committed), decides everything once more in a short transaction right before the send
(``recheck``), sends without a transaction, then records the result. A process that dies in between leaves the
reservation: the same key is never sent a second time, its outcome is unknown and must be looked up on the platform.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy import Connection, text

from brain_nexus.config.settings import Settings
from brain_nexus.connectors import development_mode as dev
from brain_nexus.core import after_restore, audit
from brain_nexus.core import owner_toggles as ot  # Mission 41 lane H
from brain_nexus.core import property_gate, trading_signals
from brain_nexus.core.authz import AuthError, Principal, authorize_scope, require_role
from brain_nexus.core.contracts import Decision, EventStatus, PublishMode, PublishRequest
from brain_nexus.core.evidence import validate_gate_evidence
from brain_nexus.core.guardian import stop
from brain_nexus.core.release_records import live_refusal
from brain_nexus.core.separation import is_self_decision
from brain_nexus.infra.db import Database
from brain_nexus.memory import revocation
from brain_nexus.publishing import day_limit, destinations, near_repeat, platform_rules, routine
from brain_nexus.publishing.platforms import switches
from brain_nexus.publishing.platforms.descriptors import CLOSED_CODE


def _is_workload(p: Principal) -> bool:
    from brain_nexus.core.approval_decision import is_workload

    return is_workload(p)


@dataclass
class MockDelivery:
    """Sandbox delivery adapter: records deliveries in memory; no network."""

    deliveries: list[dict] = field(default_factory=list)

    def deliver(self, req: PublishRequest) -> dict:
        receipt = {
            "delivery_ref": f"sandbox-{uuid.uuid4()}",
            "platform": req.route.platform,
            "asset_sha256": req.asset_sha256,
            "synthetic": True,
            "source": "SYNTHETIC",
        }
        self.deliveries.append(receipt)
        return receipt


RESERVED = "DELIVERY_RESERVED"  # sticky: this key was handed to a delivery whose result is not recorded (yet)


class SandboxDelivery(Protocol):
    def deliver(self, req: PublishRequest) -> dict: ...


@dataclass
class PublishOutcome:
    decision: Decision
    reason: str
    duplicate: bool = False
    receipt: dict | None = None


@dataclass
class PublishGate:
    db: Database
    settings: Settings
    delivery: MockDelivery = field(default_factory=MockDelivery)
    live: Any = None  # ``live_upload.LiveUploads`` (Mission 47); without it every live request is refused

    def _audit(self, conn: Connection, p: Principal, req: PublishRequest, outcome: PublishOutcome,
               event_type: str = "publication.decided") -> None:
        s = p.scope
        env = audit.audit_envelope(
            tenant_id=s.tenant_id,
            brand_id=s.brand_id,
            property_id=s.property_id,
            actor_id=p.actor_id,
            event_type=event_type,
            task_id=req.idempotency_key,
            correlation_id=req.idempotency_key,
            idempotency_key=req.idempotency_key,
            payload_ref=f"asset:{req.asset_sha256}",
            status=EventStatus.duplicate if outcome.duplicate else (
                EventStatus.accepted if outcome.decision is Decision.ALLOW else EventStatus.rejected),
        )
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env,
                     {"decision": outcome.decision.value, "reason": outcome.reason,
                      "platform": req.route.platform, "mode": req.mode.value})

    def _regulated(self, conn: Connection, property_id: str) -> bool | None:
        row = conn.execute(text("SELECT slug, risk_class FROM properties WHERE property_id=:p"),
                           {"p": property_id}).first()
        if row is None:
            return None
        return row[1] == "REGULATED" or row[0] in self.settings.regulated_properties

    def _approval_reason(self, conn: Connection, p: Principal, req: PublishRequest) -> str | None:
        if req.approval_id is None:
            return "REGULATED_APPROVAL_REQUIRED"
        a = conn.execute(
            text(
                "SELECT tenant_id, brand_id, property_id, asset_sha256, author_id, approver_id, approver_role,"
                " approver_human, risk_class, level, decision, source, synthetic, expires_at > now() AS live"
                " FROM approvals WHERE approval_id=:a"
            ),
            {"a": req.approval_id},
        ).mappings().first()
        s = req.route.scope
        if a is None or (a["tenant_id"], a["brand_id"], a["property_id"]) != (s.tenant_id, s.brand_id, s.property_id):
            return "APPROVAL_NOT_FOUND"
        if a["synthetic"] or a["source"] != "PRIVATE_ACTUAL":
            return "SYNTHETIC_APPROVAL"
        if not a["approver_human"] or a["approver_role"] != "release_human" or not a["approver_id"]:
            return "APPROVER_NOT_NAMED_HUMAN"
        if any(is_self_decision(x, a["approver_id"]) for x in (a["author_id"], req.author_id, p.actor_id)):  # R16-02
            return "SELF_APPROVAL"
        if (blocked := revocation.approval_block(conn, a["brand_id"], req.approval_id)):  # M38 lane I tombstone/hold
            return blocked
        if a["decision"] != "GO" or a["risk_class"] != "regulated" or a["level"] != "L4_human":
            return "APPROVAL_NOT_GO"
        if a["asset_sha256"] != req.asset_sha256:
            return "ASSET_HASH_MISMATCH"
        if not a["live"]:
            return "APPROVAL_EXPIRED"
        return self._independent(conn, req)

    def _independent(self, conn: Connection, req: PublishRequest) -> str | None:
        """Mission 39 lane H: the single publish-authorization decision (core.approval_decision)."""
        from brain_nexus.core import approval_decision as AD

        if req.approval_id is None:
            return "APPROVAL_REQUIRED"
        row = AD.load(conn, req.approval_id)
        s = req.route.scope
        if row is None or (row["tenant_id"], row["brand_id"]) != (s.tenant_id, s.brand_id):
            return "APPROVAL_NOT_FOUND"
        if row["decision"] == "PENDING" and not routine.covered(conn, req.approval_id, req.asset_sha256, req.route.account_id):
            return "APPROVAL_NOT_GO"  # Mission 47: an authorization covers a piece on its own channel only
        return AD.publish_authorization(conn, row, req.asset_sha256,
                                        regulated_slugs=self.settings.regulated_properties)

    def _common(self, conn: Connection, p: Principal, req: PublishRequest) -> PublishOutcome | bool:
        """The refusals every publication shares. Otherwise: is the property regulated?"""
        platform = req.route.platform
        if platform not in self.settings.platforms.in_planning_scope:
            return PublishOutcome(Decision.DENY, "PLATFORM_DISABLED")
        if switches.closed(conn, p.scope.tenant_id, platform):  # Mission 47: read again before every request, so closing stops a running upload too
            return PublishOutcome(Decision.DENY, CLOSED_CODE)
        killed = conn.execute(
            text("SELECT 1 FROM kill_switches WHERE enabled=false AND ((level='global' AND key='*')"
                 " OR (level='tenant' AND key=:t) OR (level='brand' AND key=:b) OR (level='platform' AND key=:pl))"),
            {"t": p.scope.tenant_id, "b": req.route.scope.brand_id or "", "pl": platform},
        ).first()
        if killed:
            return PublishOutcome(Decision.DENY, "KILL_SWITCH")
        # Mission 45 (T081): what was open when a backup was put back waits for a person, whoever asks for it to go out
        key = req.idempotency_key.split(":")
        if (why := after_restore.publish_refusal(conn, p.scope.tenant_id, req.route.account_id, key[1] if key[0] == "pub" and len(key) > 1 else None)):
            return PublishOutcome(Decision.HOLD, why)
        # Mission 41 lane H (QA501-Q03-03): an owner OFF of the client, the brand or this platform refuses delivery.
        # Mission 44: an upload can take long, so an OFF no longer waits for it. The check is made again right before the
        # send and, by the YouTube adapter, before every chunk: an OFF stops an upload until its last chunk.
        if (off := ot.off_ref(conn, p.scope.tenant_id, req.route.scope.brand_id, "platform", platform, lock=True)):
            return PublishOutcome(Decision.DENY, ot.OFF_CODE)
        if req.route.scope.property_id is None:
            return PublishOutcome(Decision.DENY, "PROPERTY_REQUIRED")
        s = req.route.scope
        regulated = self._regulated(conn, s.property_id)
        if regulated is None:
            return PublishOutcome(Decision.DENY, "PROPERTY_NOT_FOUND")
        # Mission 45: the property is active with "publishing" on, and this exact way out is registered and not off
        may = property_gate.check(conn, s.tenant_id, s.brand_id, "publishing", s.property_id)
        if not may.allowed:
            return PublishOutcome(Decision.DENY, str(may.code))
        if (no := property_gate.route_refusal(conn, s.tenant_id, s.property_id, platform=platform,
                                              account_id=req.route.account_id, fmt=req.route.format, automatic=_is_workload(p))):
            return PublishOutcome(Decision(no[0]), no[1])
        if dev.publication_blocked(conn, p.scope.tenant_id, req.route.scope.brand_id, req.asset_sha256, req.approval_id):
            return PublishOutcome(Decision.DENY, dev.OUTPUT_CODE)  # Mission 44 (PROPOSED ADR-0072): test material
        if destinations.unregistered(conn, p.scope.tenant_id, req.route.scope.brand_id, req.destinations, s.property_id):
            return PublishOutcome(Decision.DENY, destinations.NOT_REGISTERED)  # Mission 45: a link leads to a registered page
        if destinations.misplaced(conn, p.scope.tenant_id, req.route.scope.brand_id, platform, req.destinations,
                                  destinations.language_of(conn, p.scope.tenant_id, req.approval_id)):
            return PublishOutcome(Decision.DENY, destinations.WRONG_PLACE)
        if destinations.no_links(conn, p.scope.tenant_id, req.route.scope.brand_id, platform, req.destinations):
            return PublishOutcome(Decision.DENY, destinations.NO_LINKS)  # T049: the approved rule of the platform
        # Mission 45 (T25, T26): a link that does not work, or a dependency that ran out, holds this publication only.
        if (why := stop.publish_refusal(conn, p.scope.tenant_id, req.route.scope.brand_id, platform, req.idempotency_key,
                                        req.asset_sha256)):
            return PublishOutcome(Decision.HOLD, why)
        # Mission 47 (PROPOSED ADR-0081): a recorded trading signal goes out only while everything it needs is there. This only holds.
        if (why := trading_signals.publish_refusal(conn, p.scope.tenant_id, req.route.scope.brand_id, platform, req.asset_sha256)):
            return PublishOutcome(Decision.HOLD, why)
        return regulated

    def _evaluate(self, conn: Connection, p: Principal, req: PublishRequest) -> PublishOutcome:
        """The decision only (ALLOW = this sandbox delivery may be handed over). Sends nothing."""
        regulated = self._common(conn, p, req)
        if isinstance(regulated, PublishOutcome):
            return regulated
        if regulated and (why := self._approval_reason(conn, p, req)):
            return PublishOutcome(Decision.HOLD, why)
        if not regulated and (req.approval_id is not None or _is_workload(p)):  # Mission 39 lane H
            if (why := self._independent(conn, req)):
                return PublishOutcome(Decision.HOLD, why)
        if (why := day_limit.unknown(conn, req)):  # Mission 45 (G46-02): by itself only within known limits; a person releases by hand elsewhere
            return PublishOutcome(Decision.HOLD, why)
        if (why := platform_rules.automatic_refusal(conn, req)):  # Mission 46 (G46-01): and only under rules somebody read lately
            return PublishOutcome(Decision.HOLD, why)
        if (why := near_repeat.at_the_gate(conn, req)):  # Mission 45 (G46-14)
            return PublishOutcome(Decision.HOLD, why)
        if req.mode is PublishMode.live:
            ok, reason = validate_gate_evidence(req.evidence)
            if not ok:
                return PublishOutcome(Decision.DENY, reason)
            # Mission 44: a sandbox delivery is a rehearsal; a real one needs a version a person approved for publication.
            from brain_nexus.media import media_status

            if (why := media_status.publication_refusal(conn, p.scope.tenant_id, req.route.scope.brand_id, req.asset_sha256,
                                                        req.approval_id)):
                return PublishOutcome(Decision.DENY, why)
            if (why := self.live.at_the_gate(conn, req) if self.live is not None else "LIVE_PUBLISHING_OFF"):
                return PublishOutcome(Decision.DENY if why == "LIVE_PUBLISHING_OFF" else Decision.HOLD, why)
        if (wait := day_limit.not_now(conn, req)):
            return PublishOutcome(Decision.HOLD, wait)  # Mission 45: later it may go
        return PublishOutcome(Decision.ALLOW, RESERVED)

    def recheck(self, p: Principal, req: PublishRequest) -> PublishOutcome | None:
        """The same decision, read again in its own short transaction. ``None`` = still allowed."""
        with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            out = self._evaluate(conn, p, req)
        return None if out.decision is Decision.ALLOW else out

    @staticmethod
    def _lock(conn: Connection, tenant: str, key: str) -> None:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('publish:' || :t || ':' || :k))"),
                     {"t": tenant, "k": key})

    def _send(self, p: Principal, req: PublishRequest, delivery: SandboxDelivery) -> PublishOutcome:
        """The send itself. No transaction is open here."""
        if (refused := self.recheck(p, req)) is not None:
            return refused
        receipt = delivery.deliver(req)
        if (why := receipt.get("refused")):  # a later check of the adapter said no; nothing exists on the platform
            return PublishOutcome(Decision(why["decision"]), str(why["code"]))
        if req.mode is PublishMode.live:  # Mission 47: a stand-in never answers for a real upload
            if receipt.get("synthetic") is not False:
                return PublishOutcome(Decision.DENY, "SYNTHETIC_LIVE_RECEIPT")
        elif receipt.get("synthetic") is not True:  # sandbox deliveries are synthetic by construction
            return PublishOutcome(Decision.DENY, "NON_SYNTHETIC_SANDBOX_RECEIPT")
        return PublishOutcome(Decision.ALLOW, str(receipt.get("gate_reason") or "SANDBOX_DELIVERED"), receipt=receipt)

    def publish(self, p: Principal, req: PublishRequest, *, delivery: SandboxDelivery | None = None) -> PublishOutcome:
        try:
            authorize_scope(p, req.route.scope)
            require_role(p, "publisher")
        except AuthError as e:
            outcome = PublishOutcome(Decision.DENY, e.code.value)
            with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
                self._audit(conn, p, req, outcome)
            return outcome
        s = p.scope
        with self.db.scoped(s.tenant_id, s.brand_id) as conn:
            self._lock(conn, s.tenant_id, req.idempotency_key)
            prior = conn.execute(
                text("SELECT platform, asset_sha256, property_id, decision, reason, delivery_ref FROM publish_records"
                     " WHERE tenant_id=:t AND idempotency_key=:k FOR UPDATE"),
                {"t": s.tenant_id, "k": req.idempotency_key},
            ).mappings().first()
            if prior is not None:
                if (prior["platform"], prior["asset_sha256"], prior["property_id"]) != (
                        req.route.platform, req.asset_sha256, s.property_id):
                    outcome = PublishOutcome(Decision.DENY, "IDEMPOTENCY_CONFLICT")
                    self._audit(conn, p, req, outcome)
                    return outcome
                if prior["decision"] == Decision.ALLOW.value:
                    conn.execute(text("UPDATE publish_records SET attempts = attempts + 1"
                                      " WHERE tenant_id=:t AND idempotency_key=:k"),
                                 {"t": s.tenant_id, "k": req.idempotency_key})
                    outcome = PublishOutcome(Decision.ALLOW, prior["reason"], duplicate=True,
                                             receipt={"delivery_ref": prior["delivery_ref"], "synthetic": req.mode is PublishMode.sandbox})
                    self._audit(conn, p, req, outcome)
                    return outcome
            outcome = self._evaluate(conn, p, req)
            reserved, practice = outcome.decision is Decision.ALLOW, req.mode is PublishMode.sandbox
            params = {
                "t": s.tenant_id, "k": req.idempotency_key, "b": s.brand_id, "p": s.property_id,
                "pl": req.route.platform, "h": req.asset_sha256, "m": req.mode.value,
                "d": outcome.decision.value, "r": outcome.reason, "ref": None, "syn": reserved and practice,
            }
            if prior is None:
                conn.execute(text(
                    "INSERT INTO publish_records (tenant_id, idempotency_key, brand_id, property_id, platform,"
                    " asset_sha256, mode, decision, reason, delivery_ref, synthetic)"
                    " VALUES (:t, :k, :b, :p, :pl, :h, :m, :d, :r, :ref, :syn)"), params)
            else:  # prior DENY/HOLD: re-evaluated; record updated
                conn.execute(text(
                    "UPDATE publish_records SET mode=:m, decision=:d, reason=:r, delivery_ref=:ref, synthetic=:syn,"
                    " attempts = attempts + 1 WHERE tenant_id=:t AND idempotency_key=:k"), params)
            self._audit(conn, p, req, outcome, "publication.reserved" if reserved else "publication.decided")
        if not reserved:
            return outcome
        outcome = self._send(p, req, delivery or self.delivery)  # no transaction; a crash here keeps the reservation
        with self.db.scoped(s.tenant_id, s.brand_id) as conn:
            self._lock(conn, s.tenant_id, req.idempotency_key)
            conn.execute(text(
                "UPDATE publish_records SET decision=:d, reason=:r, delivery_ref=:ref, synthetic=:syn"
                " WHERE tenant_id=:t AND idempotency_key=:k"),
                {"t": s.tenant_id, "k": req.idempotency_key, "d": outcome.decision.value, "r": outcome.reason,
                 "ref": outcome.receipt["delivery_ref"] if outcome.receipt else None, "syn": bool(outcome.receipt) and practice})
            self._audit(conn, p, req, outcome)
        return outcome

    # ---- manual release (Mission 44, PROPOSED ADR-0075) --------------------------------------------------
    def common_refusal(self, conn: Connection, p: Principal, req: PublishRequest) -> str | None:
        out = self._common(conn, p, req)
        return out.reason if isinstance(out, PublishOutcome) else None

    def open_manual_release(self, conn: Connection, p: Principal, req: PublishRequest, release_id: uuid.UUID
                            ) -> PublishOutcome:
        """Record that one person may post one released update by hand. Sends nothing.
        The caller (``publishing.manual_release``) has just made every check of the release in this transaction; the gate
        checks the common refusals and the GO again itself and hands out each key once."""
        s = req.route.scope
        try:
            require_role(p, "publisher")
        except AuthError as e:
            return PublishOutcome(Decision.DENY, e.code.value)
        self._lock(conn, s.tenant_id, req.idempotency_key)
        if (why := self.common_refusal(conn, p, req)):
            return PublishOutcome(Decision.DENY, why)
        # Mission 45: on a server something goes live only from a build that named people cleared for this place.
        if (why := live_refusal(conn, self.settings.env, s.tenant_id, s.brand_id, s.property_id, req.route.platform)):
            return PublishOutcome(Decision.DENY, why)
        if (why := platform_rules.release_refusal(conn, s.tenant_id, s.brand_id or "", req.route.platform, req.approval_id, req.destinations)):
            return PublishOutcome(Decision.HOLD, why)  # Mission 46 (G46-01, T048): the official rules, and the pages it leads to
        if (why := near_repeat.at_the_gate(conn, req)):  # Mission 45 (G46-14): it says nearly the same as an earlier post
            return PublishOutcome(Decision.HOLD, why)
        if (wait := day_limit.not_now(conn, req)):
            return PublishOutcome(Decision.HOLD, wait)
        from brain_nexus.media import media_status

        if (why := media_status.publication_refusal(conn, s.tenant_id, s.brand_id, req.asset_sha256, req.approval_id)):
            return PublishOutcome(Decision.DENY, why)
        go = conn.execute(text(
            "SELECT 1 FROM manual_releases WHERE release_id=:r AND tenant_id=:t AND brand_id=:b AND asset_sha256=:h"
            " AND approval_id=:a AND (state='GO' OR (state='REQUESTED' AND authorization_id IS NOT NULL)) AND expires_at > clock_timestamp()"),
            {"r": release_id, "t": s.tenant_id, "b": s.brand_id, "h": req.asset_sha256, "a": req.approval_id}).first()
        if go is None or req.mode is not PublishMode.live or req.route.platform not in ("whatsapp", "youtube"):
            return PublishOutcome(Decision.DENY, "RELEASE_NOT_GO")
        if conn.execute(text("SELECT 1 FROM publish_records WHERE tenant_id=:t AND idempotency_key=:k"),
                        {"t": s.tenant_id, "k": req.idempotency_key}).first() is not None:
            return PublishOutcome(Decision.DENY, "RELEASE_ALREADY_USED")
        out = PublishOutcome(Decision.ALLOW, "MANUAL_RELEASE_OPENED")
        conn.execute(text(
            "INSERT INTO publish_records (tenant_id, idempotency_key, brand_id, property_id, platform, asset_sha256, mode,"
            " decision, reason, delivery_ref, synthetic) VALUES (:t, :k, :b, :p, :pl, :h, :m, :d, :r, NULL, false)"),
            {"t": s.tenant_id, "k": req.idempotency_key, "b": s.brand_id, "p": s.property_id, "pl": req.route.platform,
             "h": req.asset_sha256, "m": req.mode.value, "d": out.decision.value, "r": out.reason})
        self._audit(conn, p, req, out, "publication.manual_release_opened")
        return out
