"""Implementations for W30 "NEXUS Credit Ledger & Pricing Engine". With ``client`` in its input a step works over the wallet and the
approved price of a client (``credit_client``, Mission 45); everything else here is about TEST CREDITS.

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A01 AI CEO | V4C15 Universal credit definition and price book | Credit definition and price book evidence record |
| 2 | A45 Systems Operations | V4C16 Atomic credit wallet and reservations | Wallet and reservations evidence record |
| 3 | A45 Systems Operations | V4C17 Settlement, cancellation and adjustment | Settlement evidence record |
| 4 | A44 Risk & Quality Audit | V4C18 Commercial privacy and pricing review | Privacy and pricing review record |

Steps 2 and 3 are pinned with ``planner.STEP_CAPABILITY`` (A45 owns both). Deterministic code only; no step calls a
model provider. The handlers plan and check against the brand's current ledger snapshot; the finalizer applies the
planned synthetic operations through ``credit_ledger`` in one transaction, where the database enforces the same
rules (row lock, conditional debit, CHECK, UNIQUE idempotency keys) and records the actual outcome.

Gates: price change prospective only; no negative/undefined rate; gross spread is not net profit (step 1).
No overspend; cross-tenant reserve denied (RLS: the wallet is invisible); duplicate reserve idempotent (step 2).
Duplicate settlement causes no second debit; over-reservation held; declined charge not counted (step 3).
A client never sees supplier cost; every price change has an audit and a rollback target (step 4).
Nothing is billed, collected, invoiced or bought; no price activates without a named human (finalize).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from brain_nexus.agents.central_brain import credit_client as cc
from brain_nexus.agents.central_brain import credit_ledger as cl
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.core.commercial.common import WORK_UNITS

CREDIT_DEFINITION = {"unit": "microcredit", "credits_per_unit": "1 credit = 1000000 microcredits",
                     "monetary_value": None, "monetary_value_status": "NONE: sandbox test unit, not money",
                     "commercial": False, "synthetic": True}
CLIENT_CREDIT = {"unit": "microcredit", "credits_per_unit": "1 credit = 1000000 microcredits", "monetary_value": None,
                 "monetary_value_status": "stands in the agreement with the client, not here", "commercial": True}
W30_GATES = ("A new price counts from now on and is never negative or empty; the margin is not called profit.",
             "Parallel tasks stay within the balance, clients are separate, and a repeated reservation counts "
             "once.",
             "A repeated settlement charges nothing more, what was reserved too much is held, and a refused "
             "charge does not count.",
             "Clients do not see supplier costs; a price change is logged and can be taken back.")


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


class ScopeRef(SkillModel):
    tenant_id: str
    brand_id: str
    property_id: str | None = None


class BookEntry(SkillModel):
    entry_id: str
    unit_key: str
    version: int
    rate_status: str
    rate_microcredits: int | None = None
    supplier_cost_microcredits: int | None = None
    effective_from: str
    approval_decision: str | None = None
    synthetic: bool = True


class PriceChange(SkillModel):
    unit_key: str
    rate_status: str
    rate_microcredits: int | None = None
    supplier_cost_microcredits: int | None = None
    effective_from: str
    rollback_to_version: int | None = None


class Operation(SkillModel):
    op: Literal["grant", "reserve", "settle", "release"]
    op_key: str
    amount_microcredits: int | None = None
    reservation_op_key: str | None = None
    outcome: str | None = None
    spend_reservation_id: str | None = None
    usage_record_id: str | None = None
    unit: str | None = None
    quantity: int | None = None


class ClientSnap(SkillModel):
    """``credit_client.snapshot``: the client's wallet, the approved price and the open holds of the brand."""

    wallet: dict[str, int] | None
    price_version: int | None
    charges: dict[str, int | None]
    stop: str | None
    room: int | None
    own: dict[str, dict[str, Any]]
    open: tuple[dict[str, Any], ...]


class WalletSnap(SkillModel):
    granted_microcredits: int
    available_microcredits: int
    reserved_microcredits: int
    consumed_microcredits: int
    synthetic: bool = True


class ReservationSnap(SkillModel):
    idempotency_key: str
    amount_microcredits: int
    state: str


# ---- step 1: A01 V4C15 credit definition and price book --------------------------------------------------
class PriceBookInput(SkillModel):
    scope: ScopeRef
    as_of: str
    trigger: str
    price_changes: tuple[PriceChange, ...] = ()
    book: tuple[BookEntry, ...] = ()
    client: ClientSnap | None = None


class ProposedEntry(SkillModel):
    unit_key: str
    version: int
    rate_status: str
    rate_microcredits: int | None
    supplier_cost_microcredits: int | None
    effective_from: str
    supersedes_entry_id: str | None
    supersedes_version: int | None
    previous_rate_microcredits: int | None
    rollback_to_entry_id: str | None
    rollback_to_version: int | None
    gross_spread: dict[str, Any]
    commercial: Literal[False] = False
    synthetic: Literal[True] = True


class PriceBookRecord(SkillModel):
    decision: Literal["PROPOSED", "NO_CHANGE", "HELD"]
    credit_definition: dict[str, Any]
    proposed: tuple[ProposedEntry, ...]
    errors: tuple[str, ...]
    current_entry_count: int
    in_force: dict[str, Any] | None = None  # the approved price of a client: version, credits per kind of work
    price_book_sha256: str
    activated: Literal[False] = False
    synthetic: Literal[True] = True


def price_book(rt: StepRuntime, inp: PriceBookInput) -> HandlerResult:
    rt.use_tool("decision queue")
    if inp.client is not None:
        refused = [cc.PRICE_ELSEWHERE] if inp.price_changes else []
        body = {"decision": "HELD" if refused else "NO_CHANGE", "credit_definition": CLIENT_CREDIT, "proposed": [], "errors": refused,
                "current_entry_count": 0, "in_force": {"version": inp.client.price_version, "charges": inp.client.charges}}
        rec = PriceBookRecord(**body, price_book_sha256=_sha(body))  # type: ignore[arg-type]
        return HandlerResult(ResultStatus.HELD if refused else ResultStatus.COMPLETED, rec, tuple(refused), 1.0)
    book = [b.model_dump() for b in inp.book]
    errors: list[str] = []
    proposed: list[ProposedEntry] = []
    seen: set[str] = set()
    for c in inp.price_changes:
        e = c.model_dump()
        errs = cl.price_entry_errors(e) + cl.prospective_errors(e, inp.as_of)
        if c.unit_key in seen:
            errs.append(f"{c.unit_key}: at most one change per unit and run")
        seen.add(c.unit_key)
        same = sorted((b for b in book if b["unit_key"] == c.unit_key), key=lambda b: b["version"])
        latest = same[-1] if same else None
        rb = None
        if c.rollback_to_version is not None:
            rb = next((b for b in same if b["version"] == c.rollback_to_version), None)
            if rb is None:
                errs.append(f"{c.unit_key}: rollback target v{c.rollback_to_version} does not exist")
            elif (rb["rate_status"], rb["rate_microcredits"]) != (c.rate_status, c.rate_microcredits):
                errs.append(f"{c.unit_key}: a rollback restores v{c.rollback_to_version}'s exact rate")
        if errs:
            errors.extend(errs)
            continue
        proposed.append(ProposedEntry(
            unit_key=c.unit_key, version=cl.next_version(book, c.unit_key), rate_status=c.rate_status,
            rate_microcredits=c.rate_microcredits, supplier_cost_microcredits=c.supplier_cost_microcredits,
            effective_from=c.effective_from, supersedes_entry_id=latest["entry_id"] if latest else None,
            supersedes_version=latest["version"] if latest else None,
            previous_rate_microcredits=latest["rate_microcredits"] if latest else None,
            rollback_to_entry_id=rb["entry_id"] if rb else (latest["entry_id"] if latest else None),
            rollback_to_version=rb["version"] if rb else (latest["version"] if latest else None),
            gross_spread=cl.gross_spread(c.rate_microcredits, c.supplier_cost_microcredits)))
    decision = "HELD" if errors else ("PROPOSED" if proposed else "NO_CHANGE")
    body = {"decision": decision, "credit_definition": CREDIT_DEFINITION,
            "proposed": [p.model_dump(mode="json") for p in proposed], "errors": errors,
            "current_entry_count": len(book)}
    out = PriceBookRecord(**body, price_book_sha256=_sha(body))  # type: ignore[arg-type]
    if errors:
        return HandlerResult(ResultStatus.HELD, out, tuple(errors))
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- step 2: A45 V4C16 wallet and reservations ------------------------------------------------------------
class WalletInput(SkillModel):
    scope: ScopeRef
    wallet: WalletSnap | None = None
    reservations: tuple[ReservationSnap, ...] = ()
    operations: tuple[Operation, ...] = ()
    client: ClientSnap | None = None
    price_book_sha256: str


class PlannedOp(SkillModel):
    op: str
    op_key: str
    idempotency_key: str
    amount_microcredits: int | None
    expected: str
    reason: str
    spend_reservation_id: str | None = None
    usage_record_id: str | None = None
    unit: str | None = None
    quantity: int | None = None


class WalletRecord(SkillModel):
    decision: Literal["PLANNED", "NO_OPERATIONS"]
    wallet_exists: bool
    planned: tuple[PlannedOp, ...]
    held: tuple[str, ...]
    projected: dict[str, int]
    hashes: dict[str, str]
    wallet_sha256: str
    synthetic: Literal[True] = True


def _projection(w: WalletSnap | None) -> dict[str, int]:
    if w is None:
        return {k: 0 for k in cl.BALANCE_COLS}
    return {k: int(getattr(w, k)) for k in cl.BALANCE_COLS}


def wallet_reservations(rt: StepRuntime, inp: WalletInput) -> HandlerResult:
    rt.use_tool("approved ops controls")
    if inp.client is not None:
        lines, refused, after = cc.plan_holds(inp.client.model_dump(), [o.model_dump() for o in inp.operations])
        body = {"decision": "PLANNED" if lines else "NO_OPERATIONS", "wallet_exists": inp.client.wallet is not None, "planned": lines, "held": refused,
                "projected": after, "hashes": {"price_book": inp.price_book_sha256}}
        rec = WalletRecord(**body, wallet_sha256=_sha(body))  # type: ignore[arg-type]
        return HandlerResult(ResultStatus.COMPLETED, rec, tuple(refused), 1.0)
    proj = _projection(inp.wallet)
    known = {r.idempotency_key: r for r in inp.reservations}
    planned: list[PlannedOp] = []
    held: list[str] = []
    new: dict[str, int] = {}
    brand = inp.scope.brand_id
    for o in inp.operations:
        if o.op not in ("grant", "reserve"):
            continue
        key = cl.op_key(brand, o.op_key, o.op)
        amt = o.amount_microcredits
        if amt is None or amt <= 0:
            exp, why = "DENIED", f"{o.op} needs a positive amount" + (" (kind and quantity are for a client with credits of its own)" if o.unit else "")
        elif o.op == "grant":
            exp, why = "GRANTED", "synthetic test grant (no purchase, top-up or payment)"
            proj["granted_microcredits"] += amt
            proj["available_microcredits"] += amt
        elif key in known or key in new:
            prev = known[key].amount_microcredits if key in known else new[key]
            exp, why = (("DUPLICATE", "idempotent replay; no second reservation") if prev == amt
                        else ("CONFLICT", "idempotency key reused with a different amount"))
        elif inp.wallet is None and proj["granted_microcredits"] == 0:
            exp, why = "HELD_OVER_RESERVATION", "no synthetic credits granted in this scope"
        elif proj["available_microcredits"] < amt:
            exp, why = "HELD_OVER_RESERVATION", (f"requested {amt} exceeds the projected available "
                                                 f"{proj['available_microcredits']}")
        else:
            exp, why = "RESERVED", "atomic reservation (row lock + conditional debit at apply)"
            proj["available_microcredits"] -= amt
            proj["reserved_microcredits"] += amt
            new[key] = amt
        if exp in ("HELD_OVER_RESERVATION", "CONFLICT", "DENIED"):
            held.append(f"{o.op_key}: {exp} ({why})")
        planned.append(PlannedOp(op=o.op, op_key=o.op_key, idempotency_key=key, amount_microcredits=amt, expected=exp,
                                 reason=why, spend_reservation_id=o.spend_reservation_id,
                                 usage_record_id=o.usage_record_id))
    body = {"decision": "PLANNED" if planned else "NO_OPERATIONS", "wallet_exists": inp.wallet is not None,
            "planned": [p.model_dump() for p in planned], "held": held, "projected": proj,
            "hashes": {"price_book": inp.price_book_sha256}}
    out = WalletRecord(**body, wallet_sha256=_sha(body))  # type: ignore[arg-type]
    return HandlerResult(ResultStatus.COMPLETED, out, tuple(held), 1.0)


# ---- step 3: A45 V4C17 settlement, cancellation and adjustment ----------------------------------------------
class SettlementInput(SkillModel):
    scope: ScopeRef
    reservations: tuple[ReservationSnap, ...] = ()
    planned: tuple[PlannedOp, ...] = ()
    operations: tuple[Operation, ...] = ()
    projected: dict[str, int]
    client: ClientSnap | None = None
    wallet_sha256: str


class PlannedClose(SkillModel):
    op: str
    op_key: str
    reservation_key: str
    outcome: str
    amount_microcredits: int | None
    expected: str
    debit_microcredits: int
    counted: bool
    reason: str
    by: str = "run"  # credits of a client: "records" (written at once) or "person" (a second person decides)
    quantity: int | None = None


class SettlementRecord(SkillModel):
    decision: Literal["PLANNED", "NO_OPERATIONS"]
    closes: tuple[PlannedClose, ...]
    held: tuple[str, ...]
    projected: dict[str, int]
    hashes: dict[str, str]
    settlement_sha256: str
    synthetic: Literal[True] = True


def settlement(rt: StepRuntime, inp: SettlementInput) -> HandlerResult:
    rt.use_tool("approved ops controls")
    if inp.client is not None:
        ends, open_ones, after = cc.plan_closes(inp.client.model_dump(), [p.model_dump() for p in inp.planned], [o.model_dump() for o in inp.operations],
                                                inp.projected)
        body = {"decision": "PLANNED" if ends else "NO_OPERATIONS", "closes": ends, "held": open_ones, "projected": after,
                "hashes": {"wallet": inp.wallet_sha256}}
        rec = SettlementRecord(**body, settlement_sha256=_sha(body))  # type: ignore[arg-type]
        return HandlerResult(ResultStatus.COMPLETED, rec, tuple(open_ones), 1.0)
    proj = dict(inp.projected)
    open_res = {r.idempotency_key: (r.amount_microcredits, r.state) for r in inp.reservations}
    for p in inp.planned:
        if p.op == "reserve" and p.expected == "RESERVED":
            open_res[p.idempotency_key] = (int(p.amount_microcredits or 0), "RESERVED")
    closes: list[PlannedClose] = []
    held: list[str] = []
    brand = inp.scope.brand_id
    for o in inp.operations:
        if o.op not in ("settle", "release"):
            continue
        rkey = cl.op_key(brand, o.reservation_op_key or "", "reserve")
        outcome = o.outcome or ("accepted" if o.op == "settle" else "cancelled")
        if o.op == "release" and outcome == "accepted":
            outcome = "cancelled"
        amt, debit, counted = o.amount_microcredits, 0, False
        cur = open_res.get(rkey)
        if not o.reservation_op_key or cur is None:
            exp, why = "DENIED", "no reservation with that key in this scope"
        elif cur[1] != "RESERVED":
            exp, why = ("DUPLICATE_SETTLEMENT" if cur[1] == "SETTLED" else "ALREADY_RELEASED",
                        "already closed; no second debit")
        elif outcome == "accepted" and (amt is None or amt > cur[0]):
            exp, why = "HELD_OVER_RESERVATION", (f"settlement {amt} exceeds the reservation {cur[0]}" if amt is not None
                                                 else "an accepted settlement needs an amount")
        else:
            reserved = cur[0]
            if outcome == "accepted":
                debit, counted = int(amt or 0), True
                exp = "SETTLED"
                why = "settled" + (f"; {reserved - debit} returned (adjustment)" if debit < reserved else "")
            else:
                exp, why = "RELEASED", f"{outcome}: nothing debited, not counted"
            proj["reserved_microcredits"] -= reserved
            proj["consumed_microcredits"] += debit
            proj["available_microcredits"] += reserved - debit
            open_res[rkey] = (reserved, "SETTLED" if counted else "RELEASED")
        if exp in ("HELD_OVER_RESERVATION", "DENIED"):
            held.append(f"{o.op_key}: {exp} ({why})")
        closes.append(PlannedClose(op=o.op, op_key=o.op_key, reservation_key=rkey, outcome=outcome,
                                   amount_microcredits=amt, expected=exp, debit_microcredits=debit, counted=counted,
                                   reason=why))
    body = {"decision": "PLANNED" if closes else "NO_OPERATIONS", "closes": [c.model_dump() for c in closes],
            "held": held, "projected": proj, "hashes": {"wallet": inp.wallet_sha256}}
    out = SettlementRecord(**body, settlement_sha256=_sha(body))  # type: ignore[arg-type]
    return HandlerResult(ResultStatus.COMPLETED, out, tuple(held), 1.0)


# ---- step 4: A44 V4C18 commercial privacy and pricing review -------------------------------------------------
class ReviewInput(SkillModel):
    scope: ScopeRef
    reviewer_role: str
    proposer_roles: tuple[str, ...]
    price_book: PriceBookRecord
    wallet: WalletRecord
    settlement: SettlementRecord
    reconciliation: dict[str, Any]


class PriceAudit(SkillModel):
    unit_key: str
    from_version: int | None
    to_version: int
    from_rate_microcredits: int | None
    to_rate_microcredits: int | None
    rate_status: str
    effective_from: str
    rollback_to_version: int | None
    rollback_procedure: str


class PricingReview(SkillModel):
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL", "BLOCKED"]
    client_view: tuple[dict[str, Any], ...]
    price_audit: tuple[PriceAudit, ...]
    findings: tuple[dict[str, str], ...]
    reconciliation_state: str
    hashes: dict[str, str]
    review_sha256: str
    activated: Literal[False] = False
    synthetic: Literal[True] = True


def pricing_review(rt: StepRuntime, inp: ReviewInput) -> HandlerResult:
    rt.use_tool("read-only trace review")
    rt.use_tool("audit logs")
    findings: list[dict[str, str]] = []
    if inp.reviewer_role in inp.proposer_roles:
        findings.append({"rule": "review.independent", "severity": "BLOCK",
                         "detail": "the pricing reviewer must not be a proposing role"})
    view: list[dict[str, Any]] = []
    audit: list[PriceAudit] = []
    for p in inp.price_book.proposed:
        e = {"entry_id": None, "unit_key": p.unit_key, "version": p.version, "rate_status": p.rate_status,
             "rate_microcredits": p.rate_microcredits, "effective_from": p.effective_from,
             "approval_decision": "PENDING", "synthetic": True}
        cv = cl.client_price_view(e)
        if cv.get("supplier_cost_microcredits") is not None or "gross_spread" in cv:
            findings.append({"rule": "privacy.supplier_cost", "severity": "BLOCK",
                             "detail": f"{p.unit_key}: supplier cost would reach a client"})
        view.append(cv)
        if p.gross_spread.get("net_profit_microcredits") is not None:
            findings.append({"rule": "pricing.spread_not_profit", "severity": "BLOCK",
                             "detail": f"{p.unit_key}: a gross spread was presented as net profit"})
        audit.append(PriceAudit(
            unit_key=p.unit_key, from_version=p.supersedes_version, to_version=p.version,
            from_rate_microcredits=p.previous_rate_microcredits, to_rate_microcredits=p.rate_microcredits,
            rate_status=p.rate_status, effective_from=p.effective_from, rollback_to_version=p.rollback_to_version,
            rollback_procedure=(f"append a new version restoring v{p.rollback_to_version} (entries are never edited)"
                                if p.rollback_to_version else "no prior version: withdraw by rejecting this run")))
        if p.rate_status == "PENDING_OWNER":
            findings.append({"rule": "pricing.pending_owner", "severity": "INFO",
                             "detail": f"{p.unit_key}: rate PENDING owner; prices nothing until the owner sets it"})
    if inp.price_book.in_force is not None and (none := [u for u, n in inp.price_book.in_force["charges"].items() if n is None]):
        findings.append({"rule": "pricing.no_price", "severity": "INFO", "detail": "no approved credit price, so it cannot be held or ordered: "
                         + ", ".join(WORK_UNITS.get(u, u) for u in none)})
    rec_state = str(inp.reconciliation.get("state") or "UNKNOWN")
    if rec_state == "DISCREPANCY":
        findings.append({"rule": "ledger.reconciliation", "severity": "WARN",
                         "detail": f"{len(inp.reconciliation.get('discrepancies') or [])} discrepancy(ies) reported; "
                                   "never auto-fixed, a human investigates"})
    for h in inp.wallet.held + inp.settlement.held:
        findings.append({"rule": "ledger.held_operation", "severity": "WARN", "detail": h})
    blocked = any(f["severity"] == "BLOCK" for f in findings)
    body = {"decision": "BLOCKED" if blocked else "HOLD_FOR_HUMAN_APPROVAL", "client_view": view,
            "price_audit": [a.model_dump() for a in audit], "findings": findings, "reconciliation_state": rec_state,
            "hashes": {"price_book": inp.price_book.price_book_sha256, "wallet": inp.wallet.wallet_sha256,
                       "settlement": inp.settlement.settlement_sha256}}
    out = PricingReview(**body, review_sha256=_sha(body))  # type: ignore[arg-type]
    if blocked:
        return HandlerResult(ResultStatus.HELD, out, tuple(f["detail"] for f in findings if f["severity"] == "BLOCK"))
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.95)


def _t(name: str) -> str:
    return f"test_cb_credit_skills::{name}"


W30 = frozenset({"W30"})
SHARED = frozenset({"Shared operations"})
CREDIT_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A01", "V4C15", W30, PriceBookInput, PriceBookRecord, frozenset({"decision queue"}), price_book,
                   (_t("test_price_change_is_prospective_and_rate_defined"),
                    _t("test_gross_spread_is_not_net_profit"), _t("test_rollback_targets_and_versions")),
                   "1.0.0-sandbox", platforms=SHARED, uses_provider=False),
    Implementation("A45", "V4C16", W30, WalletInput, WalletRecord, frozenset({"approved ops controls"}),
                   wallet_reservations,
                   (_t("test_reservations_never_overspend_and_duplicates_are_idempotent"),),
                   "1.0.0-sandbox", platforms=SHARED, uses_provider=False),
    Implementation("A45", "V4C17", W30, SettlementInput, SettlementRecord, frozenset({"approved ops controls"}),
                   settlement,
                   (_t("test_settlement_once_over_reservation_held_declined_not_counted"),),
                   "1.0.0-sandbox", platforms=SHARED, uses_provider=False),
    Implementation("A44", "V4C18", W30, ReviewInput, PricingReview,
                   frozenset({"read-only trace review", "audit logs"}), pricing_review,
                   (_t("test_review_redacts_supplier_cost_and_records_audit"), _t("test_w30_chain_and_finalize")),
                   "1.0.0-sandbox", platforms=SHARED, uses_provider=False),
)

__all__ = ["CREDIT_IMPLEMENTATIONS", "CREDIT_DEFINITION", "W30_GATES", "price_book", "wallet_reservations",
           "settlement", "pricing_review"]
