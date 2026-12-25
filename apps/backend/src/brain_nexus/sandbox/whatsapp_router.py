"""/sandbox/v1/whatsapp: experimental WhatsApp gateway bridge (Mission 39 lane WA; EXPERIMENTAL / PROPOSED beyond
RC4; sandbox, pre-T00). The RC4 manual admin work order stays the default publishing path.

| Method | Path | Who |
|---|---|---|
| GET | ``/whatsapp/readiness`` | any internal principal |
| GET | ``/whatsapp/accounts`` · ``/whatsapp/accounts/{account_id}`` | internal |
| PUT | ``/whatsapp/accounts/{account_id}/settings`` | human ``tenant_admin`` (mode, engine, test account, destination) |
| POST | ``/whatsapp/accounts/{account_id}/connect`` | human ``tenant_admin`` (lease + gateway connect; QR flow) |
| POST | ``/whatsapp/accounts/{account_id}/qr`` | human ``tenant_admin``; response ``Cache-Control: no-store`` |
| GET | ``/whatsapp/accounts/{account_id}/status`` · ``/capabilities`` · ``/ledger`` · ``/events`` | internal |
| GET | ``/whatsapp/accounts/{account_id}/destinations`` | human ``tenant_admin`` |
| GET | ``/whatsapp/accounts/{account_id}/lease`` | internal |
| POST | ``/whatsapp/accounts/{account_id}/lease/switch`` | human ``tenant_admin`` + reason (audited; refused while ambiguous) |
| POST | ``/whatsapp/accounts/{account_id}/lease/release`` | human ``tenant_admin`` |
| POST | ``/whatsapp/accounts/{account_id}/revoke`` | human ``tenant_admin`` + reason (session files deleted) |
| POST | ``/whatsapp/accounts/{account_id}/enforcement/clear`` | human ``tenant_admin`` + reason (human review) |
| POST | ``/whatsapp/kill-switch`` | human ``tenant_admin`` (tenant or account scope) |
| POST | ``/whatsapp/jobs/{job_id}/manual-receipt`` | human ``publisher`` (synthetic receipts only; live OFF) |
| POST | ``/whatsapp/jobs/from-approval`` (Idempotency-Key 8-200) | signed-in ``publisher``: job from an approved piece |
| GET | ``/whatsapp/jobs/{job_id}/package`` · ``/package/download`` | internal: exact text, file and instructions (Mission 44) |
| GET | ``/whatsapp/jobs/{job_id}/release`` | internal: is a manual release possible here, and the last one |
| POST | ``/whatsapp/jobs/{job_id}/release`` | signed-in ``publisher``; closed by default (PROPOSED ADR-0075) |
| POST | ``/whatsapp/releases/{release_id}/review`` · ``/go`` | signed-in ``release_reviewer`` · ``release_human`` |
| POST | ``/whatsapp/releases/{release_id}/place`` · ``/receipt`` · ``/not-placed`` | signed-in ``publisher`` |
| POST | ``/whatsapp/releases/{release_id}/revoke`` | signed-in person with one of these roles |

Client principals are refused everywhere. A QR payload is returned only by ``/qr`` and is never stored or logged.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.manual_release import ReleaseError
from brain_nexus.publishing.whatsapp import from_approved
from brain_nexus.publishing.whatsapp import package as PK
from brain_nexus.publishing.whatsapp.store import WhatsAppError
from brain_nexus.sandbox.service import SandboxError, SandboxService


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WhatsAppSettingsBody(_M):
    mode: Literal["manual", "experimental"]
    engine: Literal["baileys", "wwebjs"] | None = None
    test_account: bool = False
    destination_id: str | None = Field(default=None, max_length=80)
    destination_type: Literal["channel", "group", "community"] | None = None
    reason: str = Field(min_length=3, max_length=500)


class WhatsAppReasonBody(_M):
    reason: str = Field(min_length=3, max_length=500)


class WhatsAppSwitchBody(_M):
    engine: Literal["baileys", "wwebjs"]
    reason: str = Field(min_length=10, max_length=500)


class WhatsAppKillBody(_M):
    scope: Literal["tenant", "account"]
    account_id: str | None = Field(default=None, max_length=64)
    engaged: bool
    reason: str = Field(min_length=3, max_length=500)


class WhatsAppManualReceiptBody(_M):
    placement_url: str = Field(min_length=10, max_length=300)
    observed_at: datetime
    asset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    synthetic: bool
    note: str | None = Field(default=None, max_length=500)


_SHA = r"^[0-9a-f]{64}$"


class WhatsAppFromApproval(_M):
    approval_id: str = Field(min_length=36, max_length=36)
    account_id: str = Field(min_length=1, max_length=64)


class WhatsAppPlannedJob(_M):
    job_id: str
    account_id: str
    state: str
    created: bool


class PackageFile(_M):
    name: str
    sha256: str
    mime: str | None
    bytes: int | None
    in_library: bool


class WhatsAppPackage(_M):
    job_id: str
    channel_name: str | None
    channel_url: str | None
    text: str
    characters: int
    text_sha256: str
    poll_question: str | None
    poll_options: list[str]
    file: PackageFile | None
    asset_sha256: str
    content_sha256: str
    approval_id: str | None
    may_post: bool
    notes: list[str]
    test_material: bool
    steps: list[str]


class ReleaseReason(_M):
    code: str
    message: str


class ReleaseDecision(_M):
    kind: str
    actor_id: str
    reason: str
    evidence_ref: str | None
    evidence_sha256: str | None
    created_at: str


class ReleaseView(_M):
    release_id: str
    brand_id: str
    account_id: str
    job_id: str
    approval_id: str
    asset_sha256: str
    content_sha256: str
    channel_url: str
    environment: str
    state: Literal["REQUESTED", "REVIEWED", "GO", "PLACED", "CLOSED", "REVOKED", "EXPIRED"]
    outcome: Literal["PUBLISHED", "NOT_PLACED"] | None
    requested_by: str
    reviewed_by: str | None
    go_by: str | None
    placed_by: str | None
    placement_url: str | None
    expires_at: str
    created_at: str
    updated_at: str
    decisions: list[ReleaseDecision]


class ReleaseStatus(_M):
    open: bool
    reasons: list[ReleaseReason]
    release: ReleaseView | None
    roles: dict[str, str]


class ReleaseRequestBody(_M):
    channel_url: str = Field(min_length=10, max_length=200)
    reason: str = Field(min_length=3, max_length=500)


class ReleasePlaceBody(_M):
    asset_sha256: str = Field(pattern=_SHA)
    content_sha256: str = Field(pattern=_SHA)
    reason: str = Field(min_length=3, max_length=500)


class ReleaseSignBody(ReleasePlaceBody):
    evidence_ref: str = Field(min_length=3, max_length=300)
    evidence_sha256: str = Field(pattern=_SHA)


class ReleaseReceiptBody(_M):
    placement_url: str = Field(min_length=10, max_length=300)
    observed_at: datetime
    asset_sha256: str = Field(pattern=_SHA)
    note: str = Field(min_length=3, max_length=500)


def build_whatsapp_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/whatsapp")

    def S(request: Request) -> Any:
        s = getattr(request.app.state, "publishing_services", None)
        if s is None:
            from brain_nexus.publishing.engine.factory import build_services

            s = build_services(svc.db, svc.settings)
            request.app.state.publishing_services = s
        return s

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except (WhatsAppError, EngineError, ReleaseError) as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    @r.get("/readiness")
    def readiness(request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        st = S(request).whatsapp
        return st.config.readiness(st.transport.name)

    @r.get("/accounts")
    def accounts(request: Request, brand_id: str | None = None,
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        return {"items": call(S(request).whatsapp.list, p, p.scope.brand_id or brand_id)}

    @r.get("/accounts/{account_id}")
    def account(account_id: str, request: Request, authorization: str | None = Header(default=None)):
        return call(S(request).whatsapp.get, svc.principal(authorization), account_id)

    @r.put("/accounts/{account_id}/settings")
    def settings(account_id: str, body: WhatsAppSettingsBody, request: Request,
                 authorization: str | None = Header(default=None)):
        return call(S(request).whatsapp.configure, svc.principal(authorization), account_id, mode=body.mode,
                    engine=body.engine, test_account=body.test_account, destination_id=body.destination_id,
                    destination_type=body.destination_type, reason=body.reason)

    @r.post("/accounts/{account_id}/connect")
    def connect(account_id: str, request: Request, authorization: str | None = Header(default=None)):
        return call(S(request).whatsapp.connect, svc.principal(authorization), account_id)

    @r.post("/accounts/{account_id}/qr")
    def qr(account_id: str, request: Request, authorization: str | None = Header(default=None)):
        out = call(S(request).whatsapp.qr, svc.principal(authorization), account_id)
        return JSONResponse(out, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})

    @r.get("/accounts/{account_id}/status")
    def status(account_id: str, request: Request, authorization: str | None = Header(default=None)):
        return call(S(request).whatsapp.status, svc.principal(authorization), account_id)

    @r.get("/accounts/{account_id}/capabilities")
    def capabilities(account_id: str, request: Request, authorization: str | None = Header(default=None)):
        return call(S(request).whatsapp.capabilities, svc.principal(authorization), account_id)

    @r.get("/accounts/{account_id}/destinations")
    def destinations(account_id: str, request: Request, authorization: str | None = Header(default=None)):
        return call(S(request).whatsapp.destinations, svc.principal(authorization), account_id)

    @r.get("/accounts/{account_id}/lease")
    def lease(account_id: str, request: Request, authorization: str | None = Header(default=None)):
        a = call(S(request).whatsapp.get, svc.principal(authorization), account_id)
        return {"account_id": account_id, "engine": a["engine"], "lease": a["lease"],
                "unresolved_ambiguous": a["unresolved_ambiguous"], "blocked": a["blocked"]}

    @r.post("/accounts/{account_id}/lease/switch")
    def switch(account_id: str, body: WhatsAppSwitchBody, request: Request,
               authorization: str | None = Header(default=None)):
        return call(S(request).whatsapp.switch_engine, svc.principal(authorization), account_id, body.engine,
                    body.reason)

    @r.post("/accounts/{account_id}/lease/release")
    def release(account_id: str, request: Request, authorization: str | None = Header(default=None)):
        return call(S(request).whatsapp.release, svc.principal(authorization), account_id)

    @r.post("/accounts/{account_id}/revoke")
    def revoke(account_id: str, body: WhatsAppReasonBody, request: Request,
               authorization: str | None = Header(default=None)):
        return call(S(request).whatsapp.revoke, svc.principal(authorization), account_id, body.reason)

    @r.post("/accounts/{account_id}/enforcement/clear")
    def clear(account_id: str, body: WhatsAppReasonBody, request: Request,
              authorization: str | None = Header(default=None)):
        return call(S(request).whatsapp.clear_block, svc.principal(authorization), account_id, body.reason)

    @r.get("/accounts/{account_id}/ledger")
    def ledger(account_id: str, request: Request, limit: int = 200,
               authorization: str | None = Header(default=None)):
        return {"items": call(S(request).whatsapp.ledger, svc.principal(authorization), account_id, limit)}

    @r.get("/accounts/{account_id}/events")
    def events(account_id: str, request: Request, limit: int = 200,
               authorization: str | None = Header(default=None)):
        return {"items": call(S(request).whatsapp.events, svc.principal(authorization), account_id, limit)}

    @r.post("/kill-switch")
    def kill(body: WhatsAppKillBody, request: Request, authorization: str | None = Header(default=None)):
        return call(S(request).whatsapp.set_kill, svc.principal(authorization), scope=body.scope,
                    account_id=body.account_id, engaged=body.engaged, reason=body.reason)

    @r.post("/jobs/{job_id}/manual-receipt")
    def manual_receipt(job_id: str, body: WhatsAppManualReceiptBody, request: Request,
                       authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        s = S(request)
        job = call(s.engine.get, p, job_id)
        if job["platform"] != "whatsapp":
            raise SandboxError(409, "NOT_A_WHATSAPP_JOB", "this publication job is not a WhatsApp job")
        job = job | {"job_id": job_id}
        return call(s.whatsapp_adapter.record_manual_receipt, p, job, placement_url=body.placement_url,
                    observed_at=body.observed_at, asset_sha256=body.asset_sha256, synthetic=body.synthetic,
                    note=body.note)

    # ---- content package and manual release (Mission 44) -------------------------------------------------
    @r.post("/jobs/from-approval", status_code=201, response_model=WhatsAppPlannedJob)
    def from_approval(body: WhatsAppFromApproval, request: Request, authorization: str | None = Header(default=None),
                      idempotency_key: str = Header(min_length=8, max_length=200)) -> dict[str, Any]:
        made, job = call(from_approved.plan, S(request).engine, svc.principal(authorization), approval_id=body.approval_id,
                         account_id=body.account_id, idempotency_key=idempotency_key)
        return {"job_id": job["job_id"], "account_id": job["account_id"], "state": job["state"], "created": made}

    @r.get("/jobs/{job_id}/package", response_model=WhatsAppPackage)
    def package(job_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.package, svc.principal(authorization), job_id)[0]

    @r.get("/jobs/{job_id}/package/download", response_class=Response)
    def package_zip(job_id: str, request: Request, authorization: str | None = Header(default=None)) -> Response:
        s = S(request)
        pack, job = call(s.release.package, svc.principal(authorization), job_id)
        data = None
        if pack["file"]:
            try:
                data = s.whatsapp_adapter.assets.get(job["tenant_id"], job["brand_id"], pack["file"]["sha256"])
            except Exception:  # noqa: BLE001 - whatever the store says: without its file there is no package
                data = None
            if data is None or hashlib.sha256(data).hexdigest() != pack["file"]["sha256"]:
                raise SandboxError(409, "FILE_UNAVAILABLE", "the approved file cannot be read from the media library")
        return Response(PK.archive(pack, data), media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="whatsapp-package-{job_id[:8]}.zip"', "Cache-Control": "no-store"})

    @r.get("/jobs/{job_id}/release", response_model=ReleaseStatus)
    def release_status(job_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.status, svc.principal(authorization), job_id)

    @r.post("/jobs/{job_id}/release", status_code=201, response_model=ReleaseView)
    def release_request(job_id: str, body: ReleaseRequestBody, request: Request,
                        authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.request, svc.principal(authorization), job_id, **body.model_dump())

    @r.post("/releases/{release_id}/review", response_model=ReleaseView)
    def release_review(release_id: str, body: ReleaseSignBody, request: Request,
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.review, svc.principal(authorization), release_id, **body.model_dump())

    @r.post("/releases/{release_id}/go", response_model=ReleaseView)
    def release_go(release_id: str, body: ReleaseSignBody, request: Request,
                   authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.go, svc.principal(authorization), release_id, **body.model_dump())

    @r.post("/releases/{release_id}/place", response_model=ReleaseView)
    def release_place(release_id: str, body: ReleasePlaceBody, request: Request,
                      authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.place, svc.principal(authorization), release_id, **body.model_dump())

    @r.post("/releases/{release_id}/receipt", response_model=ReleaseView)
    def release_receipt(release_id: str, body: ReleaseReceiptBody, request: Request,
                        authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.receipt, svc.principal(authorization), release_id, **body.model_dump())

    @r.post("/releases/{release_id}/not-placed", response_model=ReleaseView)
    def release_not_placed(release_id: str, body: WhatsAppReasonBody, request: Request,
                           authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.not_placed, svc.principal(authorization), release_id, reason=body.reason)

    @r.post("/releases/{release_id}/revoke", response_model=ReleaseView)
    def release_revoke(release_id: str, body: WhatsAppReasonBody, request: Request,
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.revoke, svc.principal(authorization), release_id, reason=body.reason)

    return r


__all__ = ["build_whatsapp_router"]
