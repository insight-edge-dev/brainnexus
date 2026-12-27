"""Central Brain W29 (universal usage metering and cost DNA): the pure ``usage_meter`` module, the five step
handlers (capture, versioned rate/INR, cost DNA, shared allocation, invoice reconciliation), planning with the
A38 step pins, the full chain through the step input builder and finalize against a fake brain, and the API
summary against its response model. Pure tests (no Postgres, no Temporal, no network, no provider)."""

from __future__ import annotations

import json
from contextlib import contextmanager
from decimal import Decimal

import pytest
from pydantic import ValidationError

from brain_nexus.agents.central_brain import skills_usage as su
from brain_nexus.agents.central_brain import usage_meter as um
from brain_nexus.agents.central_brain import usage_pipeline as up
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ObjectiveRequest,
    ResultStatus,
    StepDisposition,
    Trust,
    UsageMeteringParams,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import STEP_CAPABILITY, Planner, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests.wire_rules import wire_errors

T, B, B2 = "tenant-a", "brand-a8", "brand-a9"
SELF = "22222222-2222-4222-8222-222222222222"
EXE = "44444444-4444-4444-8444-444444444444"
ASSET = "a" * 64
AS_OF = "2026-12-19T12:00:00.000Z"
SCOPE = {"tenant_id": T, "brand_id": B, "property_id": None}
RATE_V1 = {"rate_card_id": "rc-mock", "provider_id": "mock", "meter": "units", "unit": "unit", "version": 1,
           "rate_per_unit": "0.002", "currency": "USD", "effective_from": "2026-12-01T00:00:00.000Z",
           "source": "SYNTHETIC", "source_ref": "synthetic fixture rc-mock v1", "synthetic": True}
RATE_V2 = {**RATE_V1, "version": 2, "rate_per_unit": "0.004", "effective_from": "2026-12-15T00:00:00.000Z",
           "source_ref": "synthetic fixture rc-mock v2"}
FX = {"fx_id": "fx-1", "from_currency": "USD", "to_currency": "INR", "rate": "83.5", "as_of": "2026-12-01T00:00:00.000Z",
      "source": "SYNTHETIC", "source_ref": "synthetic FX fixture", "synthetic": True}


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        raise AssertionError("no provider use expected in W29")


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _impl(role, cap):
    return next(i for i in su.USAGE_IMPLEMENTATIONS if (i.role_id, i.capability_id) == (role, cap))


def _run(role, cap, inp):
    impl = _impl(role, cap)
    return impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(inp))


def _line(req="r1", line="l1", **over):
    base = {"tenant_id": T, "brand_id": B, "property_id": None, "provider_id": "mock", "request_id": req,
            "line_id": line, "meter": "units", "unit": "unit", "quantity": "100", "outcome": "SUCCEEDED",
            "execution_id": EXE, "task_id": "task-1", "step_id": "s1", "role_id": "A15", "capability_id": "C096",
            "asset_sha256": ASSET, "reservation_id": None, "source": "SYNTHETIC", "synthetic": True,
            "occurred_at": "2026-12-10T10:00:00.000Z"}
    base.update(over)
    return base


def _capture(lines, reservations=None):
    return _run("A38", "V4C10", {"scope": SCOPE, "execution_id": SELF, "as_of": AS_OF,
                                 "window": {"period_start": "2026-12-01T00:00:00.000Z",
                                            "period_end": "2026-12-31T00:00:00.000Z"},
                                 "lines": lines, "reservations": reservations or {}})


def _pricing(cap, rates=(RATE_V1, RATE_V2), fx=(FX,)):
    return _run("A38", "V4C11", {"capture": cap.model_dump(mode="json"), "rates": list(rates), "fx_records": list(fx)})


# ---- usage_meter (pure) -------------------------------------------------------------------------------------
def test_usage_meter_ids_and_unknown_never_zero():
    rid = um.usage_record_id(T, "mock", "r1", "l1")
    assert rid.startswith("ur-") and len(rid) == 27 and rid == um.usage_record_id(T, "mock", "r1", "l1")
    assert rid != um.usage_record_id("tenant-b", "mock", "r1", "l1")
    assert um.dec(None) is None and um.dec("UNKNOWN") is None and um.fmt(None) == "UNKNOWN"
    assert um.fmt(um.dec("0")) == "0.000000"  # a real zero stays distinguishable from unknown
    assert um.spend_cap_decision(True, "5")[0] is True
    assert um.spend_cap_decision(False, "0")[0] is True
    assert um.spend_cap_decision(False, "5") == (False, "real spend denied: spend cap is 0 (paid usage OFF)")
    assert um.spend_cap_decision(False, None)[0] is False


# ---- step 1 ---------------------------------------------------------------------------------------------------
def test_capture_dedups_request_meter_lines_and_keeps_failed_usage():
    lines = [_line(), _line(), _line("r2", outcome="FAILED", quantity="7"), _line("r3", outcome="INCOMPLETE"),
             _line("r1", "l2", meter="units")]
    res = _capture(lines)
    out = res.output
    assert res.status is ResultStatus.COMPLETED and out.decision == "CAPTURED"
    assert len(out.lines) == 4 and len(out.duplicates) == 1 and not out.conflicts  # request+line is the key
    assert len(out.failed_line_ids) == 1 and len(out.incomplete_line_ids) == 1  # failed usage still recorded
    assert all(ln["execution_id"] == EXE and ln["asset_sha256"] == ASSET for ln in out.lines)  # traced
    assert not out.untraced_line_ids and not out.no_asset_line_ids
    assert out.capture_sha256 == _capture(lines).output.capture_sha256  # deterministic


def test_capture_holds_on_conflict_real_spend_and_bad_reservation():
    conflict = _capture([_line(), _line(quantity="101")])
    assert conflict.status is ResultStatus.HELD and conflict.output.conflicts
    real = _capture([_line(synthetic=False, source="RECORDED_EXPORT", quantity="3")])
    assert real.status is ResultStatus.HELD and any("spend cap is 0" in p for p in real.output.problems)
    rid = "55555555-5555-4555-8555-555555555555"
    missing = _capture([_line(reservation_id=rid)])
    assert missing.status is ResultStatus.HELD and "not found" in missing.output.problems[0]
    mismatch = _capture([_line(reservation_id=rid)], {rid: {"provider_id": "openai", "state": "RESERVED",
                                                             "synthetic": True}})
    assert mismatch.status is ResultStatus.HELD and "mismatch" in mismatch.output.problems[0]
    ok = _capture([_line(reservation_id=rid)], {rid: {"provider_id": "mock", "state": "SETTLED", "synthetic": True}})
    assert ok.status is ResultStatus.COMPLETED
    foreign = _capture([_line(brand_id=B2)])
    assert foreign.status is ResultStatus.HELD and "outside the run scope" in foreign.output.problems[0]


# ---- step 2 ---------------------------------------------------------------------------------------------------
def test_rate_versions_never_rewrite_history_and_unknown_stays_unknown():
    early, late = _line("r-early", occurred_at="2026-12-10T00:00:00.000Z"), _line("r-late",
                                                                                  occurred_at="2026-12-16T00:00:00.000Z")
    cap = _capture([early, late, _line("r-noq", quantity=None), _line("r-nometer", meter="seconds")]).output
    pr = _pricing(cap).output
    by = {p["request_id"] if "request_id" in p else p["usage_record_id"]: p for p in pr.priced}
    rows = {r["usage_record_id"]: r for r in pr.priced}
    e = rows[um.usage_record_id(T, "mock", "r-early", "l1")]
    la = rows[um.usage_record_id(T, "mock", "r-late", "l1")]
    assert e["rate"]["version"] == 1 and e["cost"] == "0.200000"  # v2 does not re-price the earlier line
    assert la["rate"]["version"] == 2 and la["cost"] == "0.400000"
    assert e["cost_inr"] == "16.700000" and e["fx"]["fx_id"] == "fx-1"
    noq = rows[um.usage_record_id(T, "mock", "r-noq", "l1")]
    nom = rows[um.usage_record_id(T, "mock", "r-nometer", "l1")]
    assert noq["cost"] == noq["cost_inr"] == "UNKNOWN" and "quantity missing" in noq["reasons"]
    assert nom["cost"] == "UNKNOWN" and nom["rate"] is None  # no invented rate
    # the unknown-quantity USD line makes the USD metered total UNKNOWN (never a partial sum presented as total)
    assert len(pr.unknown_line_ids) == 2 and pr.metered_by_provider == {"mock:USD": "UNKNOWN", "mock:UNKNOWN": "UNKNOWN"}
    assert by and pr.decision == "PRICED"
    # an existing version rewritten with different content is refused (hold)
    tampered = _pricing(cap, rates=(RATE_V1, {**RATE_V1, "rate_per_unit": "0.001"})).output
    assert tampered.decision == "HOLD" and "history rewrite refused" in tampered.problems[0]
    # a rate without a source is never used
    assert um.select_rate([{**RATE_V1, "source_ref": ""}], "mock", "units", AS_OF) is None


def test_inr_conversion_needs_fx_evidence():
    cap = _capture([_line()]).output
    no_fx = _pricing(cap, fx=()).output.priced[0]
    assert no_fx["cost"] == "0.200000" and no_fx["cost_inr"] == "UNKNOWN" and no_fx["known"] is False
    assert any("FX evidence" in r for r in no_fx["reasons"])
    later_fx = _pricing(cap, fx=({**FX, "as_of": "2026-12-11T00:00:00.000Z"},)).output.priced[0]
    assert later_fx["cost_inr"] == "UNKNOWN"  # FX after the usage time is not applied backwards
    inr_rate = {**RATE_V1, "currency": "INR", "rate_per_unit": "0.5"}
    inr = _pricing(cap, rates=(inr_rate,), fx=()).output.priced[0]
    assert inr["cost_inr"] == "50.000000" and inr["fx"] is None


# ---- step 3 ---------------------------------------------------------------------------------------------------
def _dna(cap, pr, target=None):
    return _run("A36", "V4C12", {"capture": cap.model_dump(mode="json"), "pricing": pr.model_dump(mode="json"),
                                 "target": target or {"execution_id": EXE, "task_id": None, "asset_sha256": ASSET}})


def test_cost_dna_reconciles_to_unique_lines_with_failed_visible():
    lines = [_line(), _line(), _line("r2", outcome="FAILED"), _line("r3", execution_id="other-exe", asset_sha256=None),
             _line("r4", quantity=None)]
    cap = _capture(lines).output
    pr = _pricing(cap).output
    res = _dna(cap, pr)
    d = res.output
    assert res.status is ResultStatus.COMPLETED and d.decision == "RECONCILED"
    assert d.by_execution["unique_lines"] == 4 and d.by_execution["reconciled"] is True
    assert d.total_inr == "UNKNOWN" and d.known_total_inr == "50.100000"  # one unknown line: never summed as 0
    assert len(d.failed_line_ids) == 1 and d.by_execution["failed_lines"] == 1
    grp = {g["group"]: g for g in d.by_asset["groups"]}
    assert grp["UNKNOWN"]["lines"] == 1 and grp[ASSET]["lines"] == 3 and grp[ASSET]["total_inr"] == "UNKNOWN"
    assert len(d.target_lines) == 3
    full = _dna(*(lambda c: (c, _pricing(c).output))(_capture([_line(), _line("r2", outcome="FAILED")]).output)).output
    assert full.total_inr == "33.400000" and full.by_execution["groups"][0]["complete"] is True
    # cost DNA over a pricing that does not cover exactly the captured lines holds
    other = _pricing(_capture([_line("zz")]).output).output
    with pytest.raises(ValueError):
        _dna(cap, other)


# ---- step 4 ---------------------------------------------------------------------------------------------------
def _alloc(cap, pr, d, basis, tenant_wide=True, brands=(B, B2), **over):
    return _run("A38", "V4C13", {"scope": SCOPE, "tenant_wide": tenant_wide, "tenant_brands": list(brands),
                                 "basis": basis, "capture": cap.model_dump(mode="json"),
                                 "pricing": pr.model_dump(mode="json"), "dna": d.model_dump(mode="json"), **over})


def _shared_chain(n="10"):
    cap = _capture([_line("own"), _line("shared", brand_id=None, quantity=n)]).output
    pr = _pricing(cap).output
    return cap, pr, _dna(cap, pr).output


def test_allocation_sums_to_source_and_never_double_charges():
    cap, pr, d = _shared_chain("10")  # 10 * 0.002 USD * 83.5 = 1.67 INR shared
    res = _alloc(cap, pr, d, [{"brand_id": B, "weight": "1"}, {"brand_id": B2, "weight": "2"}])
    a = res.output
    assert res.status is ResultStatus.COMPLETED and a.decision == "ALLOCATED" and a.balanced
    shares = {s["brand_id"]: Decimal(s["share_inr"]) for s in a.shares}
    assert sum(shares.values()) == Decimal(a.source_total_inr) == Decimal("1.67")
    assert shares[B] == Decimal("0.556667") and shares[B2] == Decimal("1.113333")  # largest remainder, exact sum
    assert a.shared_line_ids == (um.usage_record_id(T, "mock", "shared", "l1"),)  # the brand's own line is not shared
    dup = _alloc(cap, pr, d, [{"brand_id": B, "weight": "1"}, {"brand_id": B, "weight": "1"}]).output
    assert dup.decision == "HOLD" and any("double charge" in p for p in dup.problems)
    none = _alloc(cap, pr, d, []).output
    assert none.decision == "HOLD" and any("never guessed" in p for p in none.problems)
    empty = _alloc(cap, pr, d, [], basis_from="stored_size", basis_measured_at=AS_OF).output
    assert empty.decision == "HOLD" and any("nothing is stored" in p for p in empty.problems)
    for total, ws in (("1", {"x": "1", "y": "1", "z": "1"}), ("0.000001", {"a": "1", "b": "1"}),
                      ("123.456789", {"a": "0.3", "b": "0.3", "c": "0.4"})):
        r = um.allocate(total, ws)
        assert r["balanced"] and Decimal(r["sum"]) == Decimal(total)
    assert um.allocate("UNKNOWN", {"a": "1"})["shares"] == {"a": "UNKNOWN"}
    own_only = _capture([_line("own")]).output
    pr2 = _pricing(own_only).output
    assert _alloc(own_only, pr2, _dna(own_only, pr2).output, []).output.decision == "NOT_APPLICABLE"


def test_allocation_redacts_other_brands_and_refuses_foreign_brands():
    cap, pr, d = _shared_chain()
    basis = [{"brand_id": B, "weight": "1"}, {"brand_id": B2, "weight": "1"}]
    brand_view = _alloc(cap, pr, d, basis, tenant_wide=False).output
    assert brand_view.others_redacted and [s["brand_id"] for s in brand_view.shares] == [B]
    assert B2 not in json.dumps(brand_view.model_dump(mode="json")["shares"])
    foreign = _alloc(cap, pr, d, [{"brand_id": "brand-of-tenant-b", "weight": "1"}]).output
    assert foreign.decision == "HOLD" and any("outside the tenant" in p for p in foreign.problems)
    cap_u = _capture([_line("shared", brand_id=None, quantity=None)]).output
    pr_u = _pricing(cap_u).output
    unk = _alloc(cap_u, pr_u, _dna(cap_u, pr_u).output, basis).output
    assert unk.source_total_inr == "UNKNOWN" and unk.decision == "HOLD"
    assert all(s["share_inr"] == "UNKNOWN" for s in unk.shares)


# ---- step 5 ---------------------------------------------------------------------------------------------------
INV = {"provider_id": "mock", "invoice_id": "inv-1", "line_id": "1", "revision": 1, "meter": "units",
       "quantity": "100", "amount": "0.2", "currency": "USD", "period_start": "2026-12-01T00:00:00.000Z",
       "period_end": "2026-12-31T00:00:00.000Z", "source": "SYNTHETIC", "synthetic": True}


def _review(entries, lines=None, reviewer="A44"):
    cap = _capture(lines or [_line()]).output
    pr = _pricing(cap).output
    d = _dna(cap, pr).output
    al = _alloc(cap, pr, d, []).output
    impl = _impl("A44", "V4C14")
    inp = {"scope": SCOPE, "execution_id": SELF, "reviewer_role": reviewer, "proposer_roles": ["A38", "A38", "A36",
                                                                                                "A38"],
           "entries": entries, "capture": cap.model_dump(mode="json"), "pricing": pr.model_dump(mode="json"),
           "dna": d.model_dump(mode="json"), "allocation": al.model_dump(mode="json")}
    return impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(inp))


def test_invoice_duplicates_ignored_corrections_retained_discrepancy_escalated():
    ok = _review([INV, dict(INV)]).output  # the same entry twice
    rec = ok.reconciliation
    assert len(rec["duplicates_ignored"]) == 1 and not rec["discrepancies"] and not ok.escalations
    assert ok.decision == "HOLD_FOR_HUMAN_APPROVAL" and rec["auto_resolved"] is False
    corrected = _review([{**INV, "amount": "0.5"}, {**INV, "revision": 2, "amount": "0.2"}]).output
    rc = corrected.reconciliation
    assert len(rc["superseded_retained"]) == 1 and len(rc["effective"]) == 1 and not rc["discrepancies"]
    off = _review([{**INV, "amount": "0.9"}]).output
    assert off.reconciliation["discrepancies"][0]["kind"] == "AMOUNT_MISMATCH"
    esc = off.escalations[0]
    assert esc["owner_role"] == su.BILLING_OWNER == "billing_owner" and esc["status"] == "OPEN"
    assert esc["auto_resolved"] is False and off.reconciliation["routed_to"] == "billing_owner"
    unknown_amount = _review([{**INV, "amount": None}]).output
    assert unknown_amount.reconciliation["discrepancies"][0]["kind"] == "UNKNOWN_AMOUNT"
    with pytest.raises(ValueError):
        _review([INV], reviewer="A38")  # an evidence producer cannot audit its own evidence


# ---- planning + chain + finalize -------------------------------------------------------------------------------
def _params(**over):
    base = {"period_start": "2026-12-01T00:00:00.000Z", "period_end": "2026-12-31T00:00:00.000Z",
            "trace_execution_id": EXE, "allocation_basis": [{"brand_id": B, "weight": "1"},
                                                            {"brand_id": B2, "weight": "3"}], "tenant_wide": True}
    base.update(over)
    return UsageMeteringParams(**base)


def _req(**over):
    return ObjectiveRequest(objective=f"Meter usage and cost DNA for brand {B}", brand_id=B, platform="usage",
                            channel_id="usage", format="usage", usage_metering=_params(**over))


def _ctx(req, lines=None, invoices=None, rates=(RATE_V1, RATE_V2), fx=(FX,)):
    def it(key, value, trust=Trust.SYSTEM):
        return ContextItem(key=key, status=ContextStatus.AVAILABLE, value=value, source="test", trust=trust)

    items = (
        it("channel", {"channels": []}), it("brand_policy", {"version": 0, "rules": []}),
        it("usage_request", up.request_fact(req)), it("as_of", {"utc": AS_OF}),
        it("usage_lines", lines if lines is not None else [_line(), _line("r2", outcome="FAILED"),
                                                           _line("shared", brand_id=None)]),
        it("usage_reservations", {}), it("usage_rates", list(rates)), it("usage_fx", list(fx)),
        it("usage_invoices", invoices if invoices is not None else [{**INV, "amount": "0.9"}]),
        it("tenant_brands", [B, B2]),
    )
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id=T, brand_id=B, property_id=None),
                            actor_id="user:usage-editor", items=items, missing=(), policies=())


def test_w29_plan_routes_five_pinned_steps_and_matches_the_spec(reg):
    req = _req()
    obj = normalize(req)
    assert obj.intent.intent.value == "USAGE_METERING"
    plan = Planner(reg).plan(obj, _ctx(req))
    assert plan.workflow_id == "W29" and validate_plan(plan, reg).valid
    assert [(s.role_id, s.capability_id) for s in plan.steps] == [
        ("A38", "V4C10"), ("A38", "V4C11"), ("A36", "V4C12"), ("A38", "V4C13"), ("A44", "V4C14")]
    assert all(s.disposition is StepDisposition.EXECUTE and s.max_units == 0 for s in plan.steps)
    assert {k: v for k, v in STEP_CAPABILITY.items() if k[0] == "W29"} == {
        ("W29", 1): "V4C10", ("W29", 2): "V4C11", ("W29", 4): "V4C13"}
    s1 = plan.steps[0]
    assert any(r.capability_id in ("V4C11", "V4C13") and "step pin" in r.reason for r in s1.routing.rejected)
    wf = reg.workflows["W29"]
    assert tuple(st.gate for st in wf.steps) == su.W29_GATES == tuple(s.gate for s in plan.steps)
    assert wf.exceptions == su.W29_EXCEPTIONS
    assert "creator cannot approve itself (R16-02)" in plan.approval.reasons
    assert plan.spend["real_spend_cap"] == 0
    with pytest.raises(ValidationError):
        ObjectiveRequest(objective="xxxxx", brand_id=B, platform="whatsapp", channel_id="c", usage_metering=_params())
    with pytest.raises(ValidationError):
        _params(period_end="2026-11-01T00:00:00.000Z")


class FakeConn:
    def __init__(self, log):
        self.log = log

    def execute(self, stmt, params=None):
        self.log.append((str(stmt), params))
        return []


class FakeBrain:
    def __init__(self):
        self.inserts: list = []
        log = self.inserts

        class DB:
            @contextmanager
            def scoped(self, t, b=None):
                yield FakeConn(log)

        self.db = DB()


ROW = {"execution_id": SELF, "tenant_id": T, "brand_id": B, "correlation_id": "c", "property_id": None,
       "actor_id": "user:usage-editor"}


def _chain(reg, req, **ctx_over):
    ctx = _ctx(req, **ctx_over)
    plan = Planner(reg).plan(normalize(req), ctx)
    prior: dict = {}
    for s in plan.steps:
        impl = reg.implementation(s.role_id, s.capability_id, "W29")
        inputs = up.w29_inputs(plan, s, ctx, prior, SELF)
        res = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(inputs))
        prior[s.step_id] = res.output.model_dump(mode="json")
        if res.status is ResultStatus.HELD:
            return plan, prior, res
    return plan, prior, None


def test_w29_chain_and_finalize(reg):
    plan, prior, held = _chain(reg, _req())
    assert held is None
    assert prior["s4"]["decision"] == "ALLOCATED" and prior["s4"]["balanced"] is True
    brain = FakeBrain()
    st, fields, detail = up.finalize_w29(brain, ROW, plan, prior)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and res["kind"] == "usage_metering" and res["spend_committed"] is False
    assert res["published"] is False and res["synthetic"] is True and len(res["escalations"]) == 1
    sqls = [s for s, _ in brain.inserts]
    assert any("INSERT INTO usage_escalations" in s for s in sqls) and any("INSERT INTO approvals" in s for s in sqls)
    appr = next(p for s, p in brain.inserts if "INSERT INTO approvals" in s)
    assert appr["au"] == "user:usage-editor" and appr["h"] == res["payload_sha256"] and appr["l"] == "sandbox_review"
    esc = next(p for s, p in brain.inserts if "usage_escalations" in s)
    assert esc["o"] == "billing_owner" and json.loads(esc["d"])["kind"] == "AMOUNT_MISMATCH"
    assert "Nothing was reserved, paid, committed or resolved automatically" in res["payload"]
    assert detail["escalations"] == 1
    bad = {**prior, "s3": {**prior["s3"], "dna_sha256": "0" * 64}}
    st2, f2, _ = up.finalize_w29(FakeBrain(), ROW, plan, bad)
    assert st2 == "HELD" and "hash chain" in f2["failure"]["message"]
    # a conflicting line stops the run at step 1 (hold the affected lane; nothing priced or approved)
    _, prior3, held3 = _chain(reg, _req(), lines=[_line(), _line(quantity="1")])
    assert held3 is not None and set(prior3) == {"s1"} and prior3["s1"]["decision"] == "HOLD"
    # on approval: recorded only; escalations stay open for the billing owner
    out = up.on_usage_decision({"result": res}, "actor-x", "GO")
    assert out == {"approved": True, "approver_id": "actor-x", "open_escalations": 1, "spend_committed": False,
                   "applied": False}


def test_usage_summary_matches_the_api_model(reg):
    from brain_nexus.sandbox import models as m
    from brain_nexus.sandbox.usage_router import usage_summary

    plan, prior, _ = _chain(reg, _req())
    _, fields, _ = up.finalize_w29(FakeBrain(), ROW, plan, prior)
    steps = [{"step_id": s.step_id, "capability_id": s.capability_id, "output": prior[s.step_id]} for s in plan.steps]
    view = {"execution_id": SELF, "status": "AWAITING_APPROVAL", "spec_workflow_id": "W29", "approval_id": "a1",
            "result": fields["result"], "failure": None, "steps": steps, "created_at": AS_OF,
            "objective": _req().model_dump(mode="json")}
    summary = usage_summary(view, "PENDING")
    assert not wire_errors(summary)
    out = m.UsageRunResult.model_validate(summary)
    assert out.unique_lines == 3 and out.failed_lines == 1 and out.escalations[0].owner_role == "billing_owner"
    assert out.cost_dna_reconciled is True and out.allocation_balanced is True and out.spend_committed is False
    _, prior2, held = _chain(reg, _req(), lines=[_line(), _line(quantity="1")])
    view2 = {"execution_id": SELF, "status": "HELD", "spec_workflow_id": "W29", "approval_id": None, "result": None,
             "failure": {"failure_class": "POLICY_HOLD", "message": held.warnings[0]},
             "steps": [{"step_id": k, "output": v} for k, v in prior2.items()], "created_at": None,
             "objective": _req().model_dump(mode="json")}
    out2 = m.UsageRunResult.model_validate(usage_summary(view2))
    assert out2.conflicts == 1 and out2.problems and out2.total_inr is None
