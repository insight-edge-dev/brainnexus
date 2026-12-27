"""Sandbox implementations for W29 "Universal Usage Metering & Cost DNA".

Five steps in the spec's order (A38 owns steps 1, 2 and 4; each is pinned with ``STEP_CAPABILITY``):

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A38 Analytics | V4C10 Raw provider usage capture | Raw provider usage capture evidence record |
| 2 | A38 Analytics | V4C11 Versioned rate and INR conversion | Versioned rate and INR conversion evidence record |
| 3 | A36 Attribution Intelligence | V4C12 Task and content cost DNA | Task and content cost DNA evidence record |
| 4 | A38 Analytics | V4C13 Shared-resource allocation | Shared-resource allocation evidence record |
| 5 | A44 Risk & Quality Audit | V4C14 Provider invoice reconciliation | Provider invoice reconciliation evidence record |

Deterministic code only (``usage_meter``); no step calls a model provider, reserves spend or pays anything.
Missing quantity, rate or FX stays UNKNOWN (never 0). Usage comes only from the mock gateway, recorded exports
or explicit synthetic input; every rate and FX value is a supplied record with its source.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from brain_nexus.agents.central_brain import usage_meter as um
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime

W29_GATES = ("Each usage line counts once, failed calls too, and leads to its task and piece.",
             "A new price does not change old entries; without quantity, price or exchange rate the cost is "
             "unknown.",
             "The total of a video matches its single usage lines; failed and unknown parts are shown, not "
             "counted as zero.",
             "Brands do not pay twice, the shares add up to the total, and nobody sees data of others.",
             "A repeated invoice is ignored, a correction keeps the old entry, and differences go to the billing "
             "owner.")
W29_EXCEPTIONS = ("Unknown, denied or unclear: the affected lane waits, the owner is told and the facts are "
                  "reconciled. No blind retry and no payment promise.")
BILLING_OWNER = "billing_owner"
Dict = dict[str, Any]


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


class ScopeRef(SkillModel):
    tenant_id: str
    brand_id: str
    property_id: str | None = None


# ---- step 1: A38 V4C10 raw provider usage capture ------------------------------------------------------
class CaptureInput(SkillModel):
    scope: ScopeRef
    execution_id: str
    as_of: str
    window: Dict
    lines: tuple[Dict, ...]
    reservations: Dict  # reservation_id -> {"provider_id", "state", "synthetic"} (read from spend_reservations)


class Capture(SkillModel):
    decision: Literal["CAPTURED", "HOLD"]
    lines: tuple[Dict, ...]
    duplicates: tuple[str, ...]
    conflicts: tuple[str, ...]
    failed_line_ids: tuple[str, ...]
    incomplete_line_ids: tuple[str, ...]
    untraced_line_ids: tuple[str, ...]
    no_asset_line_ids: tuple[str, ...]
    problems: tuple[str, ...]
    trace: Dict
    capture_sha256: str


def usage_capture(rt: StepRuntime, inp: CaptureInput) -> HandlerResult:
    rt.use_tool("time-series store")
    rt.use_tool("schema validation")
    d = um.dedup_lines(inp.lines)
    problems: list[str] = []
    for ln in d.unique:
        if ln.get("tenant_id") != inp.scope.tenant_id or ln.get("brand_id") not in (None, inp.scope.brand_id):
            problems.append(f"{ln['usage_record_id']}: outside the run scope")
        ok, why = um.spend_cap_decision(bool(ln.get("synthetic")), ln.get("quantity"))
        # the gateway decided about its own orders before they were sent; the database accepts such a line from nobody else
        if not ok and ln.get("source") != "PROVIDER_GATEWAY":
            problems.append(f"{ln['usage_record_id']}: {why}")
        rid = ln.get("reservation_id")
        if rid:
            r = inp.reservations.get(str(rid))
            if r is None:
                problems.append(f"{ln['usage_record_id']}: reservation {rid} not found in scope")
            elif r.get("provider_id") != ln.get("provider_id") or bool(r.get("synthetic")) != bool(ln.get("synthetic")):
                problems.append(f"{ln['usage_record_id']}: reservation {rid} provider/synthetic mismatch")
        if ln.get("outcome") not in um.OUTCOMES:
            problems.append(f"{ln['usage_record_id']}: unknown outcome")
    problems += [f"{c}: same request+meter line recorded with different content" for c in d.conflicts]
    lines = tuple(d.unique)
    body = {"decision": "HOLD" if problems else "CAPTURED", "lines": lines, "duplicates": tuple(d.duplicates),
            "conflicts": tuple(d.conflicts),
            "failed_line_ids": tuple(x["usage_record_id"] for x in lines if x.get("outcome") == "FAILED"),
            "incomplete_line_ids": tuple(x["usage_record_id"] for x in lines if x.get("outcome") == "INCOMPLETE"),
            "untraced_line_ids": tuple(x["usage_record_id"] for x in lines
                                       if not (x.get("execution_id") or x.get("task_id"))),
            "no_asset_line_ids": tuple(x["usage_record_id"] for x in lines if not x.get("asset_sha256")),
            "problems": tuple(problems),
            "trace": {"execution_id": inp.execution_id, "window": inp.window, "as_of": inp.as_of,
                      "tenant_id": inp.scope.tenant_id, "brand_id": inp.scope.brand_id}}
    out = Capture(**body, capture_sha256=_sha(body))
    return HandlerResult(ResultStatus.HELD if problems else ResultStatus.COMPLETED, out, tuple(problems), 1.0)


# ---- step 2: A38 V4C11 versioned rate and INR conversion -----------------------------------------------
class RateInput(SkillModel):
    capture: Capture
    rates: tuple[Dict, ...]
    fx_records: tuple[Dict, ...]


class Pricing(SkillModel):
    decision: Literal["PRICED", "HOLD"]
    priced: tuple[Dict, ...]
    unknown_line_ids: tuple[str, ...]
    rate_versions_used: tuple[Dict, ...]
    fx_used: tuple[str, ...]
    metered_by_provider: Dict  # "provider:currency" -> known total or UNKNOWN (source currency)
    problems: tuple[str, ...]
    hashes: Dict
    pricing_sha256: str


def rate_conversion(rt: StepRuntime, inp: RateInput) -> HandlerResult:
    rt.use_tool("time-series store")
    rt.use_tool("schema validation")
    problems: list[str] = []
    by_version: dict[tuple[str, str, int], str] = {}
    for r in inp.rates:
        k = (str(r.get("provider_id")), str(r.get("meter")), int(r.get("version") or 0))
        h = _sha({x: r.get(x) for x in ("rate_per_unit", "currency", "unit", "effective_from", "source_ref")})
        if k in by_version and by_version[k] != h:
            problems.append(f"rate card {k[0]}/{k[1]} v{k[2]} has two different contents (history rewrite refused)")
        by_version.setdefault(k, h)
    priced, unknown = [], []
    metered: dict[str, Any] = {}
    for ln in inp.capture.lines:
        p = um.price_line(ln, inp.rates, inp.fx_records)
        row = {**{k: ln.get(k) for k in ("usage_record_id", "provider_id", "meter", "quantity", "unit", "outcome",
                                          "execution_id", "task_id", "asset_sha256", "brand_id", "step_id",
                                          "role_id", "capability_id", "occurred_at", "synthetic")}, **p}
        priced.append(row)
        if not p["known"]:
            unknown.append(ln["usage_record_id"])
        key = f"{ln.get('provider_id')}:{p['currency']}"
        prev, c = metered.get(key, "0"), um.dec(p["cost"])
        metered[key] = um.UNKNOWN if (prev == um.UNKNOWN or c is None) else um.fmt(um.dec(prev) + c)  # type: ignore[operator]
    versions = {(r["rate"]["rate_card_id"], r["rate"]["version"]): r["rate"] for r in priced if r.get("rate")}
    body = {"decision": "HOLD" if problems else "PRICED", "priced": tuple(priced), "unknown_line_ids": tuple(unknown),
            "rate_versions_used": tuple(v for _, v in sorted(versions.items(), key=lambda kv: str(kv[0]))),
            "fx_used": tuple(sorted({r["fx"]["fx_id"] for r in priced if r.get("fx") and r["fx"].get("fx_id")})),
            "metered_by_provider": dict(sorted(metered.items())), "problems": tuple(problems),
            "hashes": {"capture": inp.capture.capture_sha256}}
    out = Pricing(**body, pricing_sha256=_sha(body))
    return HandlerResult(ResultStatus.HELD if problems else ResultStatus.COMPLETED, out, tuple(problems), 1.0)


# ---- step 3: A36 V4C12 task and content cost DNA -------------------------------------------------------
class CostDnaInput(SkillModel):
    capture: Capture
    pricing: Pricing
    target: Dict  # optional execution_id / task_id / asset_sha256 to trace


class CostDna(SkillModel):
    decision: Literal["RECONCILED", "HOLD"]
    by_execution: Dict
    by_task: Dict
    by_asset: Dict
    target: Dict
    target_lines: tuple[str, ...]
    failed_line_ids: tuple[str, ...]
    incomplete_line_ids: tuple[str, ...]
    unknown_line_ids: tuple[str, ...]
    total_inr: str
    known_total_inr: str
    problems: tuple[str, ...]
    hashes: Dict
    dna_sha256: str


def cost_dna(rt: StepRuntime, inp: CostDnaInput) -> HandlerResult:
    rt.use_tool("event reconciler")
    if inp.pricing.hashes.get("capture") != inp.capture.capture_sha256:
        raise ValueError("cost DNA: pricing does not belong to this capture")
    priced = list(inp.pricing.priced)
    ids = [p["usage_record_id"] for p in priced]
    problems = []
    if len(ids) != len(set(ids)) or set(ids) != {ln["usage_record_id"] for ln in inp.capture.lines}:
        problems.append("priced lines are not exactly the unique captured request lines")
    by_e, by_t, by_a = (um.cost_dna(priced, g) for g in ("execution_id", "task_id", "asset_sha256"))
    for name, d in (("execution", by_e), ("task", by_t), ("asset", by_a)):
        if not d["reconciled"]:
            problems.append(f"cost DNA by {name} does not reconcile to the unique request lines")
    tgt = {k: v for k, v in inp.target.items() if v}
    tlines = tuple(p["usage_record_id"] for p in priced if tgt and all(p.get(k) == v for k, v in tgt.items()))
    body = {"decision": "HOLD" if problems else "RECONCILED", "by_execution": by_e, "by_task": by_t, "by_asset": by_a,
            "target": tgt, "target_lines": tlines, "failed_line_ids": inp.capture.failed_line_ids,
            "incomplete_line_ids": inp.capture.incomplete_line_ids,
            "unknown_line_ids": inp.pricing.unknown_line_ids, "total_inr": by_e["total_inr"],
            "known_total_inr": by_e["known_total_inr"], "problems": tuple(problems),
            "hashes": {"capture": inp.capture.capture_sha256, "pricing": inp.pricing.pricing_sha256}}
    out = CostDna(**body, dna_sha256=_sha(body))
    return HandlerResult(ResultStatus.HELD if problems else ResultStatus.COMPLETED, out, tuple(problems), 1.0)


# ---- step 4: A38 V4C13 shared-resource allocation ------------------------------------------------------
class AllocationInput(SkillModel):
    scope: ScopeRef
    tenant_wide: bool
    tenant_brands: tuple[str, ...]
    basis: tuple[Dict, ...]  # [{"brand_id", "weight"}] supplied by the requester or measured by the server, never guessed
    basis_from: Literal["supplied", "stored_size"] = "supplied"
    basis_measured_at: str | None = None
    capture: Capture
    pricing: Pricing
    dna: CostDna


class Allocation(SkillModel):
    decision: Literal["ALLOCATED", "NOT_APPLICABLE", "HOLD"]
    shared_line_ids: tuple[str, ...]
    source_total_inr: str
    shares: tuple[Dict, ...]
    shares_sum_inr: str
    balanced: bool
    others_redacted: bool
    problems: tuple[str, ...]
    hashes: Dict
    allocation_sha256: str
    basis_from: Literal["supplied", "stored_size"] | None = None  # None: nothing was shared, or a record from before
    basis_measured_at: str | None = None


def shared_allocation(rt: StepRuntime, inp: AllocationInput) -> HandlerResult:
    rt.use_tool("time-series store")
    if inp.dna.hashes.get("pricing") != inp.pricing.pricing_sha256:
        raise ValueError("allocation: cost DNA does not belong to this pricing")
    shared = [p for p in inp.pricing.priced if not p.get("brand_id")]
    problems: list[str] = []
    hashes = {"capture": inp.capture.capture_sha256, "pricing": inp.pricing.pricing_sha256,
              "dna": inp.dna.dna_sha256}
    if not shared:
        body = {"decision": "NOT_APPLICABLE", "shared_line_ids": (), "source_total_inr": um.UNKNOWN, "shares": (),
                "shares_sum_inr": um.UNKNOWN, "balanced": True, "others_redacted": False, "problems": (),
                "hashes": hashes}
        return HandlerResult(ResultStatus.COMPLETED, Allocation(**body, allocation_sha256=_sha(body)), (), 1.0)
    weights: dict[str, Any] = {}
    for b in inp.basis:
        bid = str(b.get("brand_id") or "")
        if bid not in inp.tenant_brands:
            problems.append(f"allocation basis names a brand outside the tenant: {bid or '-'}")
        elif bid in weights:
            problems.append(f"brand {bid} appears twice in the allocation basis (double charge refused)")
        else:
            weights[bid] = b.get("weight")
    if not weights:
        problems.append("nothing is stored for any brand of this client: the stored size gives no basis (allocation held, never guessed)"
                        if inp.basis_from == "stored_size" else
                        "shared usage present but no allocation basis supplied (allocation held, never guessed)")
    unknown = any(um.dec(p.get("cost_inr")) is None for p in shared)
    src = um.UNKNOWN if unknown else um.fmt(sum((um.dec(p["cost_inr"]) for p in shared), um.dec("0")))  # type: ignore[misc]
    res = um.allocate(src, weights) if weights else {"shares": {}, "sum": um.UNKNOWN, "balanced": False,
                                                     "reason": "no basis"}
    if res.get("reason"):
        problems.append(f"allocation not computed: {res['reason']}")
    redact = not inp.tenant_wide
    shares = []
    for bid, amt in sorted(res["shares"].items()):
        if redact and bid != inp.scope.brand_id:
            continue
        shares.append({"brand_id": bid, "share_inr": amt, "weight": str(weights.get(bid))})
    body = {"decision": "HOLD" if problems else "ALLOCATED",
            "shared_line_ids": tuple(p["usage_record_id"] for p in shared), "source_total_inr": src,
            "shares": tuple(shares), "shares_sum_inr": res["sum"], "balanced": bool(res["balanced"]),
            "others_redacted": redact, "problems": tuple(problems), "hashes": hashes,
            "basis_from": inp.basis_from, "basis_measured_at": inp.basis_measured_at}
    out = Allocation(**body, allocation_sha256=_sha(body))
    return HandlerResult(ResultStatus.HELD if problems else ResultStatus.COMPLETED, out, tuple(problems), 1.0)


# ---- step 5: A44 V4C14 provider invoice reconciliation -------------------------------------------------
class InvoiceInput(SkillModel):
    scope: ScopeRef
    execution_id: str
    reviewer_role: str
    proposer_roles: tuple[str, ...]
    entries: tuple[Dict, ...]
    capture: Capture
    pricing: Pricing
    dna: CostDna
    allocation: Allocation


class InvoiceReconciliation(SkillModel):
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL"]
    reconciliation: Dict
    escalations: tuple[Dict, ...]
    findings: tuple[Dict, ...]
    hashes: Dict
    report_sha256: str


def invoice_reconciliation(rt: StepRuntime, inp: InvoiceInput) -> HandlerResult:
    rt.use_tool("audit logs")
    rt.use_tool("read-only trace review")
    if inp.reviewer_role in inp.proposer_roles:
        raise ValueError("invoice reconciliation: the reviewer cannot audit its own evidence")
    if not (inp.allocation.hashes.get("dna") == inp.dna.dna_sha256
            and inp.dna.hashes.get("pricing") == inp.pricing.pricing_sha256
            and inp.pricing.hashes.get("capture") == inp.capture.capture_sha256):
        raise ValueError("usage evidence hash chain mismatch")
    providers = {p.get("provider_id") for p in inp.pricing.priced}
    entries = [e for e in inp.entries if e.get("provider_id") in providers or not providers]
    metered = {tuple(k.split(":", 1)): v for k, v in inp.pricing.metered_by_provider.items()}
    rec = um.reconcile_invoice(entries, metered) if entries else {
        "entries_received": 0, "duplicates_ignored": [], "effective": [], "superseded_retained": [], "invoiced": {},
        "discrepancies": [], "routed_to": None, "auto_resolved": False, "note": "no invoice supplied for the window"}
    escalations = tuple({"escalation_key": _sha([inp.execution_id, d])[:24], "kind": "INVOICE_DISCREPANCY",
                         "owner_role": BILLING_OWNER, "status": "OPEN", "detail": d, "auto_resolved": False}
                        for d in rec["discrepancies"])
    findings = []
    if inp.dna.unknown_line_ids:
        findings.append({"rule": "cost.unknown", "severity": "WARN",
                         "detail": f"{len(inp.dna.unknown_line_ids)} line(s) have an UNKNOWN cost (rate/FX/quantity "
                                   "missing); the total stays UNKNOWN"})
    if inp.capture.failed_line_ids or inp.capture.incomplete_line_ids:
        findings.append({"rule": "usage.failed_visible", "severity": "INFO",
                         "detail": f"{len(inp.capture.failed_line_ids)} failed and "
                                   f"{len(inp.capture.incomplete_line_ids)} incomplete line(s) metered"})
    if any(not p.get("synthetic") for p in inp.pricing.priced):
        findings.append({"rule": "usage.non_synthetic", "severity": "WARN",
                         "detail": "recorded (non-synthetic) usage present: a human must verify its source"})
    hashes = {"capture": inp.capture.capture_sha256, "pricing": inp.pricing.pricing_sha256,
              "dna": inp.dna.dna_sha256, "allocation": inp.allocation.allocation_sha256}
    body = {"decision": "HOLD_FOR_HUMAN_APPROVAL", "reconciliation": rec, "escalations": escalations,
            "findings": tuple(findings), "hashes": hashes}
    out = InvoiceReconciliation(**body, report_sha256=_sha(body))
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.9)


def _t(name: str) -> str:
    return f"test_cb_usage_skills::{name}"


W29 = frozenset({"W29"})
USAGE_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A38", "V4C10", W29, CaptureInput, Capture, frozenset({"time-series store", "schema validation"}),
                   usage_capture,
                   (_t("test_capture_dedups_request_meter_lines_and_keeps_failed_usage"),
                    _t("test_capture_holds_on_conflict_real_spend_and_bad_reservation")), "1.0.0-sandbox",
                   platforms=frozenset({"Shared operations"}), uses_provider=False),
    Implementation("A38", "V4C11", W29, RateInput, Pricing, frozenset({"time-series store", "schema validation"}),
                   rate_conversion,
                   (_t("test_rate_versions_never_rewrite_history_and_unknown_stays_unknown"),
                    _t("test_inr_conversion_needs_fx_evidence")), "1.0.0-sandbox",
                   platforms=frozenset({"Shared operations"}), uses_provider=False),
    Implementation("A36", "V4C12", W29, CostDnaInput, CostDna, frozenset({"event reconciler"}), cost_dna,
                   (_t("test_cost_dna_reconciles_to_unique_lines_with_failed_visible"),), "1.0.0-sandbox",
                   platforms=frozenset({"Shared operations"}), uses_provider=False),
    Implementation("A38", "V4C13", W29, AllocationInput, Allocation, frozenset({"time-series store"}),
                   shared_allocation,
                   (_t("test_allocation_sums_to_source_and_never_double_charges"),
                    _t("test_allocation_redacts_other_brands_and_refuses_foreign_brands")), "1.0.0-sandbox",
                   platforms=frozenset({"Shared operations"}), uses_provider=False),
    Implementation("A44", "V4C14", W29, InvoiceInput, InvoiceReconciliation,
                   frozenset({"audit logs", "read-only trace review"}), invoice_reconciliation,
                   (_t("test_invoice_duplicates_ignored_corrections_retained_discrepancy_escalated"),
                    _t("test_w29_chain_and_finalize")), "1.0.0-sandbox",
                   platforms=frozenset({"Shared operations"}), uses_provider=False),
)

__all__ = ["USAGE_IMPLEMENTATIONS", "W29_GATES", "W29_EXCEPTIONS", "BILLING_OWNER", "usage_capture",
           "rate_conversion", "cost_dna", "shared_allocation", "invoice_reconciliation"]
