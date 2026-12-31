"""Universal publishing engine (migration 0032 ``publication_jobs`` / ``publication_job_events``; Mission 39 lane YT;
sandbox, pre-T00; PROPOSED beyond RC4 where marked in the docs).

Deterministic code decides everything here (never an LLM). Order for **submit** (first failure wins; refusals are
returned, accepted jobs are audited):

  1. principal: internal (never a client), role ``publisher`` or ``brand_editor``; machine principals allowed
     (automation) and recorded as ``automated``
  2. destination registry: the social account (tenant/brand scope via forced RLS) -> its platform -> the adapter via
     ``AdapterRegistry.resolve`` (disabled platforms refused before any lookup)
  3. capability discovery: the job's format must be declared by the adapter
  4. content format validation (adapter) and policy (adapter: disclosures, audience)
  5. schedule validation: ``not_before`` in the future and at most 365 days ahead
  6. idempotency: ``Idempotency-Key`` (same key + same request -> the same job; different request -> 409) and the
     **billable key** sha256(platform, account, asset sha256, content version): a second job for the same billable
     work is refused (``DUPLICATE_PUBLICATION``) whatever key it carries -> never uploaded twice

**execute** (one attempt; Temporal activity or an explicit human call):

  * job must be ``PENDING`` / ``FAILED_RETRYABLE`` (due) / ``HELD``; ``RECONCILE_REQUIRED`` is refused until a
    reconciliation (``RECONCILIATION_REQUIRED``); ``PUBLISHED`` returns the job unchanged (idempotent)
  * manual takeover (``core.takeover``): an automated job is HELD while a takeover is active
    (``TAKEOVER_ACTIVE``) or when the brand's fence moved since the job was queued (``TAKEOVER_FENCED``)
  * account authorization (adapter: connection healthy, not revoked / needs-reauth), account eligibility
  * approval verification: a regulated property is decided by the gate (named human ``release_human`` GO); any other
    account with ``approval_required`` needs a GO approval on the exact asset hash, by someone other than the job's
    author and the caller, unexpired, not revoked (``revocation.approval_block``)
  * budget verification (adapter: e.g. the YouTube project quota)
  * the attempt is claimed (``DELIVERING``, attempts+1, a fresh per-attempt gate key) and committed, then the **sole
    delivery gateway** ``PublishGate.publish`` runs (scope, role, kill switch, platform allowlist, regulated GO, live
    OFF) and invokes the adapter as its sandbox delivery
  * outcome: ``SUCCEEDED`` -> receipt verified by the adapter -> ``PUBLISHED`` (else ``RECONCILE_REQUIRED``);
    ``FAILED_RETRYABLE`` -> retry policy (backoff, max attempts); ``FAILED_TERMINAL``; ``AMBIGUOUS`` ->
    ``RECONCILE_REQUIRED`` (never blindly retried)

**reconcile**: adapter lookup at the provider. Found -> verified -> ``PUBLISHED``; verifiably not published ->
``FAILED_RETRYABLE`` (a new attempt is allowed); unknown -> stays ``RECONCILE_REQUIRED`` and a human may resolve it
(``resolve``) after checking the channel. Hooks (``on_published``) run after a publication (analytics ingestion).

Mission 47 (PROPOSED): on a server with ``BN_YOUTUBE_PUBLISH_ENABLED=1`` a YouTube job is sent for real, and only with a permission of
``publishing.live_upload``. Then the gate is asked in live mode with the evidence of that permission, the upload is written down before the
attempt, and it ends together with the job. Every check above stays; without the permission the job is ``HELD`` with what is missing.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import after_restore, audit, takeover
from brain_nexus.core.approval_decision import human_key
from brain_nexus.core.authz import NOT_YOUR_PROPERTY, Principal, account_in_scope, is_client, property_in_scope
from brain_nexus.core.contracts import (Decision, EventStatus, PublishMode, PublishRequest, Route, Scope,
                                        format_utc)
from brain_nexus.core.guardian import connections
from brain_nexus.core.separation import is_self_decision
from brain_nexus.infra.db import Database
from brain_nexus.memory import revocation
from brain_nexus.publishing import day_limit, destinations, near_repeat, platform_rules, routine, urgent
from brain_nexus.publishing.engine.contracts import (REAL_SEND_REFUSED, DeliveryContext, DeliveryResult,
                                                     PlatformAdapter, SendRefused)
from brain_nexus.publishing.engine.registry import AdapterRegistry
from brain_nexus.publishing.gate import PublishGate
from brain_nexus.publishing.platforms import switches
from brain_nexus.publishing.platforms.descriptors import CLOSED_CODE, PlatformDenied
from brain_nexus.publishing.platforms.limits import RetryPolicy

SUBMIT_ROLES = frozenset({"publisher", "brand_editor"})
EXECUTABLE = ("PENDING", "FAILED_RETRYABLE", "HELD")
OWNER_TOGGLE_OFF = "OWNER_TOGGLE_OFF"  # Mission 41 lane H: core.owner_toggles.OFF_CODE
IN_FLIGHT = ("DELIVERING", "RECONCILE_REQUIRED")  # something may be on its way or public already
CLOSED = ("PUBLISHED", "FAILED_TERMINAL", "CANCELLED", "DENIED")
MAX_AHEAD = timedelta(days=365)
STALE_DELIVERY = timedelta(minutes=15)
JOB_COLS = ("job_id, brand_id, property_id, platform, account_id, idempotency_key, billable_key, request_sha256,"
            " asset_sha256, content_version, format, content, approval_id, not_before, state, attempts, max_attempts,"
            " platform_ref, receipt, last_code, next_attempt_at, automated, takeover_fence, synthetic, live_enabled,"
            " created_by, version, created_at, updated_at, destination_ref")
NOT_SHOWN = frozenset({"destination_ref"})  # the bound channel: compared before a send, not part of the API view


class EngineError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def billable_key(platform: str, account_id: str, asset_sha256: str, content_version: int, again: int = 0) -> str:
    """``again``: how many ended or outdated jobs this version already had here; without one the key is the old one."""
    return _sha({"platform": platform, "account": account_id, "asset": asset_sha256, "version": content_version,
                 **({"again": again} if again else {})})


def _iso(v: Any) -> Any:
    if isinstance(v, datetime):
        return format_utc(v)
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


def job_view(r: Any) -> dict[str, Any]:
    return {k: (list(v) if isinstance(v, (list, tuple)) else _iso(v)) for k, v in dict(r).items() if k not in NOT_SHOWN}


@dataclass(frozen=True)
class Prepared:
    """A submission that passed every check and is not stored yet."""
    brand: str
    platform: str
    property_id: str | None
    adapter: Any
    capabilities: Any
    content: dict[str, Any]
    not_before: datetime | None
    approval_id: uuid.UUID | None
    issues: list[Any]


class _GateDelivery:
    """The adapter wrapped as the gate's per-call delivery (sandbox, or live for a released upload). Captures the adapter result for the engine.

    Mission 42: ``synthetic`` in the gate receipt is what the adapter's own receipt says, never an assumption. A
    success without ``synthetic: true`` is therefore denied by the gate and settled as RECONCILE_REQUIRED."""

    def __init__(self, adapter: PlatformAdapter, ctx: DeliveryContext):
        self.adapter, self.ctx = adapter, ctx
        self.result: DeliveryResult | None = None

    def deliver(self, req: PublishRequest) -> dict:
        live = self.ctx.live
        if req.asset_sha256 != self.ctx.asset_sha256 or req.mode is not (PublishMode.live if live else PublishMode.sandbox):
            self.result = DeliveryResult("FAILED_TERMINAL", "GATE_REQUEST_MISMATCH")
        else:
            try:  # the gate has just checked again; the adapter calls ``ctx.check`` before each request that counts
                self.result = self.adapter.deliver(self.ctx)
            except SendRefused as e:  # Mission 44: stopped by a check before anything could exist on the platform
                self.result = DeliveryResult("REFUSED", e.code[:64])
                return {"refused": {"decision": e.decision, "code": e.code[:64]}}
            except Exception as e:  # noqa: BLE001 - an adapter bug must never look like "nothing happened"
                self.result = DeliveryResult("AMBIGUOUS", f"ADAPTER_ERROR_{type(e).__name__}"[:64])
        r = self.result
        said = (r.receipt or {}).get("synthetic")
        synthetic = (r.outcome == "SUCCEEDED" and said is not False) if live else (r.outcome != "SUCCEEDED" or said is True)
        words = ("LIVE_DELIVERED", "LIVE_DELIVERY_AMBIGUOUS", "LIVE_DELIVERY_FAILED") if live else (
            "SANDBOX_DELIVERED", "SANDBOX_DELIVERY_AMBIGUOUS", "SANDBOX_DELIVERY_FAILED")
        return {"delivery_ref": (r.receipt or {}).get("delivery_ref") if r.outcome == "SUCCEEDED" else None,
                "platform": req.route.platform, "asset_sha256": req.asset_sha256, "synthetic": synthetic,
                "source": "SYNTHETIC" if synthetic else "PROVIDER", "gate_reason": words[
                    {"SUCCEEDED": 0, "AMBIGUOUS": 1}.get(r.outcome, 2)]}


@dataclass
class PublishingEngine:
    db: Database
    settings: Settings
    registry: AdapterRegistry
    gate: PublishGate | None = None
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    hooks: list[Callable[[Connection, dict[str, Any]], None]] = field(default_factory=list)
    live: Any = None  # ``live_upload.LiveUploads`` (Mission 47); without it nothing real is ever sent

    def __post_init__(self) -> None:
        if self.gate is None:
            self.gate = PublishGate(self.db, self.settings)

    # ---- helpers ------------------------------------------------------------------------------------------
    def _audit(self, conn: Connection, tenant: str, brand: str, actor: str, event: str, ref: str,
               detail: dict[str, Any], ok: bool = True) -> None:
        env = audit.audit_envelope(
            tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type=event, task_id=ref,
            correlation_id=ref, idempotency_key=f"{ref}:{event}:{uuid.uuid4()}", payload_ref=f"publication:{ref}",
            status=EventStatus.accepted if ok else EventStatus.rejected)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    def _event(self, conn: Connection, job: dict[str, Any], event: str, actor: str, *, state: str | None = None,
               code: str | None = None, detail: dict[str, Any] | None = None, ok: bool = True) -> None:
        conn.execute(text("INSERT INTO publication_job_events (tenant_id, brand_id, job_id, event, state, code, detail,"
                          " actor_id) VALUES (:t, :b, :j, :e, :s, :c, CAST(:d AS jsonb), :a)"),
                     {"t": job["tenant_id"], "b": job["brand_id"], "j": uuid.UUID(str(job["job_id"])), "e": event,
                      "s": state, "c": code, "d": json.dumps(detail or {}, default=str), "a": actor})
        self._audit(conn, job["tenant_id"], job["brand_id"], actor, f"publication.{event}", str(job["job_id"]),
                    {"state": state, "code": code, "platform": job.get("platform"), **(detail or {})}, ok=ok)

    @staticmethod
    def _internal(p: Principal) -> None:
        if is_client(p):
            raise EngineError(403, "FORBIDDEN", "client principals cannot publish")

    def adapter(self, platform: str) -> PlatformAdapter:
        try:
            return self.registry.resolve(platform)
        except PlatformDenied as e:
            raise EngineError(403, e.code, e.message) from None

    def _job(self, conn: Connection, tenant: str, job_id: str, *, lock: bool = False) -> dict[str, Any]:
        try:
            jid = uuid.UUID(str(job_id))
        except ValueError:
            raise EngineError(404, "NOT_FOUND", "publication job not found") from None
        r = conn.execute(text(f"SELECT tenant_id, {JOB_COLS} FROM publication_jobs WHERE tenant_id=:t AND job_id=:j"
                              + (" FOR UPDATE" if lock else "")), {"t": tenant, "j": jid}).mappings().first()
        if r is None:
            raise EngineError(404, "NOT_FOUND", "publication job not found")
        return dict(r)

    def _visible(self, p: Principal, job: dict[str, Any]) -> None:
        if p.scope.brand_id not in (None, job["brand_id"]):
            raise EngineError(404, "NOT_FOUND", "publication job not found")
        if not account_in_scope(p, job["account_id"]):  # Mission 39 lane J: account-scoped members
            raise EngineError(403, "ACCOUNT_SCOPE_DENIED", "the job's account is outside the member's account scope")
        if not property_in_scope(p, job["property_id"]):  # Mission 46: one of no property is for people of the whole brand
            raise EngineError(403, "SCOPE_DENIED", "this publication does not belong to your property: somebody who works for the"
                              " whole brand looks after it")

    def get(self, p: Principal, job_id: str) -> dict[str, Any]:
        self._internal(p)
        with self.db.scoped(p.scope.tenant_id) as conn:
            job = self._job(conn, p.scope.tenant_id, job_id)
        self._visible(p, job)
        return job_view({k: v for k, v in job.items() if k != "tenant_id"})

    def list(self, p: Principal, *, brand_id: str | None = None, account_id: str | None = None,
             state: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        self._internal(p)
        b = p.scope.brand_id or brand_id
        where, args = ["tenant_id=:t"], {"t": p.scope.tenant_id, "l": max(1, min(limit, 500))}
        for col, val in (("brand_id", b), ("account_id", account_id), ("state", state)):
            if val:
                where.append(f"{col}=:{col}")
                args[col] = val
        if p.accounts is not None:  # Mission 39 lane J: an account-scoped member lists only its accounts' jobs
            where.append("account_id = ANY(:accs)")
            args["accs"] = sorted(p.accounts)
        if p.scope.property_id is not None:
            where.append("property_id = :prop")
            args["prop"] = p.scope.property_id
        with self.db.scoped(p.scope.tenant_id, b) as conn:
            return [job_view(r) for r in conn.execute(text(
                f"SELECT {JOB_COLS} FROM publication_jobs WHERE {' AND '.join(where)} ORDER BY created_at DESC"
                " LIMIT :l"), args).mappings()]

    def history(self, p: Principal, job_id: str) -> list[dict[str, Any]]:
        job = self.get(p, job_id)
        with self.db.scoped(p.scope.tenant_id, job["brand_id"]) as conn:
            return [job_view(r) for r in conn.execute(text(
                "SELECT seq, event, state, code, detail, actor_id, created_at FROM publication_job_events"
                " WHERE tenant_id=:t AND job_id=:j ORDER BY seq"),
                {"t": p.scope.tenant_id, "j": uuid.UUID(job_id)}).mappings()]

    def capabilities(self) -> list[dict[str, Any]]:
        return [self.registry.resolve(pl).capabilities().model_dump() for pl in self.registry.platforms()]

    # ---- submit ------------------------------------------------------------------------------------------
    def _ahead(self, at: datetime) -> datetime:
        at, now = at if at.tzinfo else at.replace(tzinfo=timezone.utc), self.clock()
        if at <= now:
            raise EngineError(422, "SCHEDULE_IN_PAST", "not_before must be in the future")
        if at > now + MAX_AHEAD:
            raise EngineError(422, "SCHEDULE_TOO_FAR", "not_before is more than 365 days ahead")
        return at

    def prepare(self, p: Principal, *, account_id: str, asset_sha256: str, fmt: str, content: dict[str, Any],
                not_before: datetime | None = None, approval_id: str | None = None) -> Prepared:
        """Every check of a submission, with the content as the job would hold it. Writes nothing (Mission 45: also the
        preview asks here, so a preview never promises what a submission refuses)."""
        self._internal(p)
        if not p.roles & SUBMIT_ROLES:
            raise EngineError(403, "FORBIDDEN", f"one of the roles {sorted(SUBMIT_ROLES)} is required")
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            acct = conn.execute(text("SELECT account_id, brand_id, property_id, platform, status FROM social_accounts"
                                     " WHERE tenant_id=:t AND account_id=:a"), {"t": tenant, "a": account_id}
                                ).mappings().first()
        if acct is None or p.scope.brand_id not in (None, acct["brand_id"]):
            raise EngineError(404, "DESTINATION_NOT_FOUND", "destination account not found")
        if not account_in_scope(p, account_id):  # Mission 39 lane J
            raise EngineError(403, "ACCOUNT_SCOPE_DENIED", "destination account is outside the member's account scope")
        brand, platform = acct["brand_id"], acct["platform"]
        if not property_in_scope(p, acct["property_id"]):
            raise EngineError(403, "SCOPE_DENIED", NOT_YOUR_PROPERTY)
        ad = self.adapter(platform)
        with self.db.scoped(tenant) as conn:
            if (why := switches.closed(conn, tenant, platform)):
                raise EngineError(403, CLOSED_CODE, why)
        caps = ad.capabilities()
        if fmt not in caps.formats:
            raise EngineError(422, "FORMAT_NOT_SUPPORTED", f"{platform} adapter does not declare format {fmt!r}",
                              {"declared": list(caps.formats)})
        now = self.clock()
        if (measured := getattr(ad, "measured", None)) is not None:  # Mission 44: facts about a file are read, never typed
            content = measured(tenant, brand, content, asset_sha256)
        if not_before is not None:
            not_before = self._ahead(not_before)
        issues = ad.validate(content, fmt, now=now)
        errors = [i for i in issues if i.severity == "error"]
        if errors:
            raise EngineError(422, "FORMAT_INVALID", "content fails the platform format rules",
                              {"issues": [i.__dict__ for i in issues]})
        pol = ad.policy(content, fmt)
        if pol:
            raise EngineError(422, "POLICY_REJECTED", "content fails the publishing policy",
                              {"issues": [i.__dict__ for i in pol]})
        if content.get("contains_synthetic_media") is False:
            from brain_nexus.media import media_status

            file = content.get("media_sha256") or asset_sha256  # a piece's job carries the hash of its approval
            with self.db.scoped(tenant, brand) as conn:
                made = media_status.of(conn, tenant, brand, [file]).get(file)
            if made and made["origin"] == "REAL_AI_GENERATED":  # Mission 44: the declaration may never contradict the record
                raise EngineError(422, "SYNTHETIC_MEDIA_NOT_DECLARED", "this file contains AI-generated media: declare "
                                  "altered or synthetic content")
        aid = None
        if approval_id is not None:
            try:
                aid = uuid.UUID(approval_id)
            except ValueError:
                raise EngineError(422, "VALIDATION_FAILED", "approval_id is a UUID") from None
        with self.db.scoped(tenant, brand) as conn:
            if (late := urgent.too_late(conn, tenant, aid, not_before)):
                raise EngineError(409, urgent.AFTER, late)
            if (unknown := destinations.unregistered(conn, tenant, brand, destinations.links(content), acct["property_id"])):
                raise EngineError(409, destinations.NOT_REGISTERED, destinations.sentence(
                    unknown, destinations.replacement(conn, tenant, brand, unknown, acct["property_id"])), {"links": unknown})
            if (bad := destinations.misplaced(conn, tenant, brand, platform, destinations.links(content), destinations.language_of(conn, tenant, aid))):
                raise EngineError(409, destinations.WRONG_PLACE, bad)
            if destinations.no_links(conn, tenant, brand, platform, destinations.links(content)):
                raise EngineError(409, destinations.NO_LINKS, destinations.NO_LINKS_TEXT)
            if (bad := self._material(conn, {"tenant_id": tenant, "brand_id": brand, "platform": platform, "approval_id": aid,
                                             "asset_sha256": asset_sha256, "content": content, "account_id": account_id,
                                             "property_id": acct["property_id"]})):
                raise EngineError(409, *bad)
        return Prepared(brand, platform, acct["property_id"], ad, caps, content, not_before, aid, issues)

    def submit(self, p: Principal, *, idempotency_key: str, account_id: str, asset_sha256: str, fmt: str,
               content: dict[str, Any], content_version: int = 1, not_before: datetime | None = None,
               approval_id: str | None = None, again: int = 0) -> tuple[bool, dict[str, Any]]:
        """``content_version``: the version people approved. ``again``: see ``billable_key``."""
        ready = self.prepare(p, account_id=account_id, asset_sha256=asset_sha256, fmt=fmt, content=content, not_before=not_before,
                             approval_id=approval_id)
        tenant, brand, platform, ad, aid = p.scope.tenant_id, ready.brand, ready.platform, ready.adapter, ready.approval_id
        content, not_before = ready.content, ready.not_before
        bkey = billable_key(platform, account_id, asset_sha256, content_version, again)
        rsha = _sha({"account": account_id, "asset": asset_sha256, "format": fmt, "content": content,
                     "version": content_version, "not_before": not_before, "approval": approval_id})
        jid = uuid.uuid4()
        dest = self._destination(ad, {"tenant_id": tenant, "account_id": account_id})
        try:
            with self.db.scoped(tenant, brand) as conn:
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('publication:' || :t || ':' || :k))"),
                             {"t": tenant, "k": bkey})
                prior = conn.execute(text(f"SELECT tenant_id, {JOB_COLS} FROM publication_jobs WHERE tenant_id=:t AND"
                                          " (idempotency_key=:k OR billable_key=:bk) ORDER BY created_at LIMIT 1"),
                                     {"t": tenant, "k": idempotency_key, "bk": bkey}).mappings().first()
                if prior is not None:
                    if prior["idempotency_key"] == idempotency_key and prior["request_sha256"] == rsha:
                        return False, job_view({k: v for k, v in prior.items() if k != "tenant_id"})
                    if prior["idempotency_key"] == idempotency_key:
                        raise EngineError(409, "IDEMPOTENCY_CONFLICT", "idempotency key reused with a different request")
                    if prior["state"] != "CANCELLED":
                        raise EngineError(409, "DUPLICATE_PUBLICATION", "this asset/version is already a publication "
                                          "job for this destination (never published twice)",
                                          {"job_id": str(prior["job_id"])})
                    raise EngineError(409, "DUPLICATE_PUBLICATION", "a cancelled job holds this billable key; "
                                      "submit a new content_version", {"job_id": str(prior["job_id"])})
                # Mission 46: the account keeps the property of the checks above until this job stands (accounts._may_move)
                if conn.execute(text("SELECT property_id FROM social_accounts WHERE tenant_id=:t AND account_id=:a FOR SHARE"),
                                {"t": tenant, "a": account_id}).scalar() != ready.property_id:
                    raise EngineError(409, "ACCOUNT_MOVED", "the account was given to another property meanwhile: check the publication again")
                takeover.ensure_row(conn, tenant, brand)
                tk = takeover.state(conn, tenant, brand, lock="share")
                automated = not p.human
                if automated and tk["active"]:
                    raise EngineError(409, takeover.ACTIVE, "a manual takeover is active for this brand")
                conn.execute(text(
                    "INSERT INTO publication_jobs (job_id, tenant_id, brand_id, property_id, platform, account_id,"
                    " idempotency_key, billable_key, request_sha256, asset_sha256, content_version, format, content,"
                    " approval_id, not_before, state, automated, takeover_fence, synthetic, created_by, destination_ref)"
                    " VALUES (:j, :t, :b, :p, :pl, :a, :k, :bk, :rs, :h, :cv, :f, CAST(:c AS jsonb), :ap, :nb,"
                    " 'PENDING', :au, :fe, :syn, :u, :dest)"),
                    {"j": jid, "t": tenant, "b": brand, "p": ready.property_id, "pl": platform, "a": account_id,
                     "k": idempotency_key, "bk": bkey, "rs": rsha, "h": asset_sha256, "cv": content_version, "f": fmt,
                     "c": json.dumps(content, default=str), "ap": aid, "nb": not_before, "au": automated,
                     "fe": int(tk["fence"]), "syn": ready.capabilities.synthetic, "u": p.actor_id, "dest": dest})
                job = self._job(conn, tenant, str(jid))
                self._event(conn, job, "submitted", p.actor_id, state="PENDING",
                            detail={"account_id": account_id, "format": fmt, "asset_sha256": asset_sha256,
                                    "billable_key": bkey, "automated": automated,
                                    "warnings": [i.code for i in ready.issues if i.severity == "warning"]})
        except IntegrityError:
            raise EngineError(409, "IDEMPOTENCY_CONFLICT", "a concurrent submission holds this key") from None
        return True, job_view({k: v for k, v in job.items() if k != "tenant_id"})

    # ---- execution ---------------------------------------------------------------------------------------
    def _approval_reason(self, conn: Connection, job: dict[str, Any], caller: str) -> str | None:
        req = conn.execute(text("SELECT approval_required FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                           {"t": job["tenant_id"], "a": job["account_id"]}).scalar()
        regulated = conn.execute(text("SELECT risk_class FROM properties WHERE property_id=:p"),
                                 {"p": job["property_id"]}).scalar() == "REGULATED" if job["property_id"] else False
        if regulated or not req:
            return None  # regulated: the gate decides (named human release GO); not required: nothing to verify
        if job["approval_id"] is None:
            return "APPROVAL_REQUIRED"
        a = conn.execute(text(
            "SELECT tenant_id, brand_id, asset_sha256, author_id, approver_id, decision,"
            " (expires_at IS NULL OR expires_at > now()) AS live FROM approvals WHERE approval_id=:a"),
            {"a": job["approval_id"]}).mappings().first()
        if a is None or (a["tenant_id"], a["brand_id"]) != (job["tenant_id"], job["brand_id"]):
            return "APPROVAL_NOT_FOUND"
        if (blocked := revocation.approval_block(conn, job["brand_id"], job["approval_id"])):
            return blocked
        if a["decision"] == "PENDING" and routine.covered(conn, job["approval_id"], job["asset_sha256"], job["account_id"]):
            return None  # Mission 47: a standing authorization takes the place of this approval
        if a["decision"] != "GO":
            return "APPROVAL_NOT_GO"
        if a["asset_sha256"] != job["asset_sha256"]:
            return "ASSET_HASH_MISMATCH"
        if not a["approver_id"] or any(is_self_decision(x, a["approver_id"]) for x in
                                       (a["author_id"], job["created_by"], caller)):
            return "SELF_APPROVAL"
        if not a["live"]:
            return "APPROVAL_EXPIRED"
        return None

    def _set(self, conn: Connection, job: dict[str, Any], actor: str, state: str, code: str | None, event: str,
             *, detail: dict[str, Any] | None = None, **cols: Any) -> dict[str, Any]:
        sets = ["state=:s", "last_code=:c", "version=version+1", "updated_at=now()"]
        args: dict[str, Any] = {"s": state, "c": code, "j": uuid.UUID(str(job["job_id"]))}
        for k, v in cols.items():
            if k == "receipt":
                sets.append("receipt=CAST(:receipt AS jsonb)")
                args["receipt"] = json.dumps(v, default=str) if v is not None else None
            else:
                sets.append(f"{k}=:{k}")
                args[k] = v
        conn.execute(text(f"UPDATE publication_jobs SET {', '.join(sets)} WHERE job_id=:j"), args)
        self._event(conn, job, event, actor, state=state, code=code, detail=detail,
                    ok=state not in ("DENIED", "HELD", "FAILED_TERMINAL", "FAILED_RETRYABLE", "RECONCILE_REQUIRED"))
        if code in connections.LIMITS:  # Mission 45 (R02-04): a limit of the platform stopped this account; a person hears of it now
            connections.on_limit(conn, job["tenant_id"], job["account_id"])
        now = self._job(conn, job["tenant_id"], str(job["job_id"]))
        if state in CLOSED and self.live is not None:
            self.live.close(conn, now, actor)  # Mission 47: its upload and its release end with it
        return now

    def _ctx(self, job: dict[str, Any], actor: str, attempt: int, live: bool = False) -> DeliveryContext:
        return DeliveryContext(tenant_id=job["tenant_id"], brand_id=job["brand_id"], property_id=job["property_id"],
                               account_id=job["account_id"], job_id=str(job["job_id"]), attempt=attempt,
                               asset_sha256=job["asset_sha256"], content=dict(job["content"]), format=job["format"],
                               actor_id=actor, synthetic=job["synthetic"], live=live, receipt=job["receipt"])

    def _delivery_principal(self, p: Principal, job: dict[str, Any]) -> Principal:
        """The caller's authority narrowed to the job's exact scope (never widened): the gate checks exact scope."""
        s = p.scope
        if s.tenant_id != job["tenant_id"] or s.brand_id not in (None, job["brand_id"]) or \
                s.property_id not in (None, job["property_id"]):
            raise EngineError(403, "SCOPE_DENIED", "publication job is outside the authenticated scope")
        return Principal(actor_id=p.actor_id, roles=p.roles, human=p.human,
                         scope=Scope(tenant_id=job["tenant_id"], brand_id=job["brand_id"],
                                     property_id=job["property_id"]))

    def _alone(self, job_id: str) -> Any:
        """Only one process at a time sends or looks up a job (Mission 44). A session lock on a connection of its own,
        with no transaction: the server releases it when the process dies."""
        from brain_nexus.workflows.step_slots import exclusive

        return exclusive(self.db.engine.url, f"publication:{job_id}")

    @staticmethod
    def _released(conn: Connection, job: dict[str, Any]) -> bool:
        from brain_nexus.publishing.manual_release import open_release

        return open_release(conn, job["tenant_id"], job["job_id"]) is not None

    def _permission(self, conn: Connection, job: dict[str, Any]) -> Any:
        """``None``: this job goes to the stand-in or to nothing. Otherwise the permission of a real upload, or the code of what is missing."""
        return self.live.permission(conn, job) if self.live is not None and self.live.concerns(job) else None

    def _hold_reason(self, conn: Connection, job: dict[str, Any], p: Principal, *, released: bool = False) -> str | None:
        """What holds a due job, read from the database: takeover, account status, approval of the exact asset. ``released``: the caller has
        asked for the permission of a real upload, and says itself what is missing."""
        if job["automated"] or not p.human:
            tk = takeover.state(conn, job["tenant_id"], job["brand_id"], lock="share")
            if tk["active"] or int(tk["fence"]) != int(job["takeover_fence"]):
                return takeover.ACTIVE if tk["active"] else takeover.FENCED
        if (why := after_restore.publish_refusal(conn, job["tenant_id"], job["account_id"], job["job_id"])):
            return why  # Mission 45: said here without using up an attempt; the gate decides
        if switches.closed(conn, job["tenant_id"], job["platform"]):
            return CLOSED_CODE  # Mission 47: it waits, and goes on when a Super Admin opens the platform again
        if self._released(conn, job):
            return "MANUAL_RELEASE_OPEN"  # Mission 44: a person is about to post this by hand; the engine keeps off
        acct = conn.execute(text("SELECT status FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                            {"t": job["tenant_id"], "a": job["account_id"]}).scalar()
        if acct in ("suspended", "disabled", "archived"):
            return f"ACCOUNT_{str(acct).upper()}"
        if not released and conn.execute(text(
                "SELECT 1 FROM approvals WHERE tenant_id=:t AND brand_id=:b AND approver_kind='HUMAN_PUBLICATION'"
                " AND (approval_id=:a OR asset_sha256=:h) LIMIT 1"),
                {"t": job["tenant_id"], "b": job["brand_id"], "a": job["approval_id"], "h": job["asset_sha256"]}).first():
            # Mission 44: a real piece is never used up by a rehearsal delivery, on no platform and also not by a job that
            # names its hash without its approval
            return "WAITS_FOR_RELEASE"
        if (why := self._approval_reason(conn, job, p.actor_id)):
            return why
        bad = self._material(conn, job)
        return bad[0] if bad else None

    def _material(self, conn: Connection, job: dict[str, Any]) -> tuple[str, str] | None:
        """The adapter's own check of every file a job would send (Mission 44): (code, sentence) or ``None``."""
        fn = getattr(self.adapter(job["platform"]), "material", None)
        return fn(conn, job) if fn is not None else None

    @staticmethod
    def _destination(ad: PlatformAdapter, job: dict[str, Any]) -> str | None:
        fn = getattr(ad, "destination", None)
        return fn(job["tenant_id"], job["account_id"]) if fn is not None else None

    @staticmethod
    def _request(dp: Principal, job: dict[str, Any], key: str, got: Any = None) -> PublishRequest:
        """``got``: the permission of a real upload; its evidence goes to the gate, which looks at everything again itself."""
        return PublishRequest(route=Route(scope=dp.scope, platform=job["platform"], account_id=job["account_id"],
                                          format=job["format"]),
                              asset_sha256=job["asset_sha256"], idempotency_key=key, config_generation=1,
                              mode=PublishMode.sandbox if got is None else PublishMode.live, evidence=() if got is None else got.evidence,
                              author_id=job["created_by"], approval_id=job["approval_id"],
                              destinations=tuple(destinations.links(job["content"])))

    def _lookup_ctx(self, p: Principal, job: dict[str, Any], ad: PlatformAdapter) -> DeliveryContext:
        """For a lookup. It never makes a publication; what it may still add to one that exists (the cover of a Short) needs
        the same check as a delivery. A caller who may only look gets no guard: the adapter then adds nothing."""
        attempt = max(1, job["attempts"])
        ctx = self._ctx(job, p.actor_id, attempt)
        try:
            if "publisher" in p.roles:
                with self.db.scoped(job["tenant_id"], job["brand_id"]) as conn:
                    got = self._permission(conn, job)
                if isinstance(got, str):
                    return ctx  # Mission 47: it may look, and adds nothing
                dp = self._delivery_principal(p, job)
                ctx.live = got is not None
                ctx.guard = self._guard(p, dp, job, ad, self._request(dp, job, f"pub:{job['job_id']}:{attempt}", got),
                                        job["attempts"], state="RECONCILE_REQUIRED")
        except EngineError:
            pass
        return ctx

    def _guard(self, p: Principal, dp: Principal, job: dict[str, Any], ad: PlatformAdapter, req: PublishRequest | None,
               attempt: int, state: str = "DELIVERING") -> Callable[[], None]:
        """The check made right before every request that could make the publication exist (Mission 44). Everything is
        read again: gate decision (kill switch, owner toggle, regulated and independent approval), the job itself, the
        approval of this hash, the account and its channel, the live flag. Also marks the attempt as alive."""
        same = ("asset_sha256", "content", "approval_id", "account_id", "format")

        def check() -> None:
            # Mission 47: only a request that carries a permission is live, and then the gate below asks ``live_upload`` for it once more.
            # Nothing that is real leaves without one, and without any request nothing leaves at all.
            live = req is not None and req.mode is PublishMode.live
            if req is None or (ad.capabilities().synthetic is not True) != live:
                raise SendRefused("DENY", REAL_SEND_REFUSED)
            if (out := self.gate.recheck(dp, req)) is not None:
                raise SendRefused(out.decision.value, out.reason)
            acc = ad.check_account(job["tenant_id"], job["account_id"])
            if not acc.ok:
                raise SendRefused("HOLD", acc.code)
            if job["destination_ref"] is not None and self._destination(ad, job) != job["destination_ref"]:
                raise SendRefused("HOLD", "DESTINATION_CHANGED")
            with self.db.scoped(job["tenant_id"], job["brand_id"]) as conn:
                cur = self._job(conn, job["tenant_id"], str(job["job_id"]), lock=True)
                if cur["state"] != state or cur["attempts"] != attempt:
                    raise SendRefused("HOLD", "ATTEMPT_SUPERSEDED")
                if any(cur[k] != job[k] for k in same):
                    raise SendRefused("HOLD", "JOB_CHANGED")
                if (why := self._hold_reason(conn, cur, p, released=live)):
                    raise SendRefused("HOLD", why)
                conn.execute(text("UPDATE publication_jobs SET updated_at=now() WHERE job_id=:j"), {"j": cur["job_id"]})

        return check

    def execute(self, p: Principal, job_id: str) -> dict[str, Any]:
        """One attempt: claim (commit), authorize and reserve at the gate (commit), send with no transaction open,
        record. ``_guard`` runs right before the send. Safe to kill at any point: the job stays DELIVERING and is
        settled by ``reconcile`` from what the platform reports."""
        self._internal(p)
        with self.db.scoped(p.scope.tenant_id) as conn:
            job = self._job(conn, p.scope.tenant_id, job_id)
        self._visible(p, job)
        dp = self._delivery_principal(p, job)
        with self._alone(job_id) as alone:
            if not alone:
                raise EngineError(409, "DELIVERY_IN_PROGRESS", "another worker is sending or checking this job")
            return self._execute(p, dp, job, job_id)

    def _execute(self, p: Principal, dp: Principal, job: dict[str, Any], job_id: str) -> dict[str, Any]:
        tenant = p.scope.tenant_id
        now = self.clock()
        ad = self.adapter(job["platform"])
        with self.db.scoped(tenant, job["brand_id"]) as conn:
            job = self._job(conn, tenant, job_id, lock=True)
            st = job["state"]
            if st == "PUBLISHED":
                return job_view({k: v for k, v in job.items() if k != "tenant_id"})
            if st == "RECONCILE_REQUIRED":
                raise EngineError(409, "RECONCILIATION_REQUIRED", "the last attempt's outcome is unknown: reconcile "
                                  "with the platform before any new attempt (never a blind retry)")
            if st == "DELIVERING":
                raise EngineError(409, "DELIVERY_IN_PROGRESS", "an attempt is in progress")
            if st not in EXECUTABLE:
                raise EngineError(409, "JOB_CLOSED", f"publication job is {st}")
            if job["not_before"] is not None and job["not_before"] > now:
                raise EngineError(409, "NOT_DUE", "the publication is scheduled later",
                                  {"not_before": format_utc(job["not_before"])})
            if st == "FAILED_RETRYABLE" and job["next_attempt_at"] is not None and job["next_attempt_at"] > now:
                raise EngineError(409, "RETRY_NOT_DUE", "the next attempt is not due yet",
                                  {"next_attempt_at": format_utc(job["next_attempt_at"])})
            if job["attempts"] >= job["max_attempts"]:
                out = self._set(conn, job, p.actor_id, "FAILED_TERMINAL", "MAX_ATTEMPTS", "failed")
                return job_view({k: v for k, v in out.items() if k != "tenant_id"})
            got = self._permission(conn, job)
            if (why := self._hold_reason(conn, job, p, released=got is not None) or (got if isinstance(got, str) else None)):
                out = self._set(conn, job, p.actor_id, "HELD", why, "held")
                return job_view({k: v for k, v in out.items() if k != "tenant_id"})
        chk = ad.check_account(tenant, job["account_id"])
        attempt = job["attempts"] + 1
        ctx = self._ctx(job, p.actor_id, attempt, live=got is not None)
        blocked = None if chk.ok else chk.code
        dest = self._destination(ad, job) if blocked is None else None
        if blocked is None and job["destination_ref"] not in (None, dest):
            blocked = "DESTINATION_CHANGED"  # the account was bound to another channel when the job was accepted
        if blocked is None:
            blocked = ad.budget_check(ctx, now=now)
        gate_key = f"pub:{job['job_id']}:{attempt}"
        with self.db.scoped(tenant, job["brand_id"]) as conn:
            job = self._job(conn, tenant, job_id, lock=True)
            if job["state"] not in EXECUTABLE:
                raise EngineError(409, "CONCURRENT_UPDATE", "publication job changed; reload")
            if blocked is None:
                if got is not None and isinstance(got := self._permission(conn, job), str):
                    blocked = got  # something changed since the first look
                ask = self._request(dp, job, gate_key, None if isinstance(got, str) else got)
                # said here without using up an attempt; the gate decides
                blocked = blocked or day_limit.unknown(conn, ask) or platform_rules.automatic_refusal(conn, ask) or near_repeat.at_the_gate(conn, ask) \
                    or day_limit.not_now(conn, ask) or (self.live.claim(conn, job, got, p.actor_id) if got is not None else None)
            if blocked:
                out = self._set(conn, job, p.actor_id, "HELD", blocked, "held")
                return job_view({k: v for k, v in out.items() if k != "tenant_id"})
            job = self._set(conn, job, p.actor_id, "DELIVERING", None, "attempt_started", attempts=attempt,
                            gate_key=gate_key, destination_ref=job["destination_ref"] or dest,
                            detail={"attempt": attempt, **({"permission": got.basis, "trial": got.canary} if got is not None else {})},
                            **({"synthetic": False} if got is not None else {}))
        req = self._request(dp, job, gate_key, got)
        ctx.guard = self._guard(p, dp, job, ad, req, attempt)
        delivery = _GateDelivery(ad, ctx)
        outcome = self.gate.publish(dp, req, delivery=delivery)  # the sole delivery gateway
        return self._settle(p, job, ad, ctx, outcome, delivery.result)

    def _settle(self, p: Principal, job: dict[str, Any], ad: PlatformAdapter, ctx: DeliveryContext, outcome: Any,
                res: DeliveryResult | None) -> dict[str, Any]:
        tenant = job["tenant_id"]
        extra: dict[str, Any] = {}
        if outcome.decision is not Decision.ALLOW and res is not None and res.outcome == "SUCCEEDED":
            # The adapter reports a delivery the gate did not accept: something may exist on the platform. Keep the
            # reference for a human and never close the job as if nothing had been sent, nor retry it.
            state, code, event = "RECONCILE_REQUIRED", outcome.reason, "receipt_refused"
            extra = {"platform_ref": res.platform_ref, "receipt": res.receipt}
        elif outcome.decision is not Decision.ALLOW:
            # HOLD (regulated GO missing), a kill switch and an owner OFF (Mission 41 lane H) are re-evaluable; every
            # other gate DENY closes the job
            state = ("HELD" if outcome.decision is Decision.HOLD or outcome.reason in ("KILL_SWITCH", OWNER_TOGGLE_OFF, CLOSED_CODE, destinations.NOT_REGISTERED,
                                                                                     destinations.WRONG_PLACE)
                     else "DENIED")
            code, event = outcome.reason, "gate_" + outcome.decision.value.lower()
        elif outcome.duplicate or res is None:
            state, code, event = "RECONCILE_REQUIRED", "GATE_DUPLICATE_WITHOUT_RESULT", "ambiguous"
        elif res.outcome == "SUCCEEDED":
            ok, vcode = ad.verify_receipt(ctx, res.receipt or {})
            if ok:
                state, code, event = "PUBLISHED", None, "published"
                extra = {"platform_ref": res.platform_ref, "receipt": {**(res.receipt or {}), "verified": vcode}}
            else:
                state, code, event = "RECONCILE_REQUIRED", vcode, "receipt_unverified"
                extra = {"platform_ref": res.platform_ref, "receipt": res.receipt}
        elif res.outcome == "AMBIGUOUS":
            state, code, event = "RECONCILE_REQUIRED", res.code, "ambiguous"
        elif res.outcome == "FAILED_RETRYABLE":
            d = self.retry.decide("RATE_LIMITED" if res.code not in ("QUOTA_EXCEEDED",) else "QUOTA_EXCEEDED",
                                  ctx.attempt, seed=str(job["job_id"]))
            if d["action"] == "RETRY" and ctx.attempt < job["max_attempts"]:
                delay = max(float(d["delay_seconds"] or 0), float(res.retry_after_s or 0))
                state, code, event = "FAILED_RETRYABLE", res.code, "attempt_failed"
                extra = {"next_attempt_at": self.clock() + timedelta(seconds=delay)}
            else:
                state, code, event = "FAILED_TERMINAL", res.code, "failed"
        elif res.code.startswith("ACCOUNT_"):  # authorization lost (revoked / needs re-auth): held until reconnect
            state, code, event = "HELD", res.code, "held"
        else:
            state, code, event = "FAILED_TERMINAL", res.code, "failed"
        with self.db.scoped(tenant, job["brand_id"]) as conn:
            cur = self._job(conn, tenant, str(job["job_id"]), lock=True)
            if cur["state"] != "DELIVERING" or cur["attempts"] != ctx.attempt:
                # Mission 44: this attempt was already taken over by a reconciliation. Its late result is recorded and
                # changes nothing; what the platform holds is found by the lookup.
                self._event(conn, cur, "late_result", p.actor_id, state=cur["state"], code=code,
                            detail={"attempt": ctx.attempt, "platform_ref": res.platform_ref if res else None}, ok=False)
                return job_view({k: v for k, v in cur.items() if k != "tenant_id"})
            out = self._set(conn, cur, p.actor_id, state, code, event,
                            detail={"attempt": ctx.attempt, "gate_decision": outcome.decision.value,
                                    "gate_reason": outcome.reason, "adapter_outcome": res.outcome if res else None,
                                    "adapter_code": res.code if res else None}, **extra)
            if state == "PUBLISHED":
                for hook in self.hooks:
                    hook(conn, out)
        return job_view({k: v for k, v in out.items() if k != "tenant_id"})

    # ---- reconciliation / human actions ----------------------------------------------------------------
    def reconcile(self, p: Principal, job_id: str) -> dict[str, Any]:
        with self._alone(job_id) as alone:
            if not alone:
                raise EngineError(409, "DELIVERY_IN_PROGRESS", "another worker is sending or checking this job")
            return self._reconcile(p, job_id)

    def _reconcile(self, p: Principal, job_id: str) -> dict[str, Any]:
        self._internal(p)
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            job = self._job(conn, tenant, job_id)
        self._visible(p, job)
        if job["state"] == "DELIVERING" and job["updated_at"] < self.clock() - STALE_DELIVERY:
            with self.db.scoped(tenant, job["brand_id"]) as conn:  # a crashed attempt: outcome unknown
                cur = self._job(conn, tenant, job_id, lock=True)
                if cur["state"] == "DELIVERING":
                    job = self._set(conn, cur, p.actor_id, "RECONCILE_REQUIRED", "STALE_DELIVERY", "ambiguous")
        if job["state"] != "RECONCILE_REQUIRED":
            raise EngineError(409, "NOT_RECONCILABLE", f"publication job is {job['state']}")
        with self.db.scoped(tenant, job["brand_id"]) as conn:
            # Mission 45: a lookup must never settle what a person is posting right now, nor what was open when a backup was put back
            if self._released(conn, job) or after_restore.job_held(conn, tenant, job_id):
                return job_view({k: v for k, v in job.items() if k != "tenant_id"})
        ad = self.adapter(job["platform"])
        ctx = self._lookup_ctx(p, job, ad)
        r = ad.reconcile(ctx, platform_ref=job["platform_ref"])
        extra: dict[str, Any] = {}
        if r.found is True:
            ok, vcode = ad.verify_receipt(ctx, r.receipt or {"video_id": r.platform_ref})
            if ok:
                state, code, event = "PUBLISHED", None, "reconciled_published"
                extra = {"platform_ref": r.platform_ref, "receipt": {**(r.receipt or {}), "verified": vcode,
                                                                     "reconciled": r.code}}
            else:
                state, code, event = "RECONCILE_REQUIRED", vcode, "reconcile_unverified"
        elif r.found is False:
            if job["attempts"] >= job["max_attempts"]:
                state, code, event = "FAILED_TERMINAL", f"RECONCILED_NOT_PUBLISHED:{r.code}"[:64], "failed"
            else:
                state, code, event = "FAILED_RETRYABLE", f"RECONCILED_NOT_PUBLISHED:{r.code}"[:64], "reconciled_absent"
                extra = {"next_attempt_at": self.clock()}
        else:
            state, code, event = "RECONCILE_REQUIRED", f"RECONCILE_UNRESOLVED:{r.code}"[:64], "reconcile_unresolved"
        with self.db.scoped(tenant, job["brand_id"]) as conn:
            cur = self._job(conn, tenant, job_id, lock=True)
            if cur["state"] != "RECONCILE_REQUIRED":
                raise EngineError(409, "CONCURRENT_UPDATE", "publication job changed; reload")
            out = self._set(conn, cur, p.actor_id, state, code, event, detail={"lookup": r.code}, **extra)
            if state == "PUBLISHED":
                for hook in self.hooks:
                    hook(conn, out)
        return job_view({k: v for k, v in out.items() if k != "tenant_id"})

    def mark_unknown(self, p: Principal, job_id: str, reason: str) -> dict[str, Any]:
        """A person sees that a running send does not come back and says so: its result counts as
        unknown from now on. Nothing is sent again, and a result that still arrives is recorded and settles nothing."""
        self._internal(p)
        if not p.human or "publisher" not in p.roles:
            raise EngineError(403, "HUMAN_PUBLISHER_REQUIRED", "only a human publisher can say that a result is unknown")
        with self.db.scoped(p.scope.tenant_id) as conn:
            job = self._job(conn, p.scope.tenant_id, job_id)
            self._visible(p, job)
        with self.db.scoped(p.scope.tenant_id, job["brand_id"]) as conn:
            job = self._job(conn, p.scope.tenant_id, job_id, lock=True)
            if job["state"] != "DELIVERING":
                raise EngineError(409, "NOT_SENDING", "nothing of this publication is being sent right now")
            out = self._set(conn, job, p.actor_id, "RECONCILE_REQUIRED", "MARKED_UNKNOWN", "marked_unknown", detail={"reason": reason[:500]})
        return job_view({k: v for k, v in out.items() if k != "tenant_id"})

    def _not_sent(self, conn: Connection, p: Principal, job: dict[str, Any]) -> None:
        """What stands against "it was not published": the answer of the send itself, and the person who started it."""
        rows = conn.execute(text(
            "SELECT event, actor_id, detail FROM publication_job_events WHERE tenant_id=:t AND job_id=:j AND event IN"
            " ('attempt_started', 'late_result') AND detail->>'attempt' = :n ORDER BY seq"),
            {"t": job["tenant_id"], "j": job["job_id"], "n": str(job["attempts"])}).mappings().all()
        if any(r["event"] == "late_result" and (r["detail"] or {}).get("platform_ref") for r in rows):
            raise EngineError(409, "LATE_RESULT_SAYS_SENT", "the send came back later and named a published item: check that"
                              " reference on the channel")
        me = human_key(conn, job["tenant_id"], p.actor_id, p.user_id)
        if any(r["event"] == "attempt_started" and (r["actor_id"] == p.actor_id or human_key(conn, job["tenant_id"], r["actor_id"]) == me)
               for r in rows):
            raise EngineError(409, "SAME_PERSON", "another person must confirm that nothing was published: you started this send")

    def resolve(self, p: Principal, job_id: str, *, published: bool, platform_ref: str | None,
                reason: str) -> dict[str, Any]:
        """A human publisher resolves an unresolved reconciliation after checking the channel. ``published=True``
        still needs the platform to confirm the reference; ``published=False`` allows a new attempt."""
        self._internal(p)
        if not p.human or "publisher" not in p.roles:
            raise EngineError(403, "HUMAN_PUBLISHER_REQUIRED", "only a human publisher resolves a reconciliation")
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            job = self._job(conn, tenant, job_id)
        self._visible(p, job)
        if job["state"] != "RECONCILE_REQUIRED":
            raise EngineError(409, "NOT_RECONCILABLE", f"publication job is {job['state']}")
        with self.db.scoped(tenant, job["brand_id"]) as conn:
            if self._released(conn, job):
                raise EngineError(409, "MANUAL_RELEASE_OPEN", "a person holds the work order of this update: record its "
                                  "receipt, or that it was not posted")
        ad = self.adapter(job["platform"])
        ctx = self._lookup_ctx(p, job, ad)
        extra: dict[str, Any] = {}
        if published:
            if not platform_ref:
                raise EngineError(422, "VALIDATION_FAILED", "platform_ref is required when published=true")
            if hasattr(ad, "reference") and (c := ad.store.connection(tenant, job["account_id"])) is not None:  # Telegram, Facebook: also the link of the post
                if (named := ad.reference(c, platform_ref)) is None:
                    raise EngineError(409, "PLATFORM_REF_NOT_CONFIRMED", "this is not the link of a post in the channel of this account")
                platform_ref = named
            r = ad.reconcile(ctx, platform_ref=platform_ref)
            if r.found is not True:
                raise EngineError(409, "PLATFORM_REF_NOT_CONFIRMED", "the platform does not confirm this reference")
            state, code, event = "PUBLISHED", None, "resolved_published"
            extra = {"platform_ref": platform_ref, "receipt": {**(r.receipt or {}), "resolved_by": p.actor_id}}
        else:
            with self._alone(job_id) as alone:  # the send this is about may still be running: then nobody can say that
                if not alone:
                    raise EngineError(409, "DELIVERY_IN_PROGRESS", "another worker is still sending or checking this job")
            state = "FAILED_RETRYABLE" if job["attempts"] < job["max_attempts"] else "FAILED_TERMINAL"
            code, event = "HUMAN_CONFIRMED_NOT_PUBLISHED", "resolved_not_published"
            extra = {"next_attempt_at": self.clock()} if state == "FAILED_RETRYABLE" else {}
        with self.db.scoped(tenant, job["brand_id"]) as conn:
            cur = self._job(conn, tenant, job_id, lock=True)
            if cur["state"] != "RECONCILE_REQUIRED":
                raise EngineError(409, "CONCURRENT_UPDATE", "publication job changed; reload")
            if not published:
                self._not_sent(conn, p, cur)
            if not published and (absent := getattr(ad, "confirm_absent", None)) is not None:
                absent(conn, ctx)  # a person looked: the earlier upload no longer blocks a new one
            after_restore.decided(conn, p, tenant, "publication", str(job_id), "done" if published else "release", reason)
            out = self._set(conn, cur, p.actor_id, state, code, event, detail={"reason": reason[:500]}, **extra)
            if state == "PUBLISHED":
                for hook in self.hooks:
                    hook(conn, out)
        return job_view({k: v for k, v in out.items() if k != "tenant_id"})

    def preflight_hold(self, p: Principal, job_id: str, code: str, detail: dict[str, Any] | None = None
                       ) -> dict[str, Any]:
        """Mission 39 lane J: record a dispatch preflight refusal as ``HELD`` (re-evaluable, never closes the job).
        Only a job that has not started (``PENDING`` / ``FAILED_RETRYABLE`` / ``HELD``) changes; anything else is
        returned unchanged."""
        self._internal(p)
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            job = self._job(conn, tenant, job_id)
        self._visible(p, job)
        with self.db.scoped(tenant, job["brand_id"]) as conn:
            cur = self._job(conn, tenant, job_id, lock=True)
            if cur["state"] not in EXECUTABLE or (cur["state"] == "HELD" and cur["last_code"] == code):
                return job_view({k: v for k, v in cur.items() if k != "tenant_id"})
            out = self._set(conn, cur, p.actor_id, "HELD", code[:64], "held",
                            detail={"stage": "dispatch_preflight", **(detail or {})})
        return job_view({k: v for k, v in out.items() if k != "tenant_id"})

    def cancel_for_owner_toggle(self, conn: Connection, *, tenant: str, brand: str | None, platform: str | None,
                                actor: str, toggle: dict[str, Any]) -> list[str]:
        """Mission 41 lane H (QA501-Q03-03): an owner OFF cancels the scope's jobs that have not started (PENDING,
        FAILED_RETRYABLE, HELD), each with its event and audit row, in the caller's (toggle) transaction. A job that
        is DELIVERING is in flight: it is refused at the gate (``OWNER_TOGGLE_OFF`` -> HELD). History is kept."""
        rows = conn.execute(text(
            "SELECT job_id FROM publication_jobs WHERE tenant_id=:t AND state = ANY(:st)"
            " AND (CAST(:b AS text) IS NULL OR brand_id = :b) AND (CAST(:pl AS text) IS NULL OR platform = :pl)"
            " ORDER BY created_at FOR UPDATE"), {"t": tenant, "st": list(EXECUTABLE), "b": brand, "pl": platform}
        ).scalars().all()
        out = []
        for jid in rows:
            job = self._job(conn, tenant, str(jid))
            self._set(conn, job, actor, "CANCELLED", OWNER_TOGGLE_OFF, "cancelled",
                      detail={"reason": "owner toggle OFF", "toggle": toggle["event_id"], "scope": toggle["scope"]})
            out.append(str(jid))
        return out

    def _unsent(self, conn: Connection, p: Principal, job_id: str, code: str) -> dict[str, Any]:
        """The locked job, if this person may still change it: nothing of it was sent."""
        self._internal(p)
        if not p.roles & SUBMIT_ROLES:
            raise EngineError(403, "FORBIDDEN", f"one of the roles {sorted(SUBMIT_ROLES)} is required")
        cur = self._job(conn, p.scope.tenant_id, job_id, lock=True)
        self._visible(p, cur)
        if cur["state"] in CLOSED or cur["state"] in IN_FLIGHT:
            raise EngineError(409, code, f"publication job is {cur['state']}")
        return cur

    def _in_brand(self, p: Principal, job_id: str, step: Callable[[Connection], dict[str, Any]]) -> dict[str, Any]:
        self._internal(p)
        with self.db.scoped(p.scope.tenant_id) as conn:
            job = self._job(conn, p.scope.tenant_id, job_id)
        self._visible(p, job)
        with self.db.scoped(p.scope.tenant_id, job["brand_id"]) as conn:
            out = step(conn)
        return job_view({k: v for k, v in out.items() if k != "tenant_id"})

    def cancel(self, p: Principal, job_id: str, reason: str) -> dict[str, Any]:
        return self._in_brand(p, job_id, lambda conn: self.cancel_in(conn, p, job_id, reason))

    def cancel_in(self, conn: Connection, p: Principal, job_id: str, reason: str) -> dict[str, Any]:
        """``cancel`` in the caller's transaction: the calendar stops an entry together with its publications."""
        cur = self._unsent(conn, p, job_id, "NOT_CANCELLABLE")
        return self._set(conn, cur, p.actor_id, "CANCELLED", "CANCELLED", "cancelled", detail={"reason": reason[:500]})

    def move(self, p: Principal, job_id: str, at: datetime) -> dict[str, Any]:
        return self._in_brand(p, job_id, lambda conn: self.move_in(conn, p, job_id, at))

    def move_in(self, conn: Connection, p: Principal, job_id: str, at: datetime) -> dict[str, Any]:
        """Mission 45: another time for a job that is not sent yet; content, approval and state stay. A workflow that waits for
        the old time asks the engine again and waits on; for an earlier time the job is started once more. After a person's
        GO the time is part of what they released."""
        cur = self._unsent(conn, p, job_id, "NOT_MOVABLE")
        at = self._ahead(at)
        if (late := urgent.too_late(conn, cur["tenant_id"], cur["approval_id"], at)):
            raise EngineError(409, urgent.AFTER, late)
        if conn.execute(text("SELECT 1 FROM manual_releases WHERE tenant_id=:t AND job_id=:j AND state='GO' AND expires_at > :n"),
                        {"t": cur["tenant_id"], "j": cur["job_id"], "n": self.clock()}).first() is not None:
            raise EngineError(409, "RELEASED_FOR_THIS_TIME", "people released this publication for its old time: take the"
                              " release back first")
        return self._set(conn, cur, p.actor_id, cur["state"], cur["last_code"], "moved", not_before=at,
                         detail={"from": format_utc(cur["not_before"]) if cur["not_before"] else None, "to": format_utc(at)})


def analytics_ingestion_hook(conn: Connection, job: dict[str, Any]) -> None:
    """Default hook: a published job schedules its analytics ingestion (recorded; executed by the analytics
    ingestion endpoint/workflow for that platform). Never applies any strategy or prompt change."""
    conn.execute(text("INSERT INTO publication_job_events (tenant_id, brand_id, job_id, event, state, code, detail,"
                      " actor_id) VALUES (:t, :b, :j, 'analytics.ingestion_scheduled', 'PUBLISHED', NULL,"
                      " CAST(:d AS jsonb), 'system:publishing-engine')"),
                 {"t": job["tenant_id"], "b": job["brand_id"], "j": uuid.UUID(str(job["job_id"])),
                  "d": json.dumps({"platform": job["platform"], "platform_ref": job.get("platform_ref"),
                                   "not_before_hours": 48})})


__all__ = ["PublishingEngine", "EngineError", "billable_key", "job_view", "analytics_ingestion_hook"]
