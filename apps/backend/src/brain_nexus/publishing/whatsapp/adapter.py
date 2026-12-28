"""WhatsApp ``PlatformAdapter`` for the universal publishing engine (Mission 39 lane WA; EXPERIMENTAL / PROPOSED).

Two paths, chosen per delivery by deterministic code:

* **Manual admin work order (RC4 C102; the DEFAULT and the FALLBACK).** No WhatsApp Channels publishing API is
  documented (``descriptors.WA_NO_API``). ``deliver`` prepares the work order (``adapters.prepare_whatsapp_manual``),
  records it in the send ledger and returns AMBIGUOUS ``MANUAL_WORK_ORDER_ISSUED``: the job waits in
  ``RECONCILE_REQUIRED`` until a human publisher records the placement receipt (``record_manual_receipt``; synthetic
  only while live publishing is OFF); ``reconcile`` then finds it and the receipt is verified (URL shape + asset
  hash). Used when the account is in manual mode, the experimental engines are hard-disabled (staging/production),
  an enforcement block exists, no destination is configured, the engine is not connected / healthy, the lease cannot
  be acquired, or the content is a poll.
* **Experimental gateway** (Baileys / whatsapp-web.js via the loopback gateway). Checked before every send: kill
  switches (tenant / account / platform) -> HELD ``ACCOUNT_KILL_SWITCH``; the DB publishing lease (fenced; exactly
  one engine) -> the gateway checks the fence again; one gateway key per attempt; the request is in the ledger
  before the call. SENT -> receipt verified against the ledger; AMBIGUOUS / gateway unreachable -> AMBIGUOUS (the
  engine reconciles, never resends); an enforcement signal -> HELD ``ACCOUNT_ENFORCEMENT_BLOCK`` for every engine.
  Real-transport sends are refused (``REAL_SEND_REQUIRES_LIVE_GATE``): the gate runs sandbox-only and would record
  the receipt as synthetic.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Connection, text

from brain_nexus.infra.db import Database
from brain_nexus.publishing.engine.contracts import (REAL_SEND_REFUSED, AccountCheck, Capabilities, DeliveryContext,
                                                     DeliveryResult, Issue, ReconcileResult)
from brain_nexus.publishing.platforms import adapters, formats
from brain_nexus.publishing.whatsapp.store import WhatsAppError, WhatsAppGatewayStore
from brain_nexus.publishing.whatsapp.transport import GatewayCallError, GatewayUnavailable

FORMAT = "channel_update"
WA_URL = re.compile(r"^https://(www\.)?whatsapp\.com/channel/[A-Za-z0-9]{10,64}(/[0-9]{1,12})?$")
SOURCES = ("https://developers.facebook.com/docs/whatsapp/cloud-api/",
           "https://faq.whatsapp.com/1217634902127718",
           "https://www.whatsapp.com/legal/terms-of-service",
           "docs/sandbox/WHATSAPP_GATEWAY.md")
MEDIA_MIME = {"image": "image/jpeg", "video": "video/mp4", "audio": "audio/mpeg", "document": "application/pdf"}


@dataclass
class WhatsAppAdapter:
    db: Database
    store: WhatsAppGatewayStore
    assets: Any  # youtube.adapter.AssetSource protocol: get(tenant, brand, sha) -> bytes
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    platform: str = "whatsapp"

    # ---- declaration -------------------------------------------------------------------------------------
    def capabilities(self) -> Capabilities:
        t = self.store.transport
        return Capabilities(platform="whatsapp", adapter="whatsapp_manual_work_order+experimental_gateway",
                            formats=(FORMAT,), native_scheduling=False, receipt_lookup=True, reconcile_by_lookup=True,
                            resumable_upload=False, thumbnails=False, analytics=False, oauth=False,
                            delivery_queue="publisher", max_attempts=3, transport=t.name, synthetic=t.synthetic,
                            sources=SOURCES)

    def check_account(self, tenant_id: str, account_id: str) -> AccountCheck:
        return AccountCheck(True)  # the manual path is always available; the experimental path is chosen in deliver

    def _update(self, content: dict[str, Any]) -> formats.WhatsAppUpdate:
        return formats.WhatsAppUpdate.model_validate(content)

    def validate(self, content: dict[str, Any], fmt: str, *, now: datetime) -> list[Issue]:
        try:
            u = self._update(content)
        except ValidationError as e:
            return [Issue("CONTRACT_INVALID", ".".join(str(x) for x in err["loc"]) or "content", "error",
                          str(err["msg"])[:200]) for err in e.errors()[:20]]
        out = [Issue(i.code, i.field, i.severity, i.message) for i in formats.validate_whatsapp(u).issues]
        if fmt != FORMAT:
            out.append(Issue("FORMAT_MISMATCH", "format", "error", f"WhatsApp jobs use format {FORMAT}"))
        return out

    @staticmethod
    def material(conn: Any, job: dict[str, Any]) -> tuple[str, str] | None:
        """Several files are only possible for an approved piece: its approval names every picture and their order."""
        c = job["content"]
        if c.get("media_type") != "album":
            return None
        from brain_nexus.publishing.whatsapp import from_approved, package

        if job["approval_id"] is None:
            return "APPROVAL_REQUIRED", "A carousel needs the approval of its piece."
        return from_approved.refusal(conn, job["tenant_id"], job["brand_id"], job["approval_id"],
                                     package.text_sha(c.get("text", "")), list(c.get("media_sha256s") or []))

    def policy(self, content: dict[str, Any], fmt: str) -> list[Issue]:
        return []  # disclosures live in the approved text; approvals are verified by the engine and the gate

    def budget_check(self, ctx: DeliveryContext, *, now: datetime) -> str | None:
        return None  # no paid usage on either path; the gateway applies its own conservative rate limit

    # ---- ledger ------------------------------------------------------------------------------------------
    def _ledger(self, conn: Connection, ctx: DeliveryContext, *, path: str, state: str, code: str | None = None,
                engine: str | None = None, fence: int | None = None, key: str | None = None,
                csha: str | None = None, message_id: str | None = None, detail: dict[str, Any] | None = None,
                synthetic: bool = True) -> None:
        conn.execute(text(
            "INSERT INTO whatsapp_send_ledger (tenant_id, brand_id, account_id, job_id, attempt, path, engine, fence,"
            " gateway_key, content_sha256, state, code, message_id, detail, synthetic, actor_id) VALUES (:t, :b, :a,"
            " :j, :at, :p, :e, :f, :k, :c, :s, :code, :m, CAST(:d AS jsonb), :syn, :u)"),
            {"t": ctx.tenant_id, "b": ctx.brand_id, "a": ctx.account_id, "j": uuid.UUID(ctx.job_id),
             "at": ctx.attempt, "p": path, "e": engine, "f": fence, "k": key, "c": csha, "s": state,
             "code": (code or "")[:64] or None, "m": message_id, "d": json.dumps(detail or {}, default=str),
             "syn": synthetic, "u": ctx.actor_id})

    def _last(self, conn: Connection, ctx: DeliveryContext, *states: str) -> dict[str, Any] | None:
        q = ("SELECT seq, attempt, path, engine, fence, gateway_key, content_sha256, state, code, message_id, detail,"
             " created_at FROM whatsapp_send_ledger WHERE tenant_id=:t AND job_id=:j")
        if states:
            q += " AND state = ANY(:s)"
        r = conn.execute(text(q + " ORDER BY seq DESC LIMIT 1"),
                         {"t": ctx.tenant_id, "j": uuid.UUID(ctx.job_id), "s": list(states)}).mappings().first()
        return dict(r) if r else None

    # ---- path selection ----------------------------------------------------------------------------------
    def _route(self, conn: Connection, ctx: DeliveryContext, u: formats.WhatsAppUpdate) -> tuple[str, str]:
        st = self.store
        acct = st.ensure(conn, ctx.tenant_id, ctx.account_id, ctx.actor_id)
        if acct["mode"] != "experimental":
            return "manual", "MANUAL_MODE"
        ok, why = st.config.experimental_allowed()
        if not ok:
            return "manual", why
        if st.blocked(conn, ctx.tenant_id, ctx.account_id):
            return "manual", "ENFORCEMENT_BLOCK_ALL_ENGINES"
        if not acct["destination_id"]:
            return "manual", "NO_DESTINATION_CONFIGURED"
        if u.media_type == "poll":
            return "manual", "POLL_MANUAL_ONLY"
        if u.media_type == "album":
            return "manual", "ALBUM_MANUAL_ONLY"
        if acct["connection_state"] != "connected":
            return "manual", f"ENGINE_{str(acct['connection_state']).upper()}"
        return "experimental", "OK"

    # ---- delivery ----------------------------------------------------------------------------------------
    def deliver(self, ctx: DeliveryContext) -> DeliveryResult:
        u = self._update(ctx.content)
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            if (k := self.store.killed(conn, ctx.tenant_id, ctx.account_id)):
                self._ledger(conn, ctx, path="manual", state="REFUSED", code=k)
                return DeliveryResult("FAILED_TERMINAL", "ACCOUNT_KILL_SWITCH", detail={"switch": k})
            path, why = self._route(conn, ctx, u)
        if path == "experimental":
            res = self._experimental(ctx, u)
            if res is not None:
                return res
            why = "ENGINE_UNAVAILABLE"
        return self._manual(ctx, u, why)

    def _manual(self, ctx: DeliveryContext, u: formats.WhatsAppUpdate, why: str) -> DeliveryResult:
        if u.media_sha256 is not None and u.media_sha256 != ctx.asset_sha256:
            return DeliveryResult("FAILED_TERMINAL", "ASSET_HASH_MISMATCH")
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            sa = self.store.social_account(conn, ctx.tenant_id, ctx.account_id)
            acct = self.store.account_row(conn, ctx.tenant_id, ctx.account_id)
            wo = adapters.prepare_whatsapp_manual(u, asset_sha256=ctx.asset_sha256,
                                                  channel_id=acct["destination_id"] or sa["handle"] or ctx.account_id,
                                                  channel_label=sa["display_name"] or sa["handle"] or ctx.account_id)
            self._ledger(conn, ctx, path="manual", state="MANUAL_WORK_ORDER", code=why,
                         detail={"work_order": wo, "fallback_reason": why})
        return DeliveryResult("AMBIGUOUS", "MANUAL_WORK_ORDER_ISSUED",
                              detail={"path": "manual", "fallback_reason": why})

    def _experimental(self, ctx: DeliveryContext, u: formats.WhatsAppUpdate) -> DeliveryResult | None:
        """None -> fall back to the manual work order (nothing was sent)."""
        st = self.store
        if not st.transport.synthetic:
            with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
                self._ledger(conn, ctx, path="manual", state="REFUSED", code=REAL_SEND_REFUSED)
            return DeliveryResult("FAILED_TERMINAL", REAL_SEND_REFUSED)
        ctx.check()  # Mission 44: everything read again right before the message is prepared and sent
        key = f"wa:{ctx.job_id}:{ctx.attempt}"
        body: dict[str, Any] = {"tenant_id": ctx.tenant_id, "account_id": ctx.account_id}
        if u.media_type in ("none",):
            kind, payload = "text", {"text": u.text}
        else:
            try:
                data = self.assets.get(ctx.tenant_id, ctx.brand_id, ctx.asset_sha256)
            except Exception:  # noqa: BLE001 - absent asset: never send anything else
                return DeliveryResult("FAILED_TERMINAL", "ASSET_UNAVAILABLE")
            if hashlib.sha256(data).hexdigest() != ctx.asset_sha256 or u.media_sha256 not in (None, ctx.asset_sha256):
                return DeliveryResult("FAILED_TERMINAL", "ASSET_HASH_MISMATCH")
            kind, payload = "media", {"media": {"mime": MEDIA_MIME[u.media_type], "sha256": ctx.asset_sha256,
                                                "data_b64": base64.b64encode(data).decode(),
                                                "caption": u.text or None}}
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            acct = st.account_row(conn, ctx.tenant_id, ctx.account_id, lock=True)
            try:
                lease = st.acquire(conn, ctx.tenant_id, ctx.brand_id, ctx.account_id, acct["engine"],
                                   "system:publishing-engine")
            except WhatsAppError:
                return None  # another engine holds the lease (e.g. mid-switch): manual fallback, nothing sent
            dest = {"id": acct["destination_id"], "type": acct["destination_type"]}
            from brain_nexus.publishing.whatsapp.mock_transport import content_sha

            csha = content_sha(dest, kind, payload.get("text"), payload.get("media"))
            # a previous attempt of this job that was ambiguous and has since been resolved -> explicit supersede
            prev = self._last(conn, ctx, "AMBIGUOUS")
            sup = None
            if prev is not None:
                res = conn.execute(text("SELECT state FROM whatsapp_send_ledger WHERE tenant_id=:t AND gateway_key=:k"
                                        " AND seq>:s AND state = ANY(:r) ORDER BY seq DESC LIMIT 1"),
                                   {"t": ctx.tenant_id, "k": prev["gateway_key"], "s": prev["seq"],
                                    "r": ["RECONCILED_ABSENT", "HUMAN_RESOLVED"]}).scalar()
                if res is None and self._human_resolved_absent(conn, ctx, prev["created_at"]):
                    self._ledger(conn, ctx, path="experimental", state="HUMAN_RESOLVED",
                                 code="HUMAN_CONFIRMED_NOT_PUBLISHED", key=prev["gateway_key"])
                    res = "HUMAN_RESOLVED"
                if res is not None:
                    sup = {"supersedes": prev["gateway_key"],
                           "resolution": "RECONCILED_ABSENT" if res == "RECONCILED_ABSENT" else
                           "HUMAN_CONFIRMED_ABSENT"}
            self._ledger(conn, ctx, path="experimental", state="REQUESTED", engine=acct["engine"],
                         fence=lease["fence"], key=key, csha=csha)
            engine, fence = acct["engine"], int(lease["fence"])
        try:
            st.call("POST", "/v1/lease/observe", {**body, "engine": engine, "fence": fence})
        except WhatsAppError as e:
            if e.code == "GATEWAY_UNREACHABLE":
                return self._outcome(ctx, engine, fence, key, csha, "FAILED", "GATEWAY_UNREACHABLE_BEFORE_SEND",
                                     None, DeliveryResult("FAILED_RETRYABLE", "GATEWAY_UNREACHABLE_BEFORE_SEND"))
            # FENCE_STALE: a newer lease exists at the gateway -> this holder must not send
            return self._outcome(ctx, engine, fence, key, csha, "FAILED", e.code, None,
                                 DeliveryResult("FAILED_RETRYABLE", "LEASE_FENCED"))
        req = {**body, "engine": engine, "fence": fence, "idempotency_key": key, "destination": dest, "kind": kind,
               **payload, **(sup or {})}
        try:
            out = st.transport.call("POST", "/v1/send", req)
        except GatewayUnavailable:
            return self._outcome(ctx, engine, fence, key, csha, "AMBIGUOUS", "GATEWAY_UNREACHABLE", None,
                                 DeliveryResult("AMBIGUOUS", "GATEWAY_UNREACHABLE"))
        except GatewayCallError as e:
            return self._refused(ctx, engine, fence, key, csha, e)
        r = out["receipt"]
        if r["status"] == "SENT":
            receipt = {"delivery_ref": f"whatsapp:{r['message_id']}", "platform": "whatsapp", "path": "experimental",
                       "engine": engine, "fence": fence, "gateway_key": key, "message_id": r["message_id"],
                       "destination_id": r["destination_id"], "destination_type": r["destination_type"],
                       "content_sha256": csha, "server_ack": r["server_ack"], "asset_sha256": ctx.asset_sha256,
                       "synthetic": bool(r["synthetic"]), "source": "SYNTHETIC" if r["synthetic"] else "PROVIDER"}
            return self._outcome(ctx, engine, fence, key, csha, "SENT", r["code"], r["message_id"],
                                 DeliveryResult("SUCCEEDED", "OK", platform_ref=r["message_id"], receipt=receipt))
        if r["status"] == "AMBIGUOUS":
            return self._outcome(ctx, engine, fence, key, csha, "AMBIGUOUS", r["code"], None,
                                 DeliveryResult("AMBIGUOUS", f"GATEWAY_{r['code']}"[:64]))
        if r["code"] == "RATE_LIMITED" or r["code"] == "FORBIDDEN":
            return self._outcome(ctx, engine, fence, key, csha, "FAILED", r["code"], None,
                                 DeliveryResult("FAILED_TERMINAL", "ACCOUNT_ENFORCEMENT_BLOCK"), block=r["code"])
        return self._outcome(ctx, engine, fence, key, csha, "FAILED", r["code"], None,
                             DeliveryResult("FAILED_RETRYABLE", f"GATEWAY_{r['code']}"[:64]))

    def _human_resolved_absent(self, conn: Connection, ctx: DeliveryContext, since: datetime) -> bool:
        return conn.execute(text("SELECT 1 FROM publication_job_events WHERE tenant_id=:t AND job_id=:j AND"
                                 " event IN ('resolved_not_published', 'reconciled_absent') AND created_at >= :s"),
                            {"t": ctx.tenant_id, "j": uuid.UUID(ctx.job_id), "s": since}).first() is not None

    def _refused(self, ctx: DeliveryContext, engine: str, fence: int, key: str, csha: str,
                 e: GatewayCallError) -> DeliveryResult:
        """The gateway refused before calling the engine (nothing was sent by this request)."""
        code = e.code
        if code.startswith("KILL_SWITCH"):
            res = DeliveryResult("FAILED_TERMINAL", "ACCOUNT_KILL_SWITCH")
        elif code == "ACCOUNT_BLOCKED":
            return self._outcome(ctx, engine, fence, key, csha, "REFUSED", code, None,
                                 DeliveryResult("FAILED_TERMINAL", "ACCOUNT_ENFORCEMENT_BLOCK"),
                                 block=str((e.details or {}).get("signal") or "ENFORCEMENT_RESTRICTED"))
        elif code in ("DUPLICATE_CONTENT", "AMBIGUOUS_UNRESOLVED"):
            res = DeliveryResult("AMBIGUOUS", f"GATEWAY_{code}")  # an earlier send may exist: reconcile, never resend
        elif code == "RATE_LIMITED_LOCAL":
            res = DeliveryResult("FAILED_RETRYABLE", code,
                                 retry_after_s=float((e.details or {}).get("retry_after_s") or 60))
        elif code in ("FENCE_STALE", "FENCE_MISMATCH", "NOT_CONNECTED"):
            res = DeliveryResult("FAILED_RETRYABLE", "LEASE_FENCED" if code.startswith("FENCE") else "ENGINE_NOT_CONNECTED")
        else:
            res = DeliveryResult("FAILED_TERMINAL", f"GATEWAY_{code}"[:64])
        return self._outcome(ctx, engine, fence, key, csha, "AMBIGUOUS" if res.outcome == "AMBIGUOUS" else "REFUSED",
                             code, None, res)

    def _outcome(self, ctx: DeliveryContext, engine: str, fence: int, key: str, csha: str, state: str, code: str,
                 message_id: str | None, res: DeliveryResult, *, block: str | None = None) -> DeliveryResult:
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            self._ledger(conn, ctx, path="experimental", state=state, code=code, engine=engine, fence=fence, key=key,
                         csha=csha, message_id=message_id, synthetic=self.store.transport.synthetic)
            if block:
                self.store.block(conn, ctx.tenant_id, ctx.account_id,
                                 "RATE_LIMITED" if block in ("RATE_LIMITED", "RATE_LIMITED_LOCAL") else
                                 (block if block.startswith("ENFORCEMENT_") else "ENFORCEMENT_RESTRICTED"),
                                 actor=ctx.actor_id, engine=engine)
        self.store.sync_events()
        return res

    # ---- receipts / reconciliation -----------------------------------------------------------------------
    def verify_receipt(self, ctx: DeliveryContext, receipt: dict[str, Any]) -> tuple[bool, str]:
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            if receipt.get("path") == "manual":
                r = self._last(conn, ctx, "MANUAL_RECEIPT")
                if r is None or r["message_id"] != receipt.get("placement_url"):
                    return False, "MANUAL_RECEIPT_NOT_RECORDED"
                if not WA_URL.match(str(receipt.get("placement_url") or "")):
                    return False, "PLACEMENT_URL_INVALID"
                if receipt.get("asset_sha256") != ctx.asset_sha256:
                    return False, "ASSET_HASH_MISMATCH"
                return True, "MANUAL_RECEIPT_MATCHED"
            mid, key = receipt.get("message_id"), receipt.get("gateway_key")
            if not mid or not key:
                return False, "RECEIPT_WITHOUT_MESSAGE_ID"
            ok = conn.execute(text("SELECT 1 FROM whatsapp_send_ledger WHERE tenant_id=:t AND job_id=:j AND"
                                   " gateway_key=:k AND message_id=:m AND state IN ('SENT', 'RECONCILED_SENT')"),
                              {"t": ctx.tenant_id, "j": uuid.UUID(ctx.job_id), "k": key, "m": mid}).first()
            acct = self.store.account_row(conn, ctx.tenant_id, ctx.account_id)
        if not ok:
            return False, "LEDGER_MISMATCH"
        if receipt.get("destination_id") != acct["destination_id"]:
            return False, "DESTINATION_MISMATCH"
        return True, "LEDGER_MATCHED"

    def reconcile(self, ctx: DeliveryContext, *, platform_ref: str | None = None) -> ReconcileResult:
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            last = self._last(conn, ctx, "MANUAL_WORK_ORDER", "MANUAL_RECEIPT", "AMBIGUOUS", "SENT", "REQUESTED",
                              "RECONCILED_SENT", "RECONCILED_ABSENT", "RECONCILE_UNRESOLVED_HOLD", "REFUSED", "FAILED")
        if last is None:
            return ReconcileResult(False, code="NOTHING_SENT")
        if last["path"] == "manual" and last["state"] in ("MANUAL_WORK_ORDER", "MANUAL_RECEIPT"):
            if last["state"] != "MANUAL_RECEIPT":
                return ReconcileResult(None, code="AWAITING_MANUAL_RECEIPT")
            url = last["message_id"]
            if platform_ref is not None and platform_ref != url:
                return ReconcileResult(False, code="PLATFORM_REF_NOT_THE_RECORDED_PLACEMENT")
            return ReconcileResult(True, url, {"delivery_ref": f"whatsapp-manual:{url}", "platform": "whatsapp",
                                               "path": "manual", "placement_url": url,
                                               "asset_sha256": (last["detail"] or {}).get("asset_sha256"),
                                               "observed_at": (last["detail"] or {}).get("observed_at"),
                                               "synthetic": True, "source": "MANUAL_ADMIN_ATTESTED"},
                                   "MANUAL_RECEIPT_FOUND")
        if last["state"] in ("REFUSED", "FAILED") or last["gateway_key"] is None:
            return ReconcileResult(False, code=f"NOT_SENT:{last['code']}"[:64])
        key = last["gateway_key"]
        try:
            r = self.store.transport.call("POST", "/v1/reconcile", {"tenant_id": ctx.tenant_id,
                                                                     "account_id": ctx.account_id,
                                                                     "idempotency_key": key})
        except (GatewayCallError, GatewayUnavailable) as e:
            r = {"found": None, "code": f"LOOKUP_FAILED_{getattr(e, 'code', 'UNREACHABLE')}", "receipt": None}
        rc = r.get("receipt") or {}
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            if r["found"] is True:
                mid = rc.get("message_id")
                if platform_ref is not None and platform_ref != mid:
                    return ReconcileResult(False, code="PLATFORM_REF_MISMATCH")
                self._ledger(conn, ctx, path="experimental", state="RECONCILED_SENT", code=r["code"],
                             engine=last["engine"], fence=last["fence"], key=key, csha=last["content_sha256"],
                             message_id=mid)
                acct = self.store.account_row(conn, ctx.tenant_id, ctx.account_id)
                return ReconcileResult(True, mid, {
                    "delivery_ref": f"whatsapp:{mid}", "platform": "whatsapp", "path": "experimental",
                    "engine": last["engine"], "fence": last["fence"], "gateway_key": key, "message_id": mid,
                    "destination_id": acct["destination_id"], "content_sha256": last["content_sha256"],
                    "synthetic": bool(rc.get("synthetic", True)), "source": "SYNTHETIC"}, "FOUND_BY_GATEWAY")
            if r["found"] is False:
                self._ledger(conn, ctx, path="experimental", state="RECONCILED_ABSENT", code=r["code"],
                             engine=last["engine"], fence=last["fence"], key=key, csha=last["content_sha256"])
                return ReconcileResult(False, code=str(r["code"])[:64])
            self._ledger(conn, ctx, path="experimental", state="RECONCILE_UNRESOLVED_HOLD", code=str(r["code"])[:64],
                         engine=last["engine"], fence=last["fence"], key=key, csha=last["content_sha256"])
        return ReconcileResult(None, code=f"HOLD_FOR_HUMAN:{r['code']}"[:64])

    # ---- manual receipt (human publisher) ----------------------------------------------------------------
    def record_manual_receipt(self, p: Any, job: dict[str, Any], *, placement_url: str, observed_at: datetime,
                              asset_sha256: str, synthetic: bool, note: str | None) -> dict[str, Any]:
        if not p.human or "publisher" not in p.roles:
            raise WhatsAppError(403, "HUMAN_PUBLISHER_REQUIRED", "only a human publisher records a placement receipt")
        if not synthetic:
            raise WhatsAppError(409, "LIVE_PUBLISHING_OFF", "a real placement receipt cannot be recorded while live "
                                "publishing is OFF (production HOLD; T47/T50/T51 pending)")
        if not WA_URL.match(placement_url):
            raise WhatsAppError(422, "PLACEMENT_URL_INVALID", "not a WhatsApp Channel update URL")
        if observed_at.tzinfo is None or observed_at > self.clock():
            raise WhatsAppError(422, "OBSERVED_AT_INVALID", "observed_at needs a timezone and cannot be in the future")
        if asset_sha256 != job["asset_sha256"]:
            raise WhatsAppError(409, "ASSET_HASH_MISMATCH", "the receipt's asset hash differs from the job's")
        ctx = DeliveryContext(tenant_id=p.scope.tenant_id, brand_id=job["brand_id"], property_id=job["property_id"],
                              account_id=job["account_id"], job_id=str(job["job_id"]), attempt=max(1, job["attempts"]),
                              asset_sha256=job["asset_sha256"], content=job["content"], format=job["format"],
                              actor_id=p.actor_id)
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            last = self._last(conn, ctx)
            if last is None or last["state"] != "MANUAL_WORK_ORDER" or job["state"] != "RECONCILE_REQUIRED" \
                    or not job["synthetic"]:  # a released work order takes its own receipt (publishing.manual_release)
                raise WhatsAppError(409, "NO_OPEN_WORK_ORDER", "this job has no open manual work order")
            self._ledger(conn, ctx, path="manual", state="MANUAL_RECEIPT", code="RECORDED_BY_HUMAN",
                         message_id=placement_url,
                         detail={"asset_sha256": asset_sha256, "observed_at": observed_at.isoformat(),
                                 "note": (note or "")[:500], "recorded_by": p.actor_id})
            self.store.event(conn, ctx.tenant_id, ctx.brand_id, ctx.account_id, "manual.receipt_recorded",
                             p.actor_id, code="MANUAL_RECEIPT", detail={"job_id": ctx.job_id, "synthetic": True})
        return {"job_id": ctx.job_id, "state": "MANUAL_RECEIPT_RECORDED", "placement_url": placement_url,
                "synthetic": True, "next": "POST /sandbox/v1/publishing/jobs/{job_id}/reconcile"}


__all__ = ["WhatsAppAdapter", "FORMAT"]
