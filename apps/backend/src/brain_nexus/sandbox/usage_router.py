"""/sandbox/v1/usage: W29 universal usage metering and cost DNA (PROTOTYPE, sandbox).

Append-only evidence intake (deterministic code, audited, RLS-scoped; nothing is fetched from a provider):

* ``POST /records``: one provider request + meter line. Dedup on (tenant, provider, request, line): an identical
  repeat is a no-op (``duplicate: true``), a different body for the same line is refused (409). Failed and
  incomplete usage is recorded. A non-synthetic line with a non-zero or unknown quantity is real spend and is
  denied (spend cap 0) and audited. ``reservation_id`` must name a ``spend_reservations`` row of the tenant with
  the same provider/synthetic flag (the mock gateway's reservation).
* ``POST /rate-cards``, ``POST /fx-records``, ``POST /invoices``: supplied rate-card versions, FX evidence and
  invoice entries (recorded or synthetic, each with its source). Versions and corrections are new rows; nothing
  is updated or deleted.
* ``POST /runs`` runs W29 through the Central Brain (five executable steps) and ends PENDING a named human;
  invoice discrepancies are recorded as OPEN escalations for the billing owner. ``GET`` lists everything.
* ``GET /basis/stored-size`` (Mission 45): what each brand of the client stores now. A run with ``basis_from`` =
  ``stored_size`` measures it again itself and shares the common cost by it. Only for a person of the whole client: the
  figures of the other brands are not for a person of one brand.
* ``POST /sandbox/v1/platform/usage/runs`` (Mission 46): the same run, started by a platform administrator for one named brand
  of one named client. /usage is a page of the platform, so nobody else can start it there. Its record, its stored-size basis and
  its approval stay with the client; both audit chains say who started it. A decision the owner can take back.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain import usage_meter as um
from brain_nexus.agents.central_brain.contracts import UsageMeteringParams
from brain_nexus.agents.central_brain.skills_usage import BILLING_OWNER, W29_EXCEPTIONS, W29_GATES
from brain_nexus.agents.central_brain.usage_pipeline import for_reader
from brain_nexus.connectors.provider_gateway import MockProvider
from brain_nexus.core import audit
from brain_nexus.core.access_scope import READING
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope, for_client
from brain_nexus.core.clients import ClientError, ClientStore, operator_tenant, require_platform_admin
from brain_nexus.core.contracts import EventStatus
from brain_nexus.media import stored_size
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
NOTE = ("Usage, rates, FX and invoices are recorded or synthetic evidence supplied to the sandbox; nothing is fetched "
        "from a provider, reserved, paid or committed. Missing quantity, rate or FX stays UNKNOWN (never 0).")


def _ts(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        from brain_nexus.core.contracts import format_utc

        return format_utc(v)
    return str(v)


def _q(v: Any) -> str:
    return um.fmt(um.dec(v))


def record_out(r: dict[str, Any], duplicate: bool = False) -> dict[str, Any]:
    return {"usage_record_id": r["usage_record_id"], "brand_id": r.get("brand_id"), "provider_id": r["provider_id"],
            "request_id": r["request_id"], "line_id": r["line_id"], "meter": r["meter"], "unit": r["unit"],
            "quantity": _q(r.get("quantity")), "outcome": r["outcome"], "execution_id": r.get("execution_id"),
            "task_id": r.get("task_id"), "step_id": r.get("step_id"), "role_id": r.get("role_id"),
            "capability_id": r.get("capability_id"), "asset_sha256": r.get("asset_sha256"),
            "reservation_id": str(r["reservation_id"]) if r.get("reservation_id") else None,
            "source": r["source"], "occurred_at": _ts(r.get("occurred_at")), "record_sha256": r["record_sha256"],
            "provider_account_ref": r.get("provider_account_ref"),
            "created_at": _ts(r.get("created_at")), "duplicate": duplicate, "synthetic": bool(r["synthetic"])}


def usage_summary(view: dict[str, Any], decision: str | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    by_step = {s.get("step_id"): s.get("output") or {} for s in view.get("steps") or []}
    c = res.get("capture") or by_step.get("s1") or {}
    pr = res.get("pricing") or by_step.get("s2") or {}
    d = res.get("cost_dna") or by_step.get("s3") or {}
    al = res.get("allocation") or by_step.get("s4") or {}
    obj = (view.get("objective") or {}).get("usage_metering") or {}
    esc = []
    for e in res.get("escalations") or []:
        det = e.get("detail") or {}
        esc.append({"escalation_key": e["escalation_key"], "kind": e["kind"], "owner_role": e["owner_role"],
                    "status": e["status"], "provider_id": det.get("provider_id"), "currency": det.get("currency"),
                    "invoiced": det.get("invoiced"), "metered": det.get("metered"),
                    "discrepancy_kind": det.get("kind"), "auto_resolved": False})
    problems = [str(x) for x in (list(c.get("problems") or []) + list(pr.get("problems") or [])
                                 + list(d.get("problems") or []) + list(al.get("problems") or []))]
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "approval_decision": decision, "failure_code": fail.get("code") or fail.get("failure_class"),
            "failure_message": fail.get("message"), "period_start": obj.get("period_start"),
            "period_end": obj.get("period_end"),
            "unique_lines": len(c["lines"]) if "lines" in c else None,
            "duplicates_ignored": len(c["duplicates"]) if "duplicates" in c else None,
            "conflicts": len(c["conflicts"]) if "conflicts" in c else None,
            "failed_lines": len(c["failed_line_ids"]) if "failed_line_ids" in c else None,
            "incomplete_lines": len(c["incomplete_line_ids"]) if "incomplete_line_ids" in c else None,
            "unknown_lines": len(pr["unknown_line_ids"]) if "unknown_line_ids" in pr else None,
            "total_inr": d.get("total_inr"), "known_total_inr": d.get("known_total_inr"),
            "client_credits_used_microcredits": sum(u["microcredits"] for u in used) if (used := res.get("client_credits_used")) else None,
            "cost_dna_reconciled": (d.get("decision") == "RECONCILED") if d else None,
            "allocation_decision": al.get("decision"), "allocation_balanced": al.get("balanced"),
            "allocation_basis_from": al.get("basis_from"), "allocation_basis_measured_at": al.get("basis_measured_at"),
            "shares": [{"brand_id": s["brand_id"], "share_inr": s["share_inr"], "weight": s["weight"]}
                       for s in al.get("shares") or []],
            "others_redacted": al.get("others_redacted"), "escalations": esc, "problems": problems,
            "created_at": view.get("created_at"), "spend_committed": False, "published": False, "synthetic": True}


def build_usage_router(svc: SandboxService) -> APIRouter:
    out = APIRouter()
    out.include_router(_usage_router(svc, out))
    return out


def _usage_router(svc: SandboxService, platform: APIRouter) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/usage", dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

    def corr(request: Request) -> str:
        return getattr(request.state, "correlation_id", "missing-correlation-id")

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

    def writer(p: Principal) -> None:
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "usage metering writes need the publisher or brand_editor role")

    def key_of(request: Request) -> str:
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        return key

    def audit_it(conn: Any, p: Principal, event_type: str, key: str, status: EventStatus, detail: dict,
                 request: Request) -> None:
        s = p.scope
        env = audit.audit_envelope(tenant_id=s.tenant_id, brand_id=s.brand_id, property_id=s.property_id,
                                   actor_id=p.actor_id, event_type=event_type, task_id=detail.get("task_id") or "n/a",
                                   correlation_id=corr(request), idempotency_key=key,
                                   payload_ref=f"usage:{detail.get('ref', key)}", status=status)
        audit.append(conn, svc.settings.audit_hmac_key, svc.settings.audit_key_id, env, detail)

    def decisions(tenant: str, brand: str, ids: list[Any]) -> dict[str, str]:
        if not ids:
            return {}
        with svc.db.scoped(tenant, brand) as conn:
            return {str(a): d for a, d in conn.execute(
                text("SELECT approval_id, decision FROM approvals WHERE approval_id = ANY(:ids)"), {"ids": ids}).all()}

    @r.get("/controls", response_model=m.UsageControlsOut)  # Batch 5 lane D: typed
    def controls(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        return {"outcomes": list(um.OUTCOMES), "sources": list(um.SOURCES), "rate_sources": list(um.RATE_SOURCES),
                "target_currency": um.TARGET_CURRENCY, "unknown": um.UNKNOWN, "real_spend_cap_microcredits": 0,
                "billing_owner_role": BILLING_OWNER, "gates": list(W29_GATES), "exceptions": W29_EXCEPTIONS,
                "note": NOTE, "synthetic": True}

    # ---- usage records ---------------------------------------------------------------------------
    @r.post("/records", status_code=201, response_model=m.UsageRecordOut)
    def create_record(body: m.UsageRecordCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        writer(p)
        key = key_of(request)
        t = p.scope.tenant_id
        if body.brand_id is None and p.scope.brand_id is not None:
            b: str | None = p.scope.brand_id  # a brand principal records for its own brand
        elif body.brand_id is None:
            b = None  # tenant-level shared usage (tenant-wide principal only)
        else:
            b = brand_of(p, body.brand_id)
        if not (body.execution_id or body.task_id):
            raise SandboxError(422, "TRACE_REQUIRED", "a usage line must trace to an execution_id or a task_id")
        if body.source != "RECORDED_EXPORT" and not body.synthetic:
            raise SandboxError(422, "SYNTHETIC_REQUIRED", "mock-gateway and synthetic usage is always synthetic")
        account = body.provider_account_ref or (MockProvider.account_ref if body.source == "MOCK_GATEWAY" else None)
        line = {**body.model_dump(), "tenant_id": t, "brand_id": b, "provider_account_ref": account}
        rid = um.usage_record_id(t, body.provider_id, body.request_id, body.line_id)
        line["usage_record_id"] = rid
        sha = um.record_sha256(line)
        ok, why = um.spend_cap_decision(body.synthetic, body.quantity)
        with svc.db.scoped(t, b) as conn:
            if not ok:
                audit_it(conn, p, "usage.record.denied", key, EventStatus.rejected,
                         {"ref": rid, "reason": why, "provider_id": body.provider_id}, request)
        if not ok:
            raise SandboxError(409, "REAL_SPEND_DENIED", why)
        with svc.db.scoped(t, b) as conn:
            if body.reservation_id:
                res = conn.execute(text("SELECT provider_id, synthetic FROM spend_reservations WHERE tenant_id=:t"
                                        " AND reservation_id=CAST(:r AS uuid)"),
                                   {"t": t, "r": body.reservation_id}).first()
                if res is None or res[0] != body.provider_id or bool(res[1]) != body.synthetic:
                    raise SandboxError(422, "RESERVATION_MISMATCH",
                                       "reservation_id must name a spend reservation of this tenant, provider and "
                                       "synthetic flag")
            ins = conn.execute(text(
                "INSERT INTO usage_records (usage_record_id, tenant_id, brand_id, property_id, provider_id, request_id,"
                " line_id, meter, unit, quantity, outcome, execution_id, task_id, step_id, role_id, capability_id,"
                " asset_sha256, reservation_id, source, synthetic, occurred_at, record_sha256, recorded_by,"
                " provider_account_ref)"
                " VALUES (:id, :t, :b, :pr, :prov, :req, :line, :meter, :unit, CAST(:q AS numeric), :out, :e, :task,"
                " :step, :role, :cap, :asset, CAST(:res AS uuid), :src, :syn, CAST(:occ AS timestamptz), :sha, :by, :acc)"
                " ON CONFLICT (tenant_id, provider_id, request_id, line_id) DO NOTHING RETURNING usage_record_id"),
                {"id": rid, "t": t, "b": b, "pr": p.scope.property_id, "prov": body.provider_id,
                 "req": body.request_id, "line": body.line_id, "meter": body.meter, "unit": body.unit,
                 "q": body.quantity, "out": body.outcome, "e": body.execution_id, "task": body.task_id,
                 "step": body.step_id, "role": body.role_id, "cap": body.capability_id, "asset": body.asset_sha256,
                 "res": body.reservation_id, "src": body.source, "syn": body.synthetic, "occ": body.occurred_at,
                 "sha": sha, "by": p.actor_id, "acc": account}).first()
            row = dict(conn.execute(text("SELECT * FROM usage_records WHERE tenant_id=:t AND provider_id=:p AND"
                                         " request_id=:r AND line_id=:l"),
                                    {"t": t, "p": body.provider_id, "r": body.request_id, "l": body.line_id})
                       .mappings().one())
            if ins is None and row["record_sha256"] != sha:
                raise SandboxError(409, "USAGE_CONFLICT", "this request+meter line is already recorded with a "
                                   "different body (append-only; record a correction as a new line)")
            audit_it(conn, p, "usage.record.duplicate" if ins is None else "usage.record.created", key,
                     EventStatus.accepted, {"ref": rid, "record_sha256": sha, "synthetic": body.synthetic,
                                            "task_id": body.task_id}, request)
        return JSONResponse(status_code=200 if ins is None else 201, content=record_out(row, ins is None))

    @r.get("/records", response_model=m.UsageRecordList)
    def list_records(brand_id: str | None = None, include_shared: bool = True, limit: int = 100,
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            rows = [dict(x) for x in conn.execute(text(
                "SELECT * FROM usage_records WHERE tenant_id=:t AND (brand_id=:b OR (:s AND brand_id IS NULL))"
                " AND source <> 'PROVIDER_GATEWAY'"  # Mission 45: what we really order is for the platform administrator only
                " ORDER BY occurred_at DESC, usage_record_id LIMIT :n"),
                {"t": p.scope.tenant_id, "b": b, "s": include_shared, "n": max(1, min(limit, 500))}).mappings()]
        return {"items": [record_out(x) for x in rows], "next_cursor": None, "synthetic": True}

    # ---- rate cards / FX / invoices ---------------------------------------------------------------
    def examples_only(synthetic: bool, what: str) -> None:
        """Mission 45 (T30): one person of a client's team enters examples here; a real rate needs two administrators."""
        if not synthetic:
            raise SandboxError(409, "SECOND_PERSON_NEEDED", f"a real {what} is entered by a platform administrator under Supplier rates and"
                               " counts after another one approved it; here only examples can be entered")

    def rate_out(x: dict[str, Any], duplicate: bool = False) -> dict[str, Any]:
        return {"rate_card_id": x["rate_card_id"], "provider_id": x["provider_id"], "meter": x["meter"],
                "unit": x["unit"], "version": int(x["version"]), "rate_per_unit": str(um.dec(x["rate_per_unit"])),
                "currency": x["currency"], "effective_from": _ts(x["effective_from"]), "source": x["source"],
                "source_ref": x["source_ref"], "duplicate": duplicate, "synthetic": bool(x["synthetic"])}

    @r.post("/rate-cards", status_code=201, response_model=m.UsageRateCardOut)
    def create_rate(body: m.UsageRateCardCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        writer(p)
        key = key_of(request)
        if body.source == "SYNTHETIC" and not body.synthetic:
            raise SandboxError(422, "SYNTHETIC_REQUIRED", "a synthetic rate card is always synthetic")
        examples_only(body.synthetic, "rate of a supplier")
        t = p.scope.tenant_id
        with svc.db.scoped(t, p.scope.brand_id) as conn:
            ins = conn.execute(text(
                "INSERT INTO usage_rate_cards (rate_card_id, tenant_id, provider_id, meter, unit, version, rate_per_unit,"
                " currency, effective_from, source, source_ref, synthetic, recorded_by) VALUES (:id, :t, :p, :m, :u, :v,"
                " CAST(:r AS numeric), :c, CAST(:f AS timestamptz), :s, :sr, :syn, :by)"
                " ON CONFLICT DO NOTHING RETURNING version"),
                {"id": body.rate_card_id, "t": t, "p": body.provider_id, "m": body.meter, "u": body.unit,
                 "v": body.version, "r": body.rate_per_unit, "c": body.currency, "f": body.effective_from,
                 "s": body.source, "sr": body.source_ref, "syn": body.synthetic, "by": p.actor_id}).first()
            row = conn.execute(text("SELECT * FROM usage_rate_cards WHERE tenant_id=:t AND provider_id=:p AND meter=:m"
                                    " AND version=:v"),
                               {"t": t, "p": body.provider_id, "m": body.meter, "v": body.version}).mappings().first()
            same = row is not None and (row["rate_card_id"], um.dec(row["rate_per_unit"]), row["currency"], row["unit"],
                                        _ts(row["effective_from"]), row["source_ref"]) == (
                body.rate_card_id, um.dec(body.rate_per_unit), body.currency, body.unit, body.effective_from,
                body.source_ref)
            if ins is None and not same:
                raise SandboxError(409, "RATE_VERSION_EXISTS", "this rate-card version exists with different content: "
                                   "a rate change is a new version (history is never rewritten)")
            audit_it(conn, p, "usage.rate_card.duplicate" if ins is None else "usage.rate_card.created", key,
                     EventStatus.accepted, {"ref": f"{body.rate_card_id}:v{body.version}", "source": body.source,
                                            "synthetic": body.synthetic}, request)
        return JSONResponse(status_code=200 if ins is None else 201, content=rate_out(dict(row), ins is None))

    @r.get("/rate-cards", response_model=m.UsageRateCardList)
    def list_rates(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        with svc.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            rows = [dict(x) for x in conn.execute(text(
                "SELECT * FROM usage_rate_cards WHERE tenant_id=:t ORDER BY provider_id, meter, version"),
                {"t": p.scope.tenant_id}).mappings()]
        return {"items": [rate_out(x) for x in rows], "synthetic": True}

    @r.post("/fx-records", status_code=201, response_model=m.UsageFxOut)
    def create_fx(body: m.UsageFxCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        writer(p)
        key = key_of(request)
        if body.source == "SYNTHETIC" and not body.synthetic:
            raise SandboxError(422, "SYNTHETIC_REQUIRED", "synthetic FX evidence is always synthetic")
        examples_only(body.synthetic, "exchange rate")
        if um.dec(body.rate) is None or um.dec(body.rate) <= 0:  # type: ignore[operator]
            raise SandboxError(422, "VALIDATION_FAILED", "FX rate must be > 0")
        t = p.scope.tenant_id
        fid = "fx-" + hashlib.sha256(json.dumps([t, body.from_currency, "INR", body.as_of]).encode()).hexdigest()[:24]
        with svc.db.scoped(t, p.scope.brand_id) as conn:
            ins = conn.execute(text(
                "INSERT INTO usage_fx_records (fx_id, tenant_id, from_currency, to_currency, rate, as_of, source,"
                " source_ref, synthetic, recorded_by) VALUES (:id, :t, :f, 'INR', CAST(:r AS numeric),"
                " CAST(:a AS timestamptz), :s, :sr, :syn, :by) ON CONFLICT DO NOTHING RETURNING fx_id"),
                {"id": fid, "t": t, "f": body.from_currency, "r": body.rate, "a": body.as_of, "s": body.source,
                 "sr": body.source_ref, "syn": body.synthetic, "by": p.actor_id}).first()
            row = dict(conn.execute(text("SELECT * FROM usage_fx_records WHERE fx_id=:id"), {"id": fid}).mappings().one())
            if ins is None and (um.dec(row["rate"]) != um.dec(body.rate) or row["source_ref"] != body.source_ref):
                raise SandboxError(409, "FX_RECORD_EXISTS", "FX evidence for this currency and time exists with a "
                                   "different value (append-only)")
            audit_it(conn, p, "usage.fx.duplicate" if ins is None else "usage.fx.created", key, EventStatus.accepted,
                     {"ref": fid, "synthetic": body.synthetic}, request)
        out = {"fx_id": fid, "from_currency": row["from_currency"], "to_currency": row["to_currency"],
               "rate": str(um.dec(row["rate"])), "as_of": _ts(row["as_of"]), "source": row["source"],
               "source_ref": row["source_ref"], "duplicate": ins is None, "synthetic": bool(row["synthetic"])}
        return JSONResponse(status_code=200 if ins is None else 201, content=out)

    @r.post("/invoices", status_code=201, response_model=m.UsageInvoiceEntryOut)
    def create_invoice(body: m.UsageInvoiceEntryCreate, request: Request,
                       authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        writer(p)
        key = key_of(request)
        if body.source == "SYNTHETIC" and not body.synthetic:
            raise SandboxError(422, "SYNTHETIC_REQUIRED", "a synthetic invoice entry is always synthetic")
        if body.period_end <= body.period_start:
            raise SandboxError(422, "VALIDATION_FAILED", "period_end must be after period_start")
        t = p.scope.tenant_id
        e = body.model_dump()
        sha = um.invoice_entry_sha256(e)
        eid = f"inv-{sha[:24]}"
        with svc.db.scoped(t, p.scope.brand_id) as conn:
            dup = conn.execute(text("SELECT * FROM usage_invoice_entries WHERE tenant_id=:t AND entry_sha256=:h"),
                               {"t": t, "h": sha}).mappings().first()
            if dup is None:
                ins = conn.execute(text(
                    "INSERT INTO usage_invoice_entries (entry_id, tenant_id, provider_id, invoice_id, line_id, revision,"
                    " meter, quantity, amount, currency, period_start, period_end, source, synthetic, entry_sha256,"
                    " recorded_by) VALUES (:id, :t, :p, :i, :l, :rv, :m, CAST(:q AS numeric), CAST(:a AS numeric), :c,"
                    " CAST(:ps AS timestamptz), CAST(:pe AS timestamptz), :s, :syn, :h, :by)"
                    " ON CONFLICT DO NOTHING RETURNING entry_id"),
                    {"id": eid, "t": t, "p": body.provider_id, "i": body.invoice_id, "l": body.line_id,
                     "rv": body.revision, "m": body.meter, "q": body.quantity, "a": body.amount, "c": body.currency,
                     "ps": body.period_start, "pe": body.period_end, "s": body.source, "syn": body.synthetic, "h": sha,
                     "by": p.actor_id}).first()
                if ins is None:
                    raise SandboxError(409, "INVOICE_REVISION_EXISTS", "this invoice line revision exists with "
                                       "different content: a correction is a higher revision (old entry retained)")
            row = dict(conn.execute(text("SELECT * FROM usage_invoice_entries WHERE tenant_id=:t AND entry_sha256=:h"),
                                    {"t": t, "h": sha}).mappings().one())
            audit_it(conn, p, "usage.invoice.duplicate" if dup is not None else "usage.invoice.recorded", key,
                     EventStatus.accepted, {"ref": row["entry_id"], "synthetic": body.synthetic}, request)
        out = {"entry_id": row["entry_id"], "provider_id": row["provider_id"], "invoice_id": row["invoice_id"],
               "line_id": row["line_id"], "revision": int(row["revision"]), "meter": row["meter"],
               "quantity": _q(row["quantity"]), "amount": _q(row["amount"]), "currency": row["currency"],
               "period_start": _ts(row["period_start"]), "period_end": _ts(row["period_end"]),
               "entry_sha256": row["entry_sha256"], "duplicate": dup is not None, "synthetic": bool(row["synthetic"])}
        return JSONResponse(status_code=200 if dup is not None else 201, content=out)

    # ---- W29 runs ---------------------------------------------------------------------------------
    def measured(p: Principal) -> dict[str, Any]:
        if p.scope.brand_id is not None or READING.get() is not None:
            raise SandboxError(403, "SCOPE_DENIED", "sharing by stored size needs a person of the whole client: it shows what every brand stores")
        return stored_size.measure(svc.db, p.scope.tenant_id)

    @r.get("/basis/stored-size", response_model=m.UsageStoredSizeOut)
    def stored_size_basis(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return measured(svc.principal(authorization))

    @r.get("/runs", response_model=m.UsageRunList)
    def runs(brand_id: str | None = None, limit: int = 50,
             authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        rows = svc.brain.store.list(p.scope.tenant_id, b, limit=max(1, min(limit, 100)), workflow_id="W29")
        dec = decisions(p.scope.tenant_id, b, [x["approval_id"] for x in rows if x.get("approval_id")])
        items = []
        for x in rows:
            v = for_reader(svc.brain.view(x, include_events=False), p)
            items.append(usage_summary(v, dec.get(v["approval_id"] or "")))
        return {"items": items, "next_cursor": None, "synthetic": True}

    @r.post("/runs", status_code=202, response_model=m.UsageRunResult)
    def create_run(body: m.UsageRunCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        writer(p)
        return start(p, brand_of(p, body.brand_id), body, request)

    @platform.post("/sandbox/v1/platform/usage/runs", status_code=202, response_model=m.UsageRunResult)
    def create_run_for_client(body: m.UsageRunForClient, request: Request, authorization: str | None = Header(default=None)):
        """Platform administrators only: count the use of one brand of a client. Another person approves it."""
        who = svc.principal(authorization)
        try:
            require_platform_admin(who)
            if body.tenant_id == operator_tenant():
                raise ClientError(404, "NOT_FOUND", "client or brand not found")
            return start(for_client(svc.db, who, body.tenant_id, body.brand_id), body.brand_id, body, request, by=who)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message) from e

    def start(p: Principal, b: str, body: m.UsageRunCreate, request: Request, by: Principal | None = None) -> JSONResponse:
        """``by``: the platform administrator who starts it for the client; they see the share of the named brand only."""
        key = key_of(request)
        sizes = None
        if body.basis_from == "stored_size":
            if body.allocation_basis:
                raise SandboxError(422, "VALIDATION_FAILED", "the server measures the stored size itself: send no weights with it")
            sizes = stored_size.measure(svc.db, p.scope.tenant_id) if by else measured(p)
        op = "usage_metering"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            basis = stored_size.weights(sizes) if sizes else body.model_dump()["allocation_basis"]
            if len(basis) > stored_size.MOST:
                raise SandboxError(422, "TOO_MANY_BRANDS", f"a cost can be shared between at most {stored_size.MOST} brands")
            params = UsageMeteringParams(**body.model_dump(exclude={"tenant_id", "brand_id", "allocation_basis"}), allocation_basis=basis,
                                         basis_measured_at=sizes["measured_at"] if sizes else None, tenant_wide=p.scope.brand_id is None)
            _, view = svc._brain_call(svc.brain.submit_usage_metering, p, b, params, key, corr(request))
            result = usage_summary(for_reader(view, p, costs=by is not None))
            if by is not None:
                store = ClientStore(svc.db, svc.settings)
                store.ensure_operator()
                with svc.db.scoped(p.scope.tenant_id, b) as conn:
                    store._audit_both(conn, by, p.scope.tenant_id, "usage.run.started_by_platform_administrator", {
                        "execution_id": result["execution_id"], "approval_id": result["approval_id"], "brand": b,
                        "basis_from": body.basis_from, "for_client": p.scope.tenant_id}, brand=b)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    return r


__all__ = ["build_usage_router", "usage_summary", "record_out"]
