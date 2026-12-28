"""What a client sees of its plan, credits, documents and data, and the two addresses without a sign-in (Mission 45, T37 to T43).

``/sandbox/v1/my-plan``           the client's own subscription, limits, credits and simulated documents; never a supplier's cost
``/sandbox/v1/my-data``           take the data along, ask for its deletion, see what the platform's people opened
``/sandbox/v1/payments/webhook``  events of the payment gateway: "not found" while payments are off, signed or refused
``/sandbox/v1/sign-up``           an application to become a client: "not found" while the form is closed
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from brain_nexus.core.commercial.brand_limits import BrandLimits
from brain_nexus.core.commercial.invoices import Invoices
from brain_nexus.core.commercial.payments import MAX_BODY, SECRET_ENV, Payments, payments_on
from brain_nexus.core.commercial.privacy import Privacy
from brain_nexus.core.commercial.signup import Signups
from brain_nexus.core.commercial.subscriptions import Subscriptions
from brain_nexus.sandbox import commercial_models as m
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call
from brain_nexus.sandbox.service import SandboxError

Auth = Header(default=None)


def build_my_plan_router(svc: Any, payments: Payments) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1", tags=["my-plan"], responses=STANDARD_ERRORS)
    x = (svc.db, svc.settings)
    subs, docs, privacy, signups, limits = Subscriptions(*x), Invoices(*x), Privacy(*x), Signups(*x), BrandLimits(*x)

    def who(authorization: str | None) -> Any:
        """Also a person of the client who only reads: each function takes the client from the sign-in and says who may do it."""
        return svc.principal(authorization, client_ok=True)

    @r.get("/my-plan", response_model=m.MyPlan)
    def my_plan(authorization: str | None = Auth) -> Any:
        return {**_call(subs.mine, who(authorization)), "payments_on": payments_on()}

    @r.get("/my-plan/brand-limits", response_model=m.BrandLimitList)
    def my_brand_limits(authorization: str | None = Auth) -> Any:
        return _call(limits.mine, who(authorization))

    @r.put("/my-plan/brand-limits/{brand_id}", response_model=m.BrandLimitList)
    def set_my_brand_limit(brand_id: str, body: m.BrandLimitIn, authorization: str | None = Auth) -> Any:
        return _call(limits.set_mine, who(authorization), brand_id, body.model_dump())

    @r.get("/my-plan/invoices", response_model=m.InvoiceList)
    def my_invoices(authorization: str | None = Auth) -> Any:
        return _call(docs.mine, who(authorization))

    @r.get("/my-plan/invoices/{invoice_id}", response_model=m.InvoiceOut)
    def my_invoice(invoice_id: str, authorization: str | None = Auth) -> Any:
        return _call(docs.mine_one, who(authorization), invoice_id)

    @r.get("/my-data", response_model=m.MyData)
    def my_data(authorization: str | None = Auth) -> Any:
        return _call(privacy.mine, who(authorization))

    @r.post("/my-data/export", response_class=StreamingResponse, responses={200: {"content": {"application/zip": {}}, "description": "one ZIP file"}})
    def export_my_data(body: m.ExportIn, authorization: str | None = Auth) -> StreamingResponse:
        f, proof = _call(privacy.export, who(authorization), with_files=body.with_files)
        return StreamingResponse(iter(lambda: f.read(1 << 20), b""), media_type="application/zip", background=BackgroundTask(f.close), headers={
            "Content-Disposition": 'attachment; filename="my-data.zip"', "Content-Length": str(proof["bytes"]), "Cache-Control": "no-store",
            "X-Content-SHA256": proof["sha256"]})

    @r.post("/my-data/deletion", response_model=m.MyData, status_code=201)
    def ask_for_deletion(body: m.ReasonIn, authorization: str | None = Auth) -> Any:
        return _call(privacy.ask_deletion, who(authorization), body.reason)

    @r.post("/my-data/deletion/{request_id}/withdraw", response_model=m.MyData)
    def withdraw_deletion(request_id: str, authorization: str | None = Auth) -> Any:
        return _call(privacy.withdraw, who(authorization), request_id)

    @r.get("/my-data/support-log", response_model=m.SupportLog)
    def support_log(authorization: str | None = Auth) -> Any:
        return _call(privacy.support_log, who(authorization))

    @r.post("/payments/webhook/{gateway}/{tenant_id}", response_model=m.PaymentEventOut)
    async def payment_event(gateway: str, tenant_id: str, request: Request) -> Any:
        if not payments_on() or gateway != payments.gateway.name:
            raise SandboxError(404, "NOT_FOUND", "not found")
        if not os.environ.get(SECRET_ENV):
            raise SandboxError(503, "WEBHOOK_SECRET_NOT_CONFIGURED", "events cannot be checked, so none is accepted")
        body = b""
        async for part in request.stream():
            body += part
            if len(body) > MAX_BODY:
                raise SandboxError(413, "BODY_TOO_LARGE", "the event is too large")
        return await run_in_threadpool(_call, payments.receive, tenant_id, body, request.headers.get("BN-Payment-Signature"))

    @r.get("/sign-up", response_model=m.SignupOffer)
    def sign_up_offer() -> Any:
        return _call(signups.offer)

    @r.post("/sign-up", response_model=m.SignupReceipt, status_code=201)
    def apply_to_sign_up(body: m.SignupIn) -> Any:
        return _call(signups.apply, body.model_dump())

    @r.post("/sign-up/state", response_model=m.SignupState)
    def sign_up_state(body: m.SignupLook) -> Any:
        return _call(signups.look, body.request_id, body.secret)

    return r


__all__ = ["build_my_plan_router"]
