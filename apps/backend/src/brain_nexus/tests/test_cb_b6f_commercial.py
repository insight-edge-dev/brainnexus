"""Batch 6 lane F: W31-W33 commercial (sandbox calculations, PENDING_OWNER inputs) and W34 certification
preparation. Every handler gate as a negative test, the planner's step pins and routing, the sealed hash chain and
the production-gate invariants (synthetic evidence rejected, T47/T50/T51 never passed). Pure tests: no Postgres,
no Temporal, no network, no provider.
"""

from __future__ import annotations

import hashlib
import hmac

import pytest

from brain_nexus.agents.central_brain import skills_b6f_commercial as sc
from brain_nexus.agents.central_brain.planner import B6F_PLATFORM, STEP_CAPABILITY, Planner
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.agents.central_brain.skills_analytics import chain_ok
from brain_nexus.config import commercial_pending as cp
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

AS_OF = "2026-12-20T12:00:00.000Z"
T, B = "tenant-a", "brand-f31"
SCOPE = {"tenant_id": T, "brand_id": B, "property_id": None}
KEY = "sandbox-test-key-not-a-secret"
FIXTURE_PLANS = sc.OwnerConfig(source="SYNTHETIC_FIXTURE", values={
    "plans": {"fixture-plan": {"period_unit_cap": 10, "grace_days": 3}}})


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        raise AssertionError("no provider use expected")


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _run(role, cap, inp):
    impl = next(i for i in sc.B6F_COMMERCIAL_IMPLEMENTATIONS if (i.role_id, i.capability_id) == (role, cap))
    out = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(inp)).output
    assert out.synthetic is True and out.applied is False and out.published is False
    return out


def _rows(out, key, value):
    return [r for r in out.rows if r.get(key) == value]


# ---- W31 ---------------------------------------------------------------------------------------------
def test_w31_s1_cap_per_request_expiry_grace_and_pending_owner():
    assert cp.PLAN_CATALOG is None and cp.PAYMENT_GATEWAY is None and cp.INVOICE_POLICY is None
    reqs = [{"request_id": f"r{i}", "units": 4, "at": f"2026-12-20T1{i}:00:00.000Z"} for i in range(3)]
    sub = {"plan_id": "fixture-plan", "status": "active", "expires_at": "2027-01-01T00:00:00.000Z"}
    # PENDING_OWNER: no catalog -> every request HOLDS, nothing calculated
    out = _run("A02", "V4C19", {"scope": SCOPE, "as_of": AS_OF, "plan_catalog": cp.PLAN_CATALOG,
                                "subscription": sub, "requests": reqs})
    assert out.status == "PENDING_OWNER" and {r["decision"] for r in out.rows} == {"HOLD"}
    # an owner configuration without an approval reference also holds
    unapproved = sc.OwnerConfig(source="OWNER_CONFIG", values=FIXTURE_PLANS.values).model_dump()
    out = _run("A02", "V4C19", {"scope": SCOPE, "as_of": AS_OF, "plan_catalog": unapproved,
                                "subscription": sub, "requests": reqs})
    assert out.status == "PENDING_OWNER"
    # synthetic fixture: the cap is enforced per server request (4 + 4 <= 10, the third exceeds)
    fx = FIXTURE_PLANS.model_dump()
    out = _run("A02", "V4C19", {"scope": SCOPE, "as_of": AS_OF, "plan_catalog": fx, "subscription": sub,
                                "requests": reqs})
    assert [r["decision"] for r in out.rows] == ["ALLOW_SANDBOX", "ALLOW_SANDBOX", "DENY_CAP"]
    # expired: billable denied; non-billable allowed
    exp = {**sub, "status": "expired", "expires_at": "2026-12-19T00:00:00.000Z"}
    out = _run("A02", "V4C19", {"scope": SCOPE, "as_of": AS_OF, "plan_catalog": fx, "subscription": exp,
                                "requests": reqs[:1] + [{**reqs[1], "billable": False}]})
    assert [r["decision"] for r in out.rows] == ["DENY_EXPIRED", "ALLOW_SANDBOX"]
    # approved grace within the catalog's grace days -> allowed; outside the grace window -> denied
    out = _run("A02", "V4C19", {"scope": SCOPE, "as_of": AS_OF, "plan_catalog": fx,
                                "subscription": {**exp, "grace_approval_ref": "approval:fixture"},
                                "requests": reqs[:1]})
    assert out.rows[0]["decision"] == "ALLOW_SANDBOX" and out.rows[0]["grace"] is True
    late = {**exp, "expires_at": "2026-12-01T00:00:00.000Z", "grace_approval_ref": "approval:fixture"}
    out = _run("A02", "V4C19", {"scope": SCOPE, "as_of": AS_OF, "plan_catalog": fx, "subscription": late,
                                "requests": reqs[:1]})
    assert out.rows[0]["decision"] == "DENY_EXPIRED"


def _hook(eid, kind="payment.captured", at="2026-12-20T11:59:00.000Z", sign=True, tenant=T, payload=None):
    body = payload or f"{eid}:{kind}:{tenant}"
    sig = hmac.new(KEY.encode(), body.encode(), hashlib.sha256).hexdigest() if sign else None
    return {"event_id": eid, "kind": kind, "tenant_id": tenant, "amount_units": 5, "sent_at": at, "payload": body,
            "signature": sig}


def test_w31_s2_unsigned_duplicate_replay_rejected_pending_never_mints():
    hooks = [_hook("e1"), _hook("e1"), _hook("e2", sign=False), _hook("e3", kind="payment.pending"),
             _hook("e4", at="2026-12-20T10:00:00.000Z"), _hook("e5", tenant="tenant-b"),
             {**_hook("e6"), "signature": "0" * 64}]
    # PENDING_OWNER gateway: nothing processed
    out = _run("A45", "V4C20", {"scope": SCOPE, "as_of": AS_OF, "gateway": None, "webhooks": hooks,
                                "prior_sha256": None})
    assert out.status == "PENDING_OWNER" and all(r["decision"] == "HOLD" for r in out.rows)
    # an approved owner gateway is still not verifiable in the sandbox (no real secret): holds
    owner = {"source": "OWNER_CONFIG", "approval_ref": "approval:x", "values": {"replay_tolerance_s": 300}}
    out = _run("A45", "V4C20", {"scope": SCOPE, "as_of": AS_OF, "gateway": owner, "signing_key": KEY,
                                "webhooks": hooks, "prior_sha256": None})
    assert out.status == "PENDING_OWNER"
    fx = {"source": "SYNTHETIC_FIXTURE", "values": {"replay_tolerance_s": 300}}
    out = _run("A45", "V4C20", {"scope": SCOPE, "as_of": AS_OF, "gateway": fx, "signing_key": KEY,
                                "webhooks": hooks, "prior_sha256": None})
    d = {}
    for r in out.rows:
        d.setdefault(r["event_id"], []).append(r["decision"])
    assert d["e1"] == ["MINT_PROPOSED", "DUPLICATE_IGNORED"]
    assert d["e2"] == ["REJECTED_UNSIGNED"] and d["e6"] == ["REJECTED_UNSIGNED"]
    assert d["e3"] == ["NO_CREDIT"] and d["e4"] == ["REJECTED_REPLAY"] and d["e5"] == ["REJECTED_SCOPE"]
    assert all(r["credit_minted"] == 0 for r in out.rows)
    # replay safe: the same batch gives the same sealed record
    again = _run("A45", "V4C20", {"scope": SCOPE, "as_of": AS_OF, "gateway": fx, "signing_key": KEY,
                                  "webhooks": hooks, "prior_sha256": None})
    assert again.sha256 == out.sha256


def test_w31_s3_invoice_immutable_scoped_lifecycle_deterministic():
    inv = [{"invoice_id": "i1", "tenant_id": T, "issued": True, "content_sha256": "a" * 64},
           {"invoice_id": "i2", "tenant_id": T, "issued": False, "content_sha256": "b" * 64},
           {"invoice_id": "x9", "tenant_id": "tenant-b", "issued": True, "content_sha256": "c" * 64}]
    changes = [{"invoice_id": "i1", "new_content_sha256": "d" * 64}, {"invoice_id": "i2", "new_content_sha256": "e" * 64},
               {"invoice_id": "x9", "new_content_sha256": "f" * 64}]
    life = [{"event_id": "l2", "kind": "expiry", "effective_at": "2026-12-15T00:00:00.000Z"},
            {"event_id": "l1", "kind": "downgrade", "effective_at": "2026-12-10T00:00:00.000Z", "to_plan_id": "p-s"},
            {"event_id": "l3", "kind": "renewal", "effective_at": "2027-01-10T00:00:00.000Z"}]
    base = {"scope": SCOPE, "as_of": AS_OF, "invoice_policy": None, "invoices": inv, "changes": changes,
            "prior_sha256": "0" * 64}
    out = _run("A44", "V4C21", {**base, "lifecycle": life})
    assert out.status == "PENDING_OWNER"
    assert {r["invoice_id"] for r in out.rows if "invoice_id" in r} == {"i1", "i2"}  # never another tenant's
    dec = {r["change_for"]: r["decision"] for r in out.rows if "change_for" in r}
    assert dec == {"i1": "REJECTED_IMMUTABLE", "i2": "DRAFT_REVISION_PROPOSED", "x9": "REJECTED_NOT_VISIBLE"}
    lc = [r for r in out.rows if "lifecycle_event" in r]
    assert [(r["lifecycle_event"], r["decision"]) for r in lc] == [
        ("l1", "APPLIED_IN_CALCULATION"), ("l2", "APPLIED_IN_CALCULATION"), ("l3", "SCHEDULED")]
    assert lc[1]["state"] == "expired" and lc[1]["plan_id"] == "p-s"
    shuffled = _run("A44", "V4C21", {**base, "lifecycle": list(reversed(life))})
    assert shuffled.rows == out.rows  # input order never changes the outcome


# ---- W32 ---------------------------------------------------------------------------------------------
def test_w32_s1_config_only_restricted_held_no_auto_publish():
    out = _run("A02", "V4C22", {"scope": SCOPE, "niche_config": {"niche_id": "n1", "auto_publish": True,
                                                                 "custom_code": "x"},
                                "lanes": [{"lane_id": "l1", "platform": "youtube", "verified": True},
                                          {"lane_id": "l2", "platform": "x", "restricted": True, "verified": True},
                                          {"lane_id": "l3", "platform": "telegram"}]})
    assert any("custom_code" in f for f in out.findings) and any("auto_publish" in f for f in out.findings)
    assert [r["decision"] for r in out.rows] == ["CONFIGURED_PROPOSAL", "HELD", "HELD"]
    assert all(r["auto_publish"] is False for r in out.rows) and out.status == "HELD"


def test_w32_s2_cross_tenant_revocation_and_fairness():
    ok = {"scope": SCOPE, "prior_sha256": None, "probes": [
        {"probe_id": "p1", "actor_tenant": T, "target_tenant": "tenant-b", "surface": s, "observed": "DENIED"}
        for s in ("api", "export", "sse")],
        "revocations": [{"grant_id": "g1", "revoked_at": "2026-12-20T10:00:00.000Z",
                         "last_access_at": "2026-12-20T09:00:00.000Z"}],
        "usage": [{"tenant_id": T, "used_units": 10, "quota_units": 10}, {"tenant_id": "tenant-b", "used_units": 1,
                                                                         "quota_units": 10}]}
    out = _run("A46", "V4C23", ok)
    assert out.status == "SANDBOX_CALCULATED" and not out.findings
    bad = {**ok, "probes": [{**ok["probes"][2], "observed": "ALLOWED"}],
           "revocations": [{**ok["revocations"][0], "last_access_at": "2026-12-20T11:00:00.000Z"}],
           "usage": [ok["usage"][0], {**ok["usage"][1], "halted": True}]}
    out = _run("A46", "V4C23", bad)
    assert out.status == "P0_OPEN" and len([f for f in out.findings if "sse" in f or "revocation" in f
                                            or "halted" in f]) == 3
    out = _run("A46", "V4C23", {**ok, "probes": []})
    assert out.status == "NOT_GREEN"  # isolation unobserved is never green


def test_w32_s3_no_cross_client_export_legal_hold_rights():
    out = _run("A46", "V4C24", {"scope": SCOPE, "as_of": AS_OF, "prior_sha256": None,
                                "exports": [{"request_id": "x1", "requester_tenant": T, "subject_tenant": T,
                                             "assets": ["a1", "a2", "a3"]},
                                            {"request_id": "x2", "requester_tenant": T, "subject_tenant": "tenant-b",
                                             "assets": ["b1"]}],
                                "deletions": [{"record_id": "d1"}, {"record_id": "d2", "legal_hold": True},
                                              {"record_id": "d3", "retention_until": "2027-06-01T00:00:00.000Z"}],
                                "provider_rights": [{"asset_id": "a1", "export_allowed": True},
                                                    {"asset_id": "a2", "export_allowed": False}]})
    x = {r["export"]: r for r in out.rows if "export" in r}
    assert x["x2"]["decision"] == "DENIED_CROSS_CLIENT" and x["x1"]["assets"] == ["a1"]
    assert x["x1"]["excluded_rights_unknown_or_denied"] == ["a2", "a3"]
    d = {r["deletion"]: r["decision"] for r in out.rows if "deletion" in r}
    assert d == {"d1": "DELETION_PROPOSED", "d2": "HELD_LEGAL_HOLD", "d3": "SCHEDULED_AFTER_RETENTION"}
    assert all(r["deleted"] is False for r in out.rows if "deletion" in r) and out.status == "HELD"


# ---- W33 ---------------------------------------------------------------------------------------------
def test_w33_s1_unknown_not_green_private_hidden_actions_gated():
    other = {**SCOPE, "brand_id": "brand-other"}
    out = _run("A04", "V4C25", {"scope": SCOPE, "metrics": [
        {"metric_id": "m1", "value": None, "observed_status": "GREEN", "visibility": "public"},
        {"metric_id": "m2", "value": 3.0, "observed_status": "GREEN", "visibility": "private"},
        {"metric_id": "m3", "value": 1.0, "observed_status": "GREEN", "visibility": "public"}],
        "actions": [{"action_id": "a1", "actor_authenticated": True, "actor_scope": SCOPE, "target_scope": SCOPE},
                    {"action_id": "a2", "actor_authenticated": False, "actor_scope": SCOPE, "target_scope": SCOPE},
                    {"action_id": "a3", "actor_authenticated": True, "actor_scope": SCOPE, "target_scope": other}]})
    m = {r["metric_id"]: r for r in out.rows if "metric_id" in r}
    assert m["m1"]["status"] == "UNKNOWN" and m["m2"]["value"] is None and m["m2"]["public_bible"] is False
    a = {r["action_id"]: r["decision"] for r in out.rows if "action_id" in r}
    assert a == {"a1": "REVIEW_REQUESTED", "a2": "DENIED", "a3": "DENIED"}
    assert all(r["executed"] is False for r in out.rows if "action_id" in r) and out.status == "NOT_GREEN"


def test_w33_s2_client_view_hides_costs_and_other_brands():
    recs = [{"record_id": "r1", "brand_id": B, "label": "runs", "value": 2.0, "supplier_cost": 9.0},
            {"record_id": "r2", "brand_id": "brand-other", "label": "runs", "value": 5.0, "supplier_cost": 1.0},
            {"record_id": "r3", "brand_id": B, "label": "runs", "value": None}]
    out = _run("A37", "V4C26", {"scope": SCOPE, "viewer": "client", "records": recs, "decision_actions": ["hold-1"],
                                "prior_sha256": None})
    assert all("supplier_cost" not in r for r in out.rows) and "r2" not in str(out.rows)
    agg = next(r for r in out.rows if r.get("aggregate"))
    assert agg["value"] == 2.0 and agg["missing"] == 1 and agg["scoped_before_aggregation"] is True
    assert _rows(out, "audit", "hold-1")[0]["executed"] is False
    team = _run("A37", "V4C26", {"scope": SCOPE, "viewer": "team", "records": recs, "prior_sha256": None})
    assert _rows(team, "record_id", "r1")[0]["supplier_cost"] == 9.0 and "r2" not in str(team.rows)


def test_w33_s3_independent_regression_before_promotion():
    c = {"baseline_units": 10.0, "candidate_units": 8.0, "proposed_by": "A40"}
    out = _run("A40", "V4C27", {"scope": SCOPE, "prior_sha256": None, "candidates": [
        {**c, "candidate_id": "c1", "independent_regression": "PASS", "regression_run_by": "qa-suite"},
        {**c, "candidate_id": "c2", "independent_regression": "PASS", "regression_run_by": "A40"},
        {**c, "candidate_id": "c3", "independent_regression": "FAIL", "regression_run_by": "qa-suite"},
        {**c, "candidate_id": "c4", "independent_regression": None}]})
    d = {r["candidate_id"]: r["decision"] for r in out.rows}
    assert d == {"c1": "PROMOTION_PROPOSED", "c2": "HELD_NO_INDEPENDENT_REGRESSION", "c3": "REVERT_PROPOSED",
                 "c4": "HELD_NO_INDEPENDENT_REGRESSION"}
    assert all(r["promoted"] is False for r in out.rows)


# ---- W34 ---------------------------------------------------------------------------------------------
def test_w34_s1_t49_orphans_silent_changes_rollback():
    out = _run("A03", "V4C30", {"scope": SCOPE, "known_ids": ["T49", "W34", "ADR-0017"], "decisions": [
        {"decision_id": "d1", "mapped_to": ["T49", "ADR-0017"], "changed": True, "change_record": "cr-1",
         "rollback_tested": True},
        {"decision_id": "d2", "mapped_to": ["T99"], "rollback_tested": True},
        {"decision_id": "d3", "mapped_to": ["W34"], "changed": True},
        {"decision_id": "d4", "mapped_to": []}]})
    r = {x["decision_id"]: x for x in out.rows}
    assert r["d1"]["closed_in_preparation"] is True
    assert "orphan ids ['T99']" in r["d2"]["problems"]
    assert r["d3"]["problems"] == ["silent change (no change record)", "rollback not tested"]
    assert "unmapped" in r["d4"]["problems"]
    assert out.status == "HELD" and any("PENDING independent human" in h for h in out.holds)


@pytest.mark.parametrize("gate", sc.GATES)
def test_w34_gates_synthetic_rejected_never_passed(gate):
    out = _run("A44", "V4C28", {"scope": SCOPE, "gate": gate, "prior_sha256": "1" * 64,
                                "checklist": ["release_sha", "rollback_plan", "staging_p0"],
                                "evidence": [{"item": "release_sha", "ref": "git:abc", "kind": "manual",
                                              "synthetic": False},
                                             {"item": "rollback_plan", "ref": "x", "kind": "synthetic",
                                              "synthetic": True},
                                             {"item": "staging_p0", "ref": "y", "kind": "staging_actual",
                                              "synthetic": True}]})
    st = {r["item"]: r["status"] for r in out.rows if "item" in r}
    assert st == {"release_sha": "CANDIDATE_PENDING_INDEPENDENT_REVIEW", "rollback_plan": "REJECTED_SYNTHETIC",
                  "staging_p0": "REJECTED_SYNTHETIC"}
    final = out.rows[-1]
    assert final == {"gate": gate, "gate_status": "PENDING", "release_authorized": False, "live_label": False}
    assert all(r.get("accepted") in (None, False) for r in out.rows)
    assert out.status == "HELD" and out.step == sc.GATE_STEP[gate]


def test_w34_s6_t48_no_public_billing():
    out = _run("A44", "V4C29", {"scope": SCOPE, "prior_sha256": None,
                                "commercial_gates": [{"gate_id": "W31", "status": "VERIFIED", "evidence_synthetic": True},
                                                     {"gate_id": "W32", "status": "PENDING",
                                                      "evidence_synthetic": False}],
                                "authorized_client_scopes": ["c1"], "requested_client_scopes": ["c1", "c2"]})
    assert out.rows[0]["status"] == "REJECTED_SYNTHETIC"
    assert out.rows[-1] == {"public_billing": False, "certified": False, "client_scopes_held": ["c2"]}
    assert out.status == "HELD"


# ---- planner / registry / chain ------------------------------------------------------------------------
@pytest.mark.parametrize("wf", ["W31", "W32", "W33", "W34"])
def test_every_step_routes_to_its_pinned_capability(reg, wf):
    planner = Planner(reg)
    for st in reg.workflows[wf].steps:
        d = planner.route(wf, st.index, st.owner_id, B6F_PLATFORM[wf])
        assert d.authorized and d.capability_id == STEP_CAPABILITY[(wf, st.index)], (wf, st.index)
        impl = reg.implementation(st.owner_id, d.capability_id, wf)
        assert impl is not None and not impl.uses_provider
        assert reg.is_mapped(st.owner_id, d.capability_id, wf)


def test_w34_chain_is_sealed_and_linked():
    outs = [_run("A03", "V4C30", {"scope": SCOPE, "known_ids": ["T49"],
                                  "decisions": [{"decision_id": "d1", "mapped_to": ["T49"], "rollback_tested": True}]})]
    for g in sc.GATES:
        outs.append(_run("A44", "V4C28", {"scope": SCOPE, "gate": g, "checklist": ["x"],
                                          "prior_sha256": outs[-1].sha256}))
    outs.append(_run("A44", "V4C29", {"scope": SCOPE, "commercial_gates": [], "prior_sha256": outs[-1].sha256}))
    dumped = [o.model_dump(mode="json") for o in outs]
    assert chain_ok(dumped)
    dumped[2]["rows"] = ({"gate": "T47", "gate_status": "PASSED"},)
    assert not chain_ok(dumped)  # a tampered gate record breaks the chain
    assert all(o["status"] in ("HELD", "NOT_GREEN") for o in dumped)


def test_tools_inside_role_allowlist_and_no_unmapped_triples(reg):
    for i in sc.B6F_COMMERCIAL_IMPLEMENTATIONS:
        assert set(i.tools) <= set(reg.agents[i.role_id].allowed_tools)
        assert all((i.role_id, i.capability_id, w) in reg.mappings for w in i.workflows)
        assert reg.executable_pair(i.role_id, i.capability_id)
