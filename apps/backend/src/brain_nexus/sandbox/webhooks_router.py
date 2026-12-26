"""/sandbox/v1/webhooks: authenticated provider webhook intake (home lane B, 2026-12-21; sandbox, pre-T00).

* ``POST /sandbox/v1/webhooks/heygen/{tenant_id}``  HeyGen v3 webhook delivery (docs/webhooks, AI-read 2026-12-21)

There is no bearer/session principal on a provider webhook: authenticity is the documented ``signature`` header
(hex HMAC-SHA256 of the RAW body with the endpoint secret), verified in constant time BEFORE the body is parsed. The
secret is configuration by reference only: the env var NAMED by ``providers.heygen.webhook_secret_env`` (default
``HEYGEN_WEBHOOK_SECRET``) in the git-ignored provider config; the value is never logged, echoed or stored.

The tenant comes from the path because the endpoint is registered per deployment/tenant by a human (one secret per
registered endpoint); every database statement then runs under that tenant's forced-RLS scope.

Outcomes (every one audited; nothing from the body is echoed):
* 413 body too large; 404 unknown tenant (no audit target); 503 secret not configured (fail closed);
* 401 signature missing/invalid, 400 event id / body invalid -> REJECTED, audited (``provider.webhook.rejected``);
* 200 DUPLICATE (event id already stored durably: no-op), IGNORED_EVENT (unhandled type, stored),
  UNKNOWN_VIDEO (signed but not a video this deployment submitted: stored + audited as rejected, nothing acted on;
  answered 2xx so HeyGen does not retry), ACCEPTED (the job gets a reconcile signal; the asset is fetched later by a
  fresh status read, never from the payload URL).
No timestamp/replay window is documented by HeyGen (re-read 2026-12-21): durable event-id dedup + known-video-only.
The handler does no network I/O, so it answers well within HeyGen's documented 5 s.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from brain_nexus.connectors import heygen_webhook as hw
from brain_nexus.core import audit
from brain_nexus.core.contracts import EventStatus
from brain_nexus.sandbox.service import SandboxError, SandboxService

DEFAULT_SECRET_ENV = "HEYGEN_WEBHOOK_SECRET"
_TENANT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
ACTOR = "system:heygen-webhook"


class WebhookAck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["ACCEPTED", "DUPLICATE", "UNKNOWN_VIDEO", "IGNORED_EVENT"]
    event_id: str
    acted: bool
    signal_only: Literal[True] = True
    publish_effect: Literal["NONE"] = "NONE"


def secret_env_name(environ: Any = None) -> str:
    """The env var NAME from the provider config (never the value). Invalid/absent config => the default name."""
    try:
        from brain_nexus.connectors.provider_setup import provider_config_path

        path = provider_config_path(environ)
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        name = ((data.get("providers") or {}).get("heygen") or {}).get("webhook_secret_env")
        return name if isinstance(name, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", name) else DEFAULT_SECRET_ENV
    except (OSError, ValueError):
        return DEFAULT_SECRET_ENV


def build_webhooks_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/webhooks", tags=["sandbox-webhooks"])

    def _audit(conn: Any, tenant_id: str, event_type: str, status: EventStatus, key: str, detail: dict) -> None:
        env = audit.audit_envelope(tenant_id=tenant_id, brand_id=None, property_id=None, actor_id=ACTOR,
                                   event_type=event_type, task_id="n/a", correlation_id=key[:128],
                                   idempotency_key=key[:200], payload_ref=f"webhook:heygen:{key[:64]}", status=status)
        audit.append(conn, svc.settings.audit_hmac_key, svc.settings.audit_key_id, env, detail)

    def _handle(tenant_id: str, raw: bytes, headers: dict[str, str], cid: str) -> dict[str, Any]:
        if not _TENANT.match(tenant_id):
            raise SandboxError(404, "NOT_FOUND", "unknown webhook target")
        with svc.db.scoped(tenant_id) as conn:
            if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "unknown webhook target")
        digest = hw.body_sha256(raw)
        secret = os.environ.get(secret_env_name()) or None
        try:
            event = hw.parse_event(raw, headers, secret=secret)
        except hw.WebhookRejected as e:
            with svc.db.scoped(tenant_id) as conn:
                _audit(conn, tenant_id, "provider.webhook.rejected", EventStatus.rejected, f"webhook:{digest[:40]}",
                       {"provider_id": "heygen", "code": e.code, "body_sha256": digest, "body_bytes": len(raw),
                        "correlation_id": cid})
            status = {"BODY_TOO_LARGE": 413, "SECRET_NOT_CONFIGURED": 503, "SIGNATURE_INVALID": 401}.get(e.code, 400)
            raise SandboxError(status, f"WEBHOOK_{e.code}", str(e)) from e
        with svc.db.scoped(tenant_id) as conn:
            outcome, job = hw.record_event(conn, tenant_id, event, raw_body=raw)
            ok = outcome in ("ACCEPTED", "IGNORED_EVENT", "DUPLICATE")
            _audit(conn, tenant_id, "provider.webhook.duplicate" if outcome == "DUPLICATE" else
                   "provider.webhook.received" if ok else "provider.webhook.rejected",
                   EventStatus.duplicate if outcome == "DUPLICATE" else
                   EventStatus.accepted if ok else EventStatus.rejected, f"webhook:{event.event_id}",
                   {"provider_id": "heygen", "outcome": outcome, "event_type": event.event_type,
                    "event_id": event.event_id, "video_id": event.video_id,
                    "job_id": str(job["job_id"]) if job else None, "body_sha256": digest, "correlation_id": cid})
        return {"outcome": outcome, "event_id": event.event_id, "acted": outcome == "ACCEPTED"}

    @r.post("/heygen/{tenant_id}", response_model=WebhookAck,
            responses={401: {"description": "signature missing or invalid (audited)"},
                       400: {"description": "event id or body invalid (audited)"},
                       404: {"description": "unknown webhook target"},
                       413: {"description": "body above the size bound (audited)"},
                       503: {"description": "webhook secret not configured (fail closed, audited)"}})
    async def heygen_webhook(tenant_id: str, request: Request) -> dict[str, Any]:
        """Signed HeyGen delivery -> durable dedup -> reconcile signal for a known video. Never fetches anything."""
        declared = request.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > hw.MAX_BODY_BYTES:
            raise SandboxError(413, "WEBHOOK_BODY_TOO_LARGE", "webhook body above the size bound")
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > hw.MAX_BODY_BYTES:
                break
        cid = getattr(request.state, "correlation_id", "missing-correlation-id")
        return await run_in_threadpool(_handle, tenant_id, raw, dict(request.headers), cid)

    return r


__all__ = ["build_webhooks_router", "WebhookAck", "secret_env_name", "DEFAULT_SECRET_ENV"]
