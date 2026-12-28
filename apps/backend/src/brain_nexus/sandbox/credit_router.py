"""/sandbox/v1/credits: W30 NEXUS credit ledger and pricing engine.

A client with credits of its own (Mission 45): runs write its wallet at the approved price, and the reading addresses below show that wallet
and the holds of the brand (``wallet_of`` client). Every other client: SYNTHETIC TEST CREDITS ONLY, as described here.

``POST /runs`` runs W30 through the Central Brain (A01 V4C15 -> A45 V4C16 -> A45 V4C17 -> A44 V4C18) and ends PENDING
a named independent human (pricing review) in Approvals; the requester cannot approve it. It needs the founder,
``publisher`` or ``brand_editor`` role and an ``Idempotency-Key``; a synthetic test grant needs ``founder``.
``GET /runs`` lists the brand's W30 runs. ``GET /wallet``, ``GET /ledger`` and ``GET /reconciliation`` read the
brand's synthetic wallet, its append-only entries and the entries-vs-balance reconciliation (reported, never fixed)
under forced RLS. ``GET /price-book`` is the only endpoint a ``client_viewer`` may call: it never returns supplier
cost or the gross spread to a client. Nothing here bills, collects a payment, issues an invoice, buys a top-up or
holds a commercial price, and no provider is called.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain import credit_client as cc
from brain_nexus.agents.central_brain import credit_ledger as cl
from brain_nexus.agents.central_brain.contracts import CreditLedgerParams
from brain_nexus.agents.central_brain.skills_credit import CREDIT_DEFINITION
from brain_nexus.core.access_scope import whole_client
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope, is_client_owner, is_reader
from brain_nexus.core.clients import ClientError, is_client_person
from brain_nexus.core.commercial import subscriptions
from brain_nexus.core.commercial.common import WORK_UNITS
from brain_nexus.core.contracts import format_utc
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, CLIENT_ROLES, SandboxError, SandboxService

RUN_ROLES = frozenset({"founder", "publisher", "brand_editor"})
GRANT_ROLES = frozenset({"founder"})
READ_ROLES = RUN_ROLES | frozenset({"sandbox_approver", "sandbox_reviewer"})


def _ts(v: Any) -> str | None:
    return format_utc(v) if v is not None and hasattr(v, "astimezone") else (str(v) if v is not None else None)


def run_summary(view: dict[str, Any], decision: str | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    outs = {s.get("capability_id"): s.get("output") or {} for s in view.get("steps") or []}
    pb, w, st, rv = (res.get("price_book") or outs.get("V4C15") or {}, res.get("wallet") or outs.get("V4C16") or {},
                     res.get("settlement") or outs.get("V4C17") or {}, res.get("review") or outs.get("V4C18") or {})
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "approval_decision": decision, "failure_code": fail.get("code") or fail.get("failure_class"),
            "failure_message": fail.get("message"), "price_book_decision": pb.get("decision"),
            "proposed_versions": [{"unit_key": p["unit_key"], "version": p["version"], "rate_status": p["rate_status"],
                                   "rate_microcredits": p["rate_microcredits"], "effective_from": p["effective_from"],
                                   "rollback_to_version": p.get("rollback_to_version")}
                                  for p in pb.get("proposed") or []],
            "price_errors": list(pb.get("errors") or []), "ledger_results": list(res.get("ledger_results") or []),
            "held": list(w.get("held") or []) + list(st.get("held") or []), "review_decision": rv.get("decision"),
            "findings": list(rv.get("findings") or []),
            "wallet_of": res.get("wallet_of") or ("client" if pb.get("in_force") else "test"),
            "reconciliation_state": (res.get("reconciliation_after") or {}).get("state") or rv.get("reconciliation_state"),
            "created_at": view.get("created_at"), "activated": False, "billed": False, "synthetic": True}


def build_credit_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/credits", dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

    def corr(request: Request) -> str:
        return getattr(request.state, "correlation_id", "missing-correlation-id")

    def internal(authorization: str | None) -> Principal:
        p = svc.principal(authorization)  # client principals refused (deny by default)
        if not (p.roles & READ_ROLES) and not is_client_owner(p) and not is_reader(p):  # these read; RUN_ROLES still decides a run
            raise SandboxError(403, "FORBIDDEN", "the credit ledger needs an internal team role")
        return p

    def brand_of(p: Principal, brand_id: str | None) -> str:
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return b

    def whole_brand(p: Principal, brand_id: str | None) -> str:
        """The credits of a brand are for people who have access to all of it, not to one property (like ``/my-plan``)."""
        b = brand_of(p, brand_id)
        if p.brands is not None and b not in p.brands:
            raise SandboxError(403, "SCOPE_DENIED", "the credits of a brand are shown to people who have access to the whole brand")
        return b

    def told(p: Principal, summary: dict[str, Any]) -> dict[str, Any]:
        """Whether the wallet of the whole client adds up is not told to a person of chosen brands."""
        return summary if p.brands is None or summary["wallet_of"] != "client" else {**summary, "reconciliation_state": None}

    def of_client(tenant: str) -> bool:
        """The client has credits of its own (the same question as ``credit_client.snapshot`` asks)."""
        with whole_client(), svc.db.scoped(tenant) as conn:
            try:
                return subscriptions.allowed(conn, tenant) is not None or cl.get_wallet(conn, tenant, None) is not None
            except ClientError:  # suspended or ended
                return True

    @r.post("/runs", status_code=202, response_model=m.CreditRunResult)
    def create(body: m.CreditRunCreate, request: Request, authorization: str | None = Header(default=None)):
        p = internal(authorization)
        if not (p.roles & RUN_ROLES):
            raise SandboxError(403, "FORBIDDEN", "a credit ledger run needs the founder, publisher or brand_editor role")
        if any(o.op == "grant" for o in body.operations) and not (p.roles & GRANT_ROLES):
            raise SandboxError(403, "FORBIDDEN", "a synthetic test grant needs the founder role")
        b = brand_of(p, body.brand_id)
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        params = CreditLedgerParams.model_validate(body.model_dump(mode="json", exclude={"brand_id"}))
        op = "credit_ledger_run"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_credit_ledger, p, b, params, key, corr(request))
            result = told(p, run_summary(view))
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    @r.get("/runs", response_model=m.CreditRunList)
    def list_runs(brand_id: str | None = None, limit: int = 20, authorization: str | None = Header(default=None)):
        p = internal(authorization)
        b = brand_of(p, brand_id)
        rows = svc.brain.store.list(p.scope.tenant_id, b, limit=max(1, min(limit, 100)), workflow_id="W30")
        ids = [x["approval_id"] for x in rows if x.get("approval_id")]
        decisions: dict[str, str] = {}
        if ids:
            with svc.db.scoped(p.scope.tenant_id, b) as conn:
                decisions = {str(a): d for a, d in conn.execute(
                    text("SELECT approval_id, decision FROM approvals WHERE approval_id = ANY(:ids) AND brand_id=:b"),
                    {"ids": ids, "b": b}).all()}
        items = [told(p, run_summary(v, decisions.get(v["approval_id"] or "")))
                 for v in (svc.brain.view(x, include_events=False) for x in rows)]
        return {"items": items, "next_cursor": None, "synthetic": True}

    @r.get("/wallet", response_model=m.CreditWalletOut)
    def wallet(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = internal(authorization)
        b = whole_brand(p, brand_id)
        with whole_client():  # the wallet belongs to the whole client; only the holds of this brand are shown, and the totals as below
            s = cc.snapshot(svc.db, p.scope.tenant_id, b, [])
        if s is not None:
            totals = s["wallet"] or {}
            if p.brands is not None:  # like /my-plan: no total may count what a person of chosen brands cannot open
                totals = dict.fromkeys(totals)
            return {"brand_id": b, "wallet_of": "client", "wallet_exists": s["wallet"] is not None, **totals,
                    "open_reservations": len(s["open"]), "stop": s["stop"], "price_version": s["price_version"],
                    "work": [{"unit": u, "name": WORK_UNITS[u], "microcredits": n} for u, n in s["charges"].items()],
                    "open_holds": [{k: v for k, v in o.items() if k != "key"} for o in s["open"]], "synthetic": True}
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            w = cl.get_wallet(conn, p.scope.tenant_id, b)
            n = conn.execute(text("SELECT count(*) FROM credit_reservations WHERE tenant_id=:t AND brand_id=:b"
                                  " AND state='RESERVED'"), {"t": p.scope.tenant_id, "b": b}).scalar_one()
        if w is None:
            return {"brand_id": b, "wallet_exists": False, "open_reservations": 0, "synthetic": True}
        return {"brand_id": b, "wallet_exists": True, **{k: int(w[k]) for k in cl.BALANCE_COLS},
                "open_reservations": int(n), "created_at": _ts(w["created_at"]), "synthetic": True}

    @r.get("/ledger", response_model=m.CreditLedgerOut)
    def ledger(brand_id: str | None = None, limit: int = 200,
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = internal(authorization)
        b = whole_brand(p, brand_id)
        from brain_nexus.agents.central_brain.credit_pipeline import reservation_fact

        n = max(1, min(limit, 1000))
        client = of_client(p.scope.tenant_id)
        with whole_client(), svc.db.scoped(p.scope.tenant_id, None if client else b) as conn:
            es = cl.entries(conn, p.scope.tenant_id, None, used_by=b, limit=n) if client else cl.entries(conn, p.scope.tenant_id, b, limit=n)
            rs = cl.reservations(conn, p.scope.tenant_id, None, used_by=b) if client else cl.reservations(conn, p.scope.tenant_id, b)
        items = [{"transaction_id": str(e["transaction_id"]), "kind": e["kind"],
                  "reservation_id": str(e["reservation_id"]) if e["reservation_id"] else None,
                  "idempotency_key": e["idempotency_key"], **{d: int(e[d]) for d in cl.DELTAS},
                  "reason": e["reason"], "actor_id": e["actor_id"],
                  "execution_id": str(e["execution_id"]) if e["execution_id"] else None,
                  "created_at": _ts(e["created_at"]), "synthetic": True} for e in es]
        return {"brand_id": b, "items": items, "reservations": [reservation_fact(x) for x in rs], "synthetic": True}

    @r.get("/reconciliation", response_model=m.CreditReconciliationOut)
    def reconciliation(brand_id: str | None = None, authorization: str | None = Header(default=None)):
        p = internal(authorization)
        b = whole_brand(p, brand_id)
        client = of_client(p.scope.tenant_id)
        with whole_client(), svc.db.scoped(p.scope.tenant_id, None if client else b) as conn:
            rec = cl.reconciliation(conn, p.scope.tenant_id, None if client else b)
            if client and p.brands is not None:  # like /my-plan: whether the whole client's wallet adds up is not told, nor its sums
                own = cl.entries(conn, p.scope.tenant_id, None, used_by=b, limit=1000)
                rec = {"state": "NOT_SHOWN", "entry_count": len(own), "sums": {}, "discrepancies": []}
        return {"brand_id": b, "state": rec["state"], "entry_count": rec["entry_count"], "sums": rec["sums"],
                "discrepancies": rec["discrepancies"], "auto_fixed": False, "synthetic": True}

    @r.get("/price-book", response_model=m.CreditPriceBookOut)
    def price_book(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization, client_ok=True)
        # the most restrictive role wins; nobody signed in for a client sees our supplier costs or spread
        client = bool(p.roles & CLIENT_ROLES) or is_client_owner(p)
        if not client and not (p.roles & READ_ROLES) and not is_reader(p):
            raise SandboxError(403, "FORBIDDEN", "no price-book view for the authenticated roles (deny by default)")
        client = client or is_client_person(p)
        b = brand_of(p, brand_id)
        from brain_nexus.agents.central_brain.credit_pipeline import book_fact

        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            book = [book_fact(x) for x in cl.price_book(conn, p.scope.tenant_id, b)]
        if client:
            items = [{k: v for k, v in cl.client_price_view(e).items()} for e in book
                     if e["approval_decision"] == "GO"]
        else:
            items = [{**e, "supplier_cost_visibility": "INTERNAL",
                      "gross_spread": cl.gross_spread(e["rate_microcredits"], e["supplier_cost_microcredits"])}
                     for e in book]
        return {"brand_id": b, "audience": "client" if client else "internal", "credit_definition": CREDIT_DEFINITION,
                "items": items, "synthetic": True}

    return r


__all__ = ["build_credit_router", "run_summary"]
