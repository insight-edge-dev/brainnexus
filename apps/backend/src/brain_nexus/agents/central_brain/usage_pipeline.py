"""W29 universal usage metering and cost DNA: context facts, step inputs, finalizer, approval hook.

Context (prepare), read in the requester's tenant/brand scope (forced RLS) from the append-only usage tables of
migration 0008 (written by ``sandbox/usage_router`` and, for its own orders, by the provider gateway):

* ``usage_request``: the window, trace target and the explicit allocation basis.
* ``usage_lines``: ``usage_records`` of the brand plus tenant-level shared lines (``brand_id IS NULL``) whose
  ``occurred_at`` is inside the window.
* ``usage_reservations``: the ``spend_reservations`` rows the lines reference (provider, state, synthetic).
* ``usage_rates`` / ``usage_fx``: every supplied rate-card version and FX evidence record of the tenant.
* ``usage_invoices``: invoice entries of the line providers overlapping the window.
* ``tenant_brands``: the tenant's brand ids (an allocation basis may only name these).
* ``staging_usage`` (batch 6 lane A): the NON_BILLABLE staging-evaluation usage summary of the window
  (``connectors.staging_usage.summary``: reserved estimates, provider-reported tokens, settled/reconciled cost,
  variance, corrections, UNCERTAIN requests). Evidence only: never priced into INR, never billed, never allocated.

Finalize checks the capture -> pricing -> cost DNA -> allocation -> reconciliation hash chain, records each
invoice discrepancy as an OPEN escalation for the billing owner (``usage_escalations``; never resolved here) and
writes one PENDING approval (author = the requester). Nothing is reserved, paid, committed or published.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import usage_meter as um
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionPlan,
    ObjectiveRequest,
    Trust,
)
from brain_nexus.agents.central_brain.credit_ledger import BALANCE_COLS
from brain_nexus.core.access_scope import READING
from brain_nexus.core.client_read import is_reader
from brain_nexus.core.clients import sees_supplier_costs
from brain_nexus.core.commercial import second, wallet

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

MAX_LINES = 2000
LINE_COLS = ("usage_record_id, tenant_id, brand_id, property_id, provider_id, request_id, line_id, meter, unit,"
             " quantity, outcome, execution_id, task_id, step_id, role_id, capability_id, asset_sha256,"
             " reservation_id, source, synthetic, occurred_at, provider_account_ref, record_sha256")


def _now() -> str:
    from brain_nexus.core.contracts import format_utc, utc_now_ms

    return format_utc(utc_now_ms())


def _ts(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        from brain_nexus.core.contracts import format_utc

        return format_utc(v)
    return str(v)


def _plain(row: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k, v in row.items():
        if isinstance(v, datetime):
            out[k] = _ts(v)
        elif isinstance(v, uuid.UUID):
            out[k] = str(v)
        elif v is not None and type(v).__name__ == "Decimal":
            out[k] = str(v)
        else:
            out[k] = v
    return out


def _item(key: str, value: Any, source: str, trust: Trust = Trust.SYSTEM, ok: bool = True) -> ContextItem:
    return ContextItem(key=key, status=ContextStatus.AVAILABLE if ok else ContextStatus.MISSING, value=value,
                       source=source, trust=trust)


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


def request_fact(req: ObjectiveRequest) -> dict[str, Any]:
    u = req.usage_metering
    assert u is not None
    return {"trigger": u.trigger, "period_start": u.period_start, "period_end": u.period_end,
            "trace_execution_id": u.trace_execution_id, "trace_task_id": u.trace_task_id,
            "trace_asset_sha256": u.trace_asset_sha256, "tenant_wide": u.tenant_wide,
            "allocation_basis": [{"brand_id": w.brand_id, "weight": w.weight} for w in u.allocation_basis],
            "basis_from": u.basis_from, "basis_measured_at": u.basis_measured_at}


_SOURCE = {"PROVIDER_GATEWAY": "recorded by the platform when the work was ordered", "RECORDED_EXPORT": "entered by a person from an export of the supplier",
           "MOCK_GATEWAY": "recorded in practice, nothing was ordered", "SYNTHETIC": "made-up practice figures"}
CONFIRMS = "You confirm how the usage was measured and shared, not an amount. The amounts are visible to the platform only."


def measured(lines: Any) -> list[str]:
    """What was counted, by measure and source: everything a person needs to judge the measurement, and no price."""
    sums: dict[tuple[str, str, str], list[Decimal | None]] = {}
    for x in lines:
        sums.setdefault((str(x.get("meter")), str(x.get("unit")), str(x.get("source"))), []).append(um.dec(x.get("quantity")))
    out = []
    for (meter, unit, source), n in sorted(sums.items()):
        known = [q for q in n if q is not None]
        said = f"{sum(known, Decimal(0)):f} {unit}" if known else "no quantity known"
        gap = f", {len(n) - len(known)} of {len(n)} line(s) without a quantity" if known and len(known) < len(n) else ""
        out.append(f"{meter.replace('_', ' ')}: {said}{gap} ({_SOURCE.get(source, 'source not known')})")
    return out


def share_said(brand: str, basis: Any) -> str | None:
    """The part of the shared usage this brand carries, in percent. The parts of the other brands are not named: who decides for
    one brand does not see the others."""
    w = {str(b.get("brand_id")): um.dec(b.get("weight")) or Decimal(0) for b in basis or []}
    whole = sum(w.values(), Decimal(0))
    if brand not in w or whole <= 0:
        return None
    return (f"Brand {brand} carries {(100 * w[brand] / whole).quantize(Decimal('0.01')):f} % of what the brands of the client use together; "
            f"{len(w) - 1} other brand(s) carry the rest.")


# What a person reads of the priced steps who may not see what the suppliers cost: whether they are complete, never an amount.
_PRICED = ("pricing", "cost_dna", "allocation")
_SAID = ("decision", "problems", "unknown_line_ids", "balanced", "basis_from", "basis_measured_at", "others_redacted")
_ESCALATION = ("escalation_key", "kind", "owner_role", "status")


def without_costs(view: dict[str, Any]) -> dict[str, Any]:
    """The same W29 record without what the suppliers cost (Mission 46)."""
    def said(x: Any) -> Any:
        return x if not isinstance(x, dict) or "capture_sha256" in x else {k: x[k] for k in _SAID if k in x}  # the counted lines carry no price

    res = view.get("result")
    if isinstance(res, dict):
        res = {k: said(v) if k in _PRICED else v for k, v in res.items() if k not in ("invoice_reconciliation", "findings")}
        res["escalations"] = [{k: e[k] for k in _ESCALATION if k in e} for e in res.get("escalations") or []]
        res["payload"] = "\n".join(x for x in str(res.get("payload") or "").split("\n") if " INR" not in x)  # a record from before
    events = [{**e, "payload": {k: v for k, v in (e.get("payload") or {}).items() if k != "total_inr"}} for e in view.get("events") or []]
    steps = [{**{k: v for k, v in s.items() if k != "findings"}, "output": said(s.get("output"))} for s in view.get("steps") or []]
    return {**view, "result": res, "events": events, "steps": steps}


def _without_totals(v: Any) -> Any:
    """A W30 record without the balances of the wallet: the record keeps them, only this reader is not told."""
    if isinstance(v, dict):
        return {k: None if k in BALANCE_COLS or k in ("reconciliation", "reconciliation_after", "reconciliation_state") else _without_totals(x)
                for k, x in v.items()}
    return [_without_totals(x) for x in v] if isinstance(v, (list, tuple)) else v


def for_reader(view: dict[str, Any], p: Any, *, costs: bool = False) -> dict[str, Any]:
    """A W29 record as this person may read it: what the other brands weigh and carry is only for a person of the whole client
    (Mission 45), what the suppliers cost only for those who may see it: ``sees_supplier_costs``, and the platform administrator
    who reads a page of the client or has just started the run (``costs``). A W30 record: a person of
    chosen brands is not told what the whole client has (like ``/my-plan``)."""
    if view.get("spec_workflow_id") == "W30" and p.brands is not None:
        return _without_totals(view)
    if view.get("spec_workflow_id") == "W29" and not (costs or sees_supplier_costs(p) or is_reader(p)):
        view = without_costs(view)
    brand = p.scope.brand_id or (view.get("brand_id") if READING.get() is not None else None)
    if brand is None or view.get("spec_workflow_id") != "W29":
        return view

    def walk(v: Any) -> Any:
        if isinstance(v, dict):
            out = {k: walk(x) for k, x in v.items()}
            if "others_redacted" in v and v.get("shares") != out.get("shares"):
                out["others_redacted"] = True
            return out
        if isinstance(v, (list, tuple)):
            return [walk(x) for x in v if not (isinstance(x, dict) and "weight" in x and x.get("brand_id") not in (None, brand))]
        return v

    return walk(view)


def usage_context(brain: CentralBrain, p: Any, req: ObjectiveRequest) -> tuple[ContextItem, ...]:
    tenant, brand = p.scope.tenant_id, req.brand_id
    fact = request_fact(req)
    with brain.db.scoped(tenant, brand) as conn:
        lines = [_plain(dict(r)) for r in conn.execute(text(
            f"SELECT {LINE_COLS} FROM usage_records WHERE tenant_id=:t AND (brand_id=:b OR brand_id IS NULL)"
            " AND occurred_at >= CAST(:s AS timestamptz) AND occurred_at < CAST(:e AS timestamptz)"
            " AND NOT EXISTS (SELECT 1 FROM usage_records n WHERE n.replaces = usage_records.usage_record_id)"
            " ORDER BY occurred_at, usage_record_id LIMIT :n"),
            {"t": tenant, "b": brand, "s": fact["period_start"], "e": fact["period_end"], "n": MAX_LINES}).mappings()]
        rids = sorted({ln["reservation_id"] for ln in lines if ln.get("reservation_id")})
        res = {str(r["reservation_id"]): {"provider_id": r["provider_id"], "state": r["state"],
                                          "synthetic": bool(r["synthetic"])}
               for r in conn.execute(text(
                   "SELECT reservation_id, provider_id, state, synthetic FROM spend_reservations"
                   " WHERE tenant_id=:t AND reservation_id = ANY(CAST(:ids AS uuid[]))"),
                   {"t": tenant, "ids": rids}).mappings()} if rids else {}
        providers = sorted({ln["provider_id"] for ln in lines})
        # Mission 45 (T30): an example rate prices examples; a real one counts only after a second person approved it
        rates = [_plain(dict(r)) for r in conn.execute(text(
            "SELECT e.rate_card_id, e.provider_id, e.meter, e.unit, e.version, e.rate_per_unit, e.currency, e.effective_from, e.source,"
            f" e.source_ref, e.synthetic FROM usage_rate_cards e WHERE e.tenant_id=:t AND (e.synthetic OR {second.approved('SUPPLIER_RATE')})"
            " ORDER BY e.provider_id, e.meter, e.version"), {"t": tenant}).mappings()]
        fx = [_plain(dict(r)) for r in conn.execute(text(
            "SELECT e.fx_id, e.from_currency, e.to_currency, e.rate, e.as_of, e.source, e.source_ref, e.synthetic FROM usage_fx_records e"
            f" WHERE e.tenant_id=:t AND (e.synthetic OR {second.approved('EXCHANGE_RATE')}) ORDER BY e.as_of"), {"t": tenant}).mappings()]
        invoices = [_plain(dict(r)) for r in conn.execute(text(
            "SELECT entry_id, provider_id, invoice_id, line_id, revision, meter, quantity, amount, currency,"
            " period_start, period_end, source, synthetic, entry_sha256 FROM usage_invoice_entries"
            " WHERE tenant_id=:t AND provider_id = ANY(:p) AND period_start < CAST(:e AS timestamptz)"
            " AND period_end > CAST(:s AS timestamptz) ORDER BY created_at, entry_id"),
            {"t": tenant, "p": providers, "s": fact["period_start"], "e": fact["period_end"]}).mappings()] \
            if providers else []
        brands = [r[0] for r in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t ORDER BY brand_id"),
                                             {"t": tenant}).all()]
        staging = _staging_summary(conn, tenant, brand, fact["period_start"], fact["period_end"])
    return (
        _item("usage_request", fact, "request:usage_metering"),
        _item("as_of", {"utc": _now()}, "system:clock"),
        _item("usage_lines", lines, "db:usage_records (append-only, RLS)"),
        _item("usage_reservations", res, "db:spend_reservations (read-only)"),
        _item("usage_rates", rates, "db:usage_rate_cards (supplied versions, append-only)"),
        _item("usage_fx", fx, "db:usage_fx_records (supplied evidence, append-only)"),
        _item("usage_invoices", invoices, "db:usage_invoice_entries (append-only)"),
        _item("tenant_brands", brands, "db:brands"),
        _item("staging_usage", staging, "db:staging_usage_records (append-only, RLS, NON_BILLABLE)"),
    )


# Batch 6 lane A: staging-evaluation usage (non-billing) read model -----------------------------------------
def _staging_summary(conn: Any, tenant: str, brand: str | None, start: Any, end: Any) -> dict[str, Any]:
    from brain_nexus.connectors import staging_usage

    return staging_usage.summary(conn, tenant, brand, str(start), str(end))


# ---- step inputs (by step index: A38 owns steps 1, 2 and 4) --------------------------------------------
def w29_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
               execution_id: str = "") -> dict[str, Any]:
    req = dict(_val(ctx, "usage_request", {}))
    scope = {"tenant_id": ctx.scope.tenant_id, "brand_id": ctx.scope.brand_id or "",
             "property_id": ctx.scope.property_id}
    by_index = {s.workflow_step_index: prior.get(s.step_id) or None for s in plan.steps}
    cap, pr, dna, alloc = (by_index.get(i) for i in (1, 2, 3, 4))
    idx = step.workflow_step_index
    if idx == 1:
        return {"scope": scope, "execution_id": execution_id, "as_of": _val(ctx, "as_of", {}).get("utc", ""),
                "window": {"period_start": req.get("period_start"), "period_end": req.get("period_end")},
                "lines": list(_val(ctx, "usage_lines", []) or []),
                "reservations": dict(_val(ctx, "usage_reservations", {}) or {})}
    if idx == 2:
        return {"capture": cap, "rates": list(_val(ctx, "usage_rates", []) or []),
                "fx_records": list(_val(ctx, "usage_fx", []) or [])}
    if idx == 3:
        return {"capture": cap, "pricing": pr,
                "target": {"execution_id": req.get("trace_execution_id"), "task_id": req.get("trace_task_id"),
                           "asset_sha256": req.get("trace_asset_sha256")}}
    if idx == 4:
        return {"scope": scope, "tenant_wide": bool(req.get("tenant_wide")),
                "tenant_brands": list(_val(ctx, "tenant_brands", []) or []),
                "basis": list(req.get("allocation_basis") or []), "basis_from": req.get("basis_from") or "supplied",
                "basis_measured_at": req.get("basis_measured_at"), "capture": cap, "pricing": pr, "dna": dna}
    if idx == 5:
        proposers = tuple(s.role_id for s in plan.steps if s.workflow_step_index in (1, 2, 3, 4))
        return {"scope": scope, "execution_id": execution_id, "reviewer_role": step.role_id,
                "proposer_roles": proposers, "entries": list(_val(ctx, "usage_invoices", []) or []),
                "capture": cap, "pricing": pr, "dna": dna, "allocation": alloc}
    raise KeyError((step.role_id, step.capability_id))


# ---- finalize ---------------------------------------------------------------------------------------
def chain_ok(by_index: dict[int, dict[str, Any]]) -> bool:
    c, pr, d, al, rv = (by_index.get(i) or {} for i in (1, 2, 3, 4, 5))
    h = rv.get("hashes") or {}
    return bool(rv.get("report_sha256")) and rv.get("decision") == "HOLD_FOR_HUMAN_APPROVAL" and (
        h.get("capture") == c.get("capture_sha256") == (pr.get("hashes") or {}).get("capture")
        == (d.get("hashes") or {}).get("capture") == (al.get("hashes") or {}).get("capture")
        and h.get("pricing") == pr.get("pricing_sha256") == (d.get("hashes") or {}).get("pricing")
        == (al.get("hashes") or {}).get("pricing")
        and h.get("dna") == d.get("dna_sha256") == (al.get("hashes") or {}).get("dna")
        and h.get("allocation") == al.get("allocation_sha256")) and bool(c.get("capture_sha256"))


def finalize_w29(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    eid, tenant, brand = str(row["execution_id"]), row["tenant_id"], row["brand_id"]
    by_index = {s.workflow_step_index: outputs.get(s.step_id) or {} for s in plan.steps}
    if not chain_ok(by_index):
        return "HELD", {"failure": {"failure_class": "OUTPUT_INVALID", "message": "final validation failed: "
                                    "capture/pricing/cost DNA/allocation/reconciliation hash chain mismatch"}}, {}
    c, pr, d, al, rv = (by_index[i] for i in (1, 2, 3, 4, 5))
    rec = rv["reconciliation"]
    window = c["trace"]["window"]
    with brain.db.scoped(tenant) as conn:  # what the client itself pays with; a supplier's price is never in it
        used = wallet.used_by(conn, tenant, brand, window.get("period_start"), window.get("period_end"))
    share = share_said(brand, (((row.get("objective") or {}).get("usage_metering")) or {}).get("allocation_basis")) if al["decision"] == "ALLOCATED" else None
    lines = [CONFIRMS,
             f"Period: {window.get('period_start') or 'from the start'} to {window.get('period_end') or 'now'}.",
             f"Usage metering for brand {brand}: {len(c['lines'])} unique request line(s), "
             f"{len(c['duplicates'])} duplicate(s) ignored, {len(c['failed_line_ids'])} failed and "
             f"{len(c['incomplete_line_ids'])} incomplete line(s) metered.",
             *(f"Counted: {x}." for x in measured(c["lines"])),
             f"Pricing: {len(pr['rate_versions_used'])} rate-card version(s) used; "
             f"{len(pr['unknown_line_ids'])} line(s) UNKNOWN (missing quantity, rate or FX evidence).",
             "Cost DNA: reconciled to unique lines.",
             f"Shared allocation: {al['decision']}.",
             *([share] if share else []),
             *([f"Shared by the stored size of each brand, measured {al['basis_measured_at']}."] if al.get("basis_from") == "stored_size" else []),
             f"Invoice reconciliation: {len(rec.get('duplicates_ignored') or [])} duplicate entr(y/ies) ignored, "
             f"{len(rec.get('superseded_retained') or [])} superseded entr(y/ies) retained, "
             f"{len(rv['escalations'])} discrepancy escalation(s) to the billing owner, who closes them; this decision does not.",
             *([f"Credits of the client used by this brand: {sum(u['microcredits'] for u in used) / wallet.MICRO:g} ("
                + ", ".join(f"{u['work']}: {u['microcredits'] / wallet.MICRO:g}" for u in used) + ")."] if used else []),
             "Approve to accept this evidence record; reject to discard it. Nothing was reserved, paid, committed or "
             "resolved automatically."]
    payload = "\n".join(lines)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{psha}")
    with brain.db.scoped(tenant, brand) as conn:
        for e in rv["escalations"]:
            conn.execute(text(
                "INSERT INTO usage_escalations (escalation_id, tenant_id, brand_id, execution_id, escalation_key, kind,"
                " owner_role, status, detail, synthetic) VALUES (:i, :t, :b, CAST(:e AS uuid), :k, :kind, :o, 'OPEN',"
                " CAST(:d AS jsonb), true) ON CONFLICT (tenant_id, execution_id, escalation_key) DO NOTHING"),
                {"i": f"uesc-{e['escalation_key']}", "t": tenant, "b": brand, "e": eid, "k": e["escalation_key"],
                 "kind": e["kind"], "o": e["owner_role"], "d": json.dumps(e["detail"])})
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, :r, :l, 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"],
             "s": f"brain:{eid}:Usage metering {c['trace']['window'].get('period_start')}"[:500], "h": psha,
             "au": row["actor_id"], "r": "standard", "l": "sandbox_review"})
    result = {"kind": "usage_metering", "title": f"Usage and cost DNA {eid[:8]}", "payload": payload,
              "payload_sha256": psha, "window": c["trace"]["window"], "capture": c, "pricing": pr, "cost_dna": d,
              "allocation": al, "invoice_reconciliation": rv, "escalations": list(rv["escalations"]), "client_credits_used": used,
              "approval_level": "sandbox_review", "approver_role": plan.approval.approver_role,
              "independent_approval_required": True, "findings": list(rv.get("findings") or []), "claims": [],
              "spend_committed": False, "applied": False, "published": False, "synthetic": True}
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "unique_lines": len(c["lines"]),
        "escalations": len(rv["escalations"])}


def on_usage_decision(row: dict[str, Any], actor: str, decision: str) -> dict[str, Any]:
    """Recorded on the execution. An approval accepts the evidence; escalations stay OPEN for the billing owner."""
    res = row["result"]
    return {"approved": decision == "GO", "approver_id": actor,
            "open_escalations": len(res.get("escalations") or []), "spend_committed": False, "applied": False}


__all__ = ["usage_context", "w29_inputs", "finalize_w29", "measured", "share_said", "on_usage_decision", "request_fact", "chain_ok"]
