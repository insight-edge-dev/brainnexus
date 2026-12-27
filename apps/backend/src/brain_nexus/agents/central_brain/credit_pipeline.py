"""W30 NEXUS credit ledger and pricing engine: context facts, step inputs, finalizer, approval hook.

A client with credits of its own (Mission 45): the context holds ``credit_client`` (its wallet, the approved price, its open holds), the run
writes that wallet (``credit_client.write``) and a second person decides about what a person said (``credit_client.decided``). Everything
below is about the other case: TEST CREDITS. Context (prepare), read in the requester's tenant/brand scope (forced RLS):

* ``credit_request``: the request (price changes, synthetic operations; the note sanitized, untrusted data).
* ``credit_wallet`` / ``credit_reservations``: the brand's synthetic wallet balance row and reservations.
* ``credit_price_book``: every price-book version with its run's approval decision (supplier cost included: the
  run is internal; the client view is redacted in step 4 and by the router).
* ``credit_reconciliation``: entries vs balance row (reported, never fixed).

Finalize checks the price book -> wallet -> settlement -> review hash chain, re-checks that every price change is
still prospective, then in ONE transaction writes one PENDING approval (author = the requester), appends the
proposed price-book versions (never activated: an entry prices nothing until a named human approves the run) and
applies the planned synthetic operations through ``credit_ledger`` (the database enforces every ledger rule and
the actual outcome is recorded). Nothing is billed, collected, invoiced or bought.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import credit_client as cc
from brain_nexus.agents.central_brain import credit_ledger as cl
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionPlan,
    ObjectiveRequest,
    Trust,
)
from brain_nexus.agents.central_brain.intent import sanitize

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain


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


def _item(key: str, value: Any, source: str, trust: Trust = Trust.SYSTEM) -> ContextItem:
    return ContextItem(key=key, status=ContextStatus.AVAILABLE, value=value, source=source, trust=trust)


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


# ---- context ----------------------------------------------------------------------------------------------
def request_fact(req: ObjectiveRequest) -> dict[str, Any]:
    c = req.credit_ledger
    assert c is not None
    note, notes = sanitize(c.note) if c.note else (None, [])
    return {"trigger": c.trigger, "price_changes": [p.model_dump(mode="json") for p in c.price_changes],
            "operations": [o.model_dump(mode="json") for o in c.operations],
            "note": (note or None) and note[:500], "note_notes": notes}


def wallet_fact(w: dict[str, Any] | None) -> dict[str, Any] | None:
    if w is None:
        return None
    return {**{k: int(w[k]) for k in cl.BALANCE_COLS}, "wallet_id": str(w["wallet_id"]), "synthetic": bool(w["synthetic"])}


def reservation_fact(r: dict[str, Any]) -> dict[str, Any]:
    return {"reservation_id": str(r["reservation_id"]), "idempotency_key": r["idempotency_key"],
            "amount_microcredits": int(r["amount_microcredits"]), "state": r["state"],
            "settled_microcredits": r["settled_microcredits"], "release_reason": r["release_reason"],
            "spend_reservation_id": str(r["spend_reservation_id"]) if r.get("spend_reservation_id") else None,
            "usage_record_id": r.get("usage_record_id"), "created_at": _ts(r.get("created_at")),
            "closed_at": _ts(r.get("closed_at")), "synthetic": bool(r["synthetic"])}


def book_fact(b: dict[str, Any]) -> dict[str, Any]:
    return {"entry_id": str(b["entry_id"]), "unit_key": b["unit_key"], "version": int(b["version"]),
            "rate_status": b["rate_status"], "rate_microcredits": b["rate_microcredits"],
            "supplier_cost_microcredits": b["supplier_cost_microcredits"], "effective_from": _ts(b["effective_from"]),
            "approval_decision": b.get("approval_decision"), "synthetic": bool(b["synthetic"])}


def credit_context(brain: CentralBrain, p: Any, req: ObjectiveRequest) -> tuple[ContextItem, ...]:
    tenant, brand = p.scope.tenant_id, req.brand_id
    assert req.credit_ledger is not None and brand is not None
    snap = cc.snapshot(brain.db, tenant, brand, [k for o in req.credit_ledger.operations for k in (o.op_key, o.reservation_op_key) if k])
    if snap is not None:
        return (_item("credit_request", request_fact(req), "request:credit_ledger (note is data)", Trust.UNTRUSTED),
                _item("as_of", {"utc": _now()}, "system:clock"),
                _item("credit_reconciliation", snap.pop("reconciliation"), "db:credit_ledger_entries vs credit_wallets of the client (report only)"),
                _item("credit_client", snap, "db:credit_wallets, credit_reservations of the client; approved credit price; records of its work"))
    with brain.db.scoped(tenant, brand) as conn:
        w = cl.get_wallet(conn, tenant, brand)
        res = cl.reservations(conn, tenant, brand)
        book = cl.price_book(conn, tenant, brand)
        rec = cl.reconciliation(conn, tenant, brand)
    return (
        _item("credit_request", request_fact(req), "request:credit_ledger (note is data)", Trust.UNTRUSTED),
        _item("as_of", {"utc": _now()}, "system:clock"),
        _item("credit_wallet", wallet_fact(w), "db:credit_wallets (brand-scoped, RLS; synthetic)"),
        _item("credit_reservations", [reservation_fact(r) for r in res], "db:credit_reservations (RLS)"),
        _item("credit_price_book", [book_fact(b) for b in book], "db:credit_price_book+approvals (RLS)"),
        _item("credit_reconciliation", rec, "db:credit_ledger_entries vs credit_wallets (report only)"),
    )


# ---- step inputs (by step index: A45 owns steps 2 and 3) ---------------------------------------------------
def w30_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
               execution_id: str = "") -> dict[str, Any]:
    req = dict(_val(ctx, "credit_request", {}))
    scope = {"tenant_id": ctx.scope.tenant_id, "brand_id": ctx.scope.brand_id or "",
             "property_id": ctx.scope.property_id}
    by_index = {s.workflow_step_index: prior.get(s.step_id) or {} for s in plan.steps}
    res = [{k: r[k] for k in ("idempotency_key", "amount_microcredits", "state")}
           for r in _val(ctx, "credit_reservations", []) or []]
    ops = list(req.get("operations") or [])
    client = _val(ctx, "credit_client")
    idx = step.workflow_step_index
    if idx == 1:
        book = [{k: b[k] for k in ("entry_id", "unit_key", "version", "rate_status", "rate_microcredits",
                                   "supplier_cost_microcredits", "effective_from", "approval_decision", "synthetic")}
                for b in _val(ctx, "credit_price_book", []) or []]
        return {"scope": scope, "as_of": _val(ctx, "as_of", {}).get("utc", ""), "trigger": req.get("trigger", ""),
                "price_changes": list(req.get("price_changes") or []), "book": book, "client": client}
    if idx == 2:
        w = _val(ctx, "credit_wallet")
        return {"scope": scope, "wallet": {k: w[k] for k in (*cl.BALANCE_COLS, "synthetic")} if w else None,
                "reservations": res, "operations": ops, "client": client,
                "price_book_sha256": (by_index.get(1) or {}).get("price_book_sha256", "")}
    if idx == 3:
        w2 = by_index.get(2) or {}
        return {"scope": scope, "reservations": res, "planned": list(w2.get("planned") or []), "operations": ops,
                "projected": dict(w2.get("projected") or {}), "client": client, "wallet_sha256": w2.get("wallet_sha256", "")}
    if idx == 4:
        proposers = tuple(s.role_id for s in plan.steps if s.workflow_step_index in (1, 2, 3))
        return {"scope": scope, "reviewer_role": step.role_id, "proposer_roles": proposers,
                "price_book": by_index.get(1), "wallet": by_index.get(2), "settlement": by_index.get(3),
                "reconciliation": _val(ctx, "credit_reconciliation", {"state": "UNKNOWN"})}
    raise KeyError((step.role_id, step.capability_id))


# ---- finalize ---------------------------------------------------------------------------------------------
def _fail(message: str, cls: str = "OUTPUT_INVALID") -> tuple[str, dict[str, Any], dict[str, Any]]:
    return "HELD", {"failure": {"failure_class": cls, "message": message}}, {}


def chain_ok(by_index: dict[int, dict[str, Any]]) -> bool:
    pb, w, s, rv = (by_index.get(i) or {} for i in (1, 2, 3, 4))
    h = rv.get("hashes") or {}
    return bool(rv.get("review_sha256")) and (
        pb.get("decision") in ("PROPOSED", "NO_CHANGE") and pb.get("activated") is False
        and h.get("price_book") == pb.get("price_book_sha256") == (w.get("hashes") or {}).get("price_book")
        and h.get("wallet") == w.get("wallet_sha256") == (s.get("hashes") or {}).get("wallet")
        and h.get("settlement") == s.get("settlement_sha256")
        and rv.get("decision") == "HOLD_FOR_HUMAN_APPROVAL" and rv.get("activated") is False)


def apply_operations(conn: Any, tenant: str, brand: str, actor: str, eid: str, w: dict[str, Any],
                     s: dict[str, Any]) -> list[dict[str, Any]]:
    """Apply the planned synthetic operations; the DB decides (a plan never overrides the ledger)."""
    out: list[dict[str, Any]] = []
    for p in w.get("planned") or []:
        if p["expected"] not in ("GRANTED", "RESERVED", "DUPLICATE"):
            out.append({"op": p["op"], "op_key": p["op_key"], "decision": p["expected"], "applied": False,
                        "reason": p["reason"]})
            continue
        amt = int(p["amount_microcredits"])
        if p["op"] == "grant":
            r = cl.grant(conn, tenant, brand, amt, p["idempotency_key"], actor, eid)
        else:
            sr = uuid.UUID(p["spend_reservation_id"]) if p.get("spend_reservation_id") else None
            r = cl.reserve(conn, tenant, brand, amt, p["idempotency_key"], actor, eid, sr, p.get("usage_record_id"))
        out.append({"op": p["op"], "op_key": p["op_key"], **r,
                    "applied": r["decision"] in ("GRANTED", "RESERVED")})
    for c in s.get("closes") or []:
        if c["expected"] not in ("SETTLED", "RELEASED", "DUPLICATE_SETTLEMENT", "ALREADY_RELEASED"):
            out.append({"op": c["op"], "op_key": c["op_key"], "decision": c["expected"], "applied": False,
                        "reason": c["reason"]})
            continue
        r = cl.settle(conn, tenant, brand, c["reservation_key"], c["amount_microcredits"], c["outcome"], actor, eid)
        out.append({"op": c["op"], "op_key": c["op_key"], **r, "applied": r["decision"] in ("SETTLED", "RELEASED")})
    return out


def finalize_w30(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 outputs: dict[str, dict[str, Any]],
                 now: str | None = None) -> tuple[str, dict[str, Any], dict[str, Any]]:
    eid, tenant, brand = str(row["execution_id"]), row["tenant_id"], row["brand_id"]
    by_index = {s.workflow_step_index: outputs.get(s.step_id) or {} for s in plan.steps}
    if not chain_ok(by_index):
        return _fail("final validation failed: price book/wallet/settlement/review hash chain mismatch")
    pb, w, s, rv = by_index[1], by_index[2], by_index[3], by_index[4]
    client = pb.get("in_force") is not None
    stale = [e for p in pb["proposed"] for e in cl.prospective_errors(p, now or _now())]
    if stale:
        return _fail("price change is no longer prospective (resubmit with a later effective_from): "
                     + "; ".join(stale), "POLICY_HOLD")
    lines = [f"NEXUS credit ledger run for brand {brand} (SYNTHETIC TEST CREDITS; no billing, payment, invoice, "
             "top-up or commercial price).",
             f"Price book: {pb['decision']}; {len(pb['proposed'])} proposed version(s): "
             + ("; ".join(f"{p['unit_key']} v{p['version']} {p['rate_status']} "
                          f"{p['rate_microcredits'] if p['rate_microcredits'] is not None else 'rate PENDING owner'}"
                          f" from {p['effective_from']}" for p in pb["proposed"]) or "none") + ".",
             "Gross spread is reported as gross spread only; net profit is UNKNOWN and never derived.",
             f"Wallet operations planned: {len(w['planned'])}; settlements/releases planned: {len(s['closes'])}; "
             f"held: {len(w['held']) + len(s['held'])}.",
             f"Reconciliation before this run: {rv['reconciliation_state']} (reported, never auto-fixed).",
             "Approve to accept the proposed synthetic price versions (they price nothing before approval; a "
             "PENDING owner rate prices nothing at all); reject to discard them. Nothing was billed or collected."]
    applied: list[dict[str, Any]] = []
    if client:  # the wallet first: every part of it is safe to repeat, and the approval below names what was written
        applied = cc.write(brain.db, tenant, brand, row["actor_id"], eid, w, s)
        waits = [x["text"] for x in applied if x["decision"] == "WAITS_FOR_A_PERSON"]
        lines = [f"Credits of the client, brand {brand}. Nothing was billed, collected or bought, and no price was changed.",
                 f"Approved price: {'version ' + str(pb['in_force']['version']) if pb['in_force']['version'] else 'none'}.",
                 "Written: " + ("; ".join(x["text"] for x in applied if x["applied"]) or "nothing") + ".",
                 "Not written: " + ("; ".join([x["text"] for x in applied if not x["applied"] and x["text"] not in waits] + list(s["held"])) or "nothing") + ".",
                 f"The entries of the wallet and its balance: {rv['reconciliation_state']} before this run.",
                 "To decide: " + ("; ".join(waits) + ". Approve: this is used or comes back as written. Reject: it is not, and what this run held comes back."
                                  if waits else "whether this record is right. Reject: what this run held comes back.")]
    payload = "\n".join(lines)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{psha}")
    actor = row["actor_id"]
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, :r, :l, 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"],
             "s": f"brain:{eid}:" + ("Credits of the client: what was held and used" if client else
                                     f"Credit pricing review ({len(pb['proposed'])} price version(s))"), "h": psha,
             "au": actor, "r": "standard", "l": "sandbox_review"})
        for p in pb["proposed"]:
            conn.execute(text(
                "INSERT INTO credit_price_book (tenant_id, brand_id, unit_key, version, rate_status, rate_microcredits,"
                " supplier_cost_microcredits, effective_from, supersedes, rollback_to, approval_id, execution_id,"
                " created_by, synthetic) VALUES (:t, :b, :u, :v, :st, :r, :c, CAST(:ef AS timestamptz),"
                " CAST(:sup AS uuid), CAST(:rb AS uuid), :a, CAST(:e AS uuid), :by, true)"
                " ON CONFLICT (tenant_id, brand_id, unit_key, version) DO NOTHING"),
                {"t": tenant, "b": brand, "u": p["unit_key"], "v": p["version"], "st": p["rate_status"],
                 "r": p["rate_microcredits"], "c": p["supplier_cost_microcredits"], "ef": p["effective_from"],
                 "sup": p["supersedes_entry_id"], "rb": p["rollback_to_entry_id"], "a": approval_id, "e": eid,
                 "by": actor})
        if not client:
            applied = apply_operations(conn, tenant, brand, actor, eid, w, s)
            rec_after = cl.reconciliation(conn, tenant, brand)
    if client:
        with brain.db.scoped(tenant) as conn:
            rec_after = cl.reconciliation(conn, tenant, None)
    result = {"kind": "credit_ledger", "title": f"{'Credits of the client' if client else 'Credit pricing review'} {eid[:8]}", "payload": payload,
              "wallet_of": "client" if client else "test",
              "payload_sha256": psha, "price_book": pb, "wallet": w, "settlement": s, "review": rv,
              "ledger_results": applied, "reconciliation_after": rec_after,
              "approval_level": "sandbox_review", "approver_role": plan.approval.approver_role,
              "independent_approval_required": True, "findings": list(rv.get("findings") or []), "claims": [],
              "activated": False, "billed": False, "published": False, "synthetic": True}
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "price_versions": len(pb["proposed"]),
        "operations": len(applied), "reconciliation": rec_after["state"]}


# ---- approval hook ----------------------------------------------------------------------------------------
def on_credit_decision(row: dict[str, Any], actor: str, decision: str, db: Any = None) -> dict[str, Any]:
    """Recorded on the execution. Credits of a client: the wallet is written now (``credit_client.decided``). Test credits: A GO lets the run's SYNTHETIC price versions price synthetic usage from their
    effective time (``credit_ledger.rate_at``); a PENDING owner rate still prices nothing; nothing is commercial."""
    res = row["result"]
    pb = res.get("price_book") or {}
    if res.get("wallet_of") == "client":
        return {"approved": decision == "GO", "approver_id": actor, "written": cc.decided(db, row, actor, decision == "GO"), "billed": False}
    return {"approved": decision == "GO", "approver_id": actor,
            "price_versions": [{"unit_key": p["unit_key"], "version": p["version"], "rate_status": p["rate_status"]}
                               for p in pb.get("proposed") or []],
            "commercial": False, "billed": False, "synthetic": True}


__all__ = ["credit_context", "w30_inputs", "finalize_w30", "on_credit_decision", "chain_ok", "apply_operations",
           "request_fact"]
