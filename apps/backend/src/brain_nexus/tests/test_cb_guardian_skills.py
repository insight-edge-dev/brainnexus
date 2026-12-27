"""Central Brain W27 (NEXUS Guardian & business continuity) and W28 (digital asset & provider lifecycle), Batch 5
lane E: every step handler and gate (as negative tests), the planner's step pins, the full chain through the step
input builder and finalize against a fake brain, and the read-only backup reader. Pure tests (no Postgres, no
Temporal, no network, no provider).
"""

from __future__ import annotations

import hashlib
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from brain_nexus.agents.central_brain import guardian_pipeline as gp
from brain_nexus.agents.central_brain import skills_guardian as sg
from brain_nexus.agents.central_brain.contracts import (
    GUARDIAN_ERROR_KINDS,
    ContextItem,
    ContextStatus,
    ExecutionContext,
    GuardianParams,
    IntentKind,
    ObjectiveRequest,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.credit_client import health_of
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import STEP_CAPABILITY, Planner, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.connectors.provider_types import ErrorKind
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

AS_OF = "2026-12-19T12:00:00.000Z"
T, B = "tenant-a", "brand-g27"
SELF = "44444444-4444-4444-8444-444444444444"
SCOPE = {"tenant_id": T, "brand_id": B, "property_id": None}
OK_WD = {"status": "OK", "reason": "current", "services": [
    {"service_id": "api", "scope": "global", "state": "OK", "last_heartbeat_at": AS_OF},
    {"service_id": "db", "scope": "global", "state": "OK", "last_heartbeat_at": AS_OF}], "open_incidents": []}
OK_BACKUP = {"status": "OK", "reason": "checksums verified", "latest_backup_id": "20261219T125734Z", "files": []}


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        raise AssertionError("no provider use expected in Guardian steps")


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _impl(role, cap):
    return next(i for i in IMPLEMENTATIONS if (i.role_id, i.capability_id) == (role, cap))


def _run(role, cap, inp):
    impl = _impl(role, cap)
    return impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(inp)).output


def ev(eid, kind, provider="openai", key=None, at="2026-12-19T11:00:00.000Z", **over):
    return {"event_id": eid, "provider_id": provider, "kind": kind, "idempotency_key": key or f"idem-{eid}-0001",
            "observed_at": at, **over}


def _req(workflow, **params):
    gpar = GuardianParams(workflow=workflow, trigger="scheduled_check", **params)
    return ObjectiveRequest(objective=f"Guardian {workflow} check for brand {B}", brand_id=B, platform="guardian",
                            channel_id="guardian", format=workflow.lower(), guardian=gpar)


def _ctx(req, wd=OK_WD, backup=OK_BACKUP, wallet=None, credits=None):
    items = [
        ContextItem(key="channel", status=ContextStatus.AVAILABLE, value={"channels": []}, source="config",
                    trust=Trust.SYSTEM),
        ContextItem(key="brand_policy", status=ContextStatus.AVAILABLE, value={"version": 0, "rules": []},
                    source="db", trust=Trust.SYSTEM),
        ContextItem(key="guardian_request", status=ContextStatus.AVAILABLE, value=gp.request_fact(req),
                    source="request", trust=Trust.UNTRUSTED),
        ContextItem(key="as_of", status=ContextStatus.AVAILABLE, value={"utc": AS_OF}, source="clock",
                    trust=Trust.SYSTEM),
        ContextItem(key="watchdog_state", status=ContextStatus.AVAILABLE, value=wd, source="wd", trust=Trust.SYSTEM),
        ContextItem(key="backup_state", status=ContextStatus.AVAILABLE, value=backup, source="bk", trust=Trust.SYSTEM),
        ContextItem(key="credit_wallet", status=ContextStatus.AVAILABLE if wallet else ContextStatus.MISSING,
                    value=wallet, source="db", trust=Trust.SYSTEM),
        *([ContextItem(key="credit_client", status=ContextStatus.AVAILABLE, value=credits, source="db", trust=Trust.SYSTEM)] if credits else []),
    ]
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id=T, brand_id=B, property_id=None),
                            actor_id="user:ops", items=tuple(items), missing=(), policies=())


def _chain(reg, req, **ctx_over):
    ctx = _ctx(req, **ctx_over)
    plan = Planner(reg).plan(normalize(req), ctx)
    assert validate_plan(plan, reg).valid
    prior: dict = {}
    for s in plan.steps:
        assert s.disposition is StepDisposition.EXECUTE
        impl = reg.implementation(s.role_id, s.capability_id, plan.workflow_id)
        rt = FakeRT(impl.tools)
        res = impl.handler(rt, impl.input_model.model_validate(gp.step_inputs(plan, s, ctx, prior, SELF)))
        assert set(rt.used) <= set(s.allowed_tools)
        prior[s.step_id] = impl.output_model.model_validate(res.output.model_dump(mode="json")).model_dump(mode="json")
    return plan, prior


class FakeConn:
    def __init__(self, log):
        self.log = log

    def execute(self, stmt, params=None):
        self.log.append(params)


class FakeBrain:
    def __init__(self):
        self.inserts: list = []
        log = self.inserts

        class DB:
            @contextmanager
            def scoped(self, t, b=None):
                yield FakeConn(log)

        self.db = DB()


def _row(req):
    return {"execution_id": SELF, "tenant_id": T, "brand_id": B, "correlation_id": "c", "property_id": None,
            "actor_id": "user:ops", "objective": req.model_dump(mode="json")}


# ---- contract, vocabulary and planning ---------------------------------------------------------------------
def test_guardian_contract_vocabulary_and_shape():
    assert set(GUARDIAN_ERROR_KINDS) == {k.value for k in ErrorKind}  # the shared provider_types vocabulary
    with pytest.raises(ValidationError):  # W28 evidence in a W27 request
        GuardianParams(workflow="W27", trigger="scheduled_check", assets=[{"asset_id": "d1", "kind": "domain"}])
    with pytest.raises(ValidationError):  # W27 evidence in a W28 request
        GuardianParams(workflow="W28", trigger="scheduled_check", provider_events=[ev("e1", "server_error")])
    with pytest.raises(ValidationError):  # unknown error kind
        GuardianParams(workflow="W27", trigger="scheduled_check", provider_events=[ev("e1", "teapot")])
    with pytest.raises(ValidationError):  # duplicate ids
        GuardianParams(workflow="W27", trigger="scheduled_check",
                       provider_events=[ev("e1", "server_error"), ev("e1", "rate_limited")])
    with pytest.raises(ValidationError):  # platform 'guardian' only with a guardian request
        ObjectiveRequest(objective="x guardian", brand_id=B, platform="guardian", channel_id="guardian")


def test_w27_w28_plans_pin_every_step_to_its_v4c_capability(reg):
    for wf, n, intent in (("W27", 5, IntentKind.BUSINESS_CONTINUITY), ("W28", 4, IntentKind.ASSET_LIFECYCLE)):
        req = _req(wf)
        obj = normalize(req)
        assert obj.intent.intent is intent
        plan = Planner(reg).plan(obj, _ctx(req))
        assert plan.workflow_id == wf and len(plan.steps) == n and validate_plan(plan, reg).valid
        for s in plan.steps:
            assert s.capability_id == STEP_CAPABILITY[(wf, s.workflow_step_index)]
            assert s.disposition is StepDisposition.EXECUTE
        assert plan.spend["real_spend_cap"] == 0 and plan.approval.required
    pairs = {(i.role_id, i.capability_id) for i in sg.W27_IMPLEMENTATIONS + sg.W28_IMPLEMENTATIONS}
    assert pairs == {("A47", "V4C01"), ("A45", "V4C02"), ("A47", "V4C03"), ("A03", "V4C04"), ("A47", "V4C05"),
                     ("A45", "V4C06"), ("A45", "V4C07"), ("A46", "V4C08"), ("A63", "V4C09")}
    assert pairs <= SANDBOX_EXECUTION_POLICY


# ---- W27 -------------------------------------------------------------------------------------------------
def _s1(events):
    return _run("A47", "V4C01", {"scope": SCOPE, "as_of": AS_OF, "events": events})


def test_w27_s1_quota_no_retry_retry_after_and_ambiguous_never_duplicates():
    out = _s1([ev("q", "quota_exhausted", http_status=429),
               ev("r", "rate_limited", "anthropic", retry_after_s=30, http_status=429),
               ev("r2", "rate_limited", "anthropic", key="idem-r2-xxxx"),
               ev("t", "read_timeout", "gemini", key="idem-shared-1", at="2026-12-19T10:00:00.000Z"),
               ev("t2", "server_error", "gemini", key="idem-shared-1"),  # the same logical request again
               ev("p", "server_error", "gemini", charge="POSSIBLE"),
               ev("a", "authentication", "mistral")])
    by = {r.event_id: r for r in out.rows}
    assert by["q"].decision == "NO_RETRY" and not by["q"].retryable and "cannot retry" in by["q"].reason
    assert by["r"].decision == "RETRY_AFTER" and by["r"].retry_not_before == "2026-12-19T11:00:30.000Z"
    assert by["r2"].decision == "RETRY_BACKOFF"
    assert by["t"].decision == "RECONCILE_NO_RETRY" and not by["t"].retryable
    assert by["t2"].decision == "DUPLICATE_SUPPRESSED" and not by["t2"].retryable
    assert by["p"].decision == "RECONCILE_NO_RETRY"  # an uncertain charge is never retryable, whatever the kind
    assert by["a"].decision == "NO_RETRY"
    states = {p.provider_id: p.state for p in out.providers}
    assert states == {"openai": "QUOTA_EXHAUSTED", "anthropic": "RATE_LIMITED", "gemini": "OUTAGE",
                      "mistral": "ACCOUNT_RESTRICTED"}
    assert "idem-shared-1" in out.uncertain_keys and out.retries_executed == 0


def _s2(billing, errors=None, wallet=None):
    return _run("A45", "V4C02", {"scope": SCOPE, "as_of": AS_OF, "billing": billing, "wallet": wallet,
                                 "errors": (errors or _s1([])).model_dump(mode="json")})


def bill(pid, **over):
    return {"provider_id": pid, "balance_microcredits": 100_000_000, "observed_at": "2026-12-19T10:00:00.000Z",
            "burn_microcredits_per_day": 1_000_000, "payment_status": "ok", "source": "synthetic", **over}


def test_w27_s2_stale_unknown_not_green_low_runway_payment_isolated_no_recharge():
    out = _s2([bill("ok"), bill("unk", balance_microcredits=None), bill("old", observed_at="2026-12-10T00:00:00.000Z"),
               bill("low", balance_microcredits=3_000_000), bill("noburn", burn_microcredits_per_day=None),
               bill("pay", payment_status="failed"), bill("payunk", payment_status="unknown"),
               bill("rech", recharge_requested=True)],
              wallet={"available_microcredits": 5, "synthetic": True})
    st = {r.provider_id: r for r in out.rows}
    assert st["ok"].status == "GREEN" and st["ok"].runway_days == 100.0
    assert st["unk"].status == "UNKNOWN" and st["old"].status == "STALE" and st["noburn"].status == "RUNWAY_UNKNOWN"
    assert st["low"].status == "LOW_RUNWAY" and any("low runway" in a for a in st["low"].alerts)
    assert st["pay"].status == "PAYMENT_FAILED" and out.isolated_providers == ("pay",)
    assert st["payunk"].status == "UNKNOWN"
    assert st["rech"].recharge == "REFUSED_UNAUTHORIZED" and out.recharges_executed == 0
    assert out.all_green is False and out.synthetic_wallet["synthetic"] is True
    assert _s2([bill("ok")]).all_green is True
    q = _s2([], errors=_s1([ev("q", "quota_exhausted")]))
    assert q.rows[0].status == "QUOTA_EXHAUSTED" and not q.all_green


def _credits(**over):
    now = datetime(2026, 12, 19, tzinfo=timezone.utc)
    return health_of(**{"free": 100, "used": 30, "days": 30.0, "stop": None, "balanced": True, "more_at": None, "now": now, "low_days": 7, **over})


def test_w27_the_credits_of_a_client_warn_before_they_are_gone():
    now = datetime(2026, 12, 19, tzinfo=timezone.utc)
    assert (_credits()["status"], _credits()["days_left"]) == ("GREEN", 100.0)
    assert _credits(used=0)["status"] == "GREEN" and _credits(used=0)["days_left"] is None
    assert _credits(free=6)["status"] == "LOW" and _credits(free=7)["status"] == "GREEN"
    assert _credits(free=6, more_at=now + timedelta(days=3))["status"] == "GREEN"  # the plan gives new ones before that
    assert _credits(free=6, more_at=now + timedelta(days=20))["status"] == "LOW"
    assert _credits(free=0, more_at=now + timedelta(days=1))["status"] == "NO_CREDITS"
    assert _credits(balanced=False)["status"] == "UNBALANCED"
    stopped = _credits(stop="the subscription is suspended")
    assert stopped["status"] == "STOPPED" and "suspended" in stopped["why"]


def test_w27_credits_that_are_not_green_are_an_alert_and_no_emergency(reg):
    req = _req("W27", billing=[bill("openai")], restore_receipt=RECEIPT)
    for credits, green in ((_credits(), True), (_credits(free=6), False)):
        plan, prior = _chain(reg, req, credits=credits)
        b = next(v for v in prior.values() if "client_credits" in v)
        assert b["client_credits"]["why"] == credits["why"] and b["synthetic_wallet"] is None
        assert (b["alerts"], b["all_green"]) == (0 if green else 1, green)
        st, fields, _ = gp.finalize_guardian(FakeBrain(), _row(req), plan, prior)
        assert st == "AWAITING_APPROVAL" and fields["result"]["p0"] == []
        assert fields["result"]["status"] == ("GREEN" if green else "NOT_GREEN") and credits["why"] in fields["result"]["payload"]


def _s3(wd):
    return _run("A47", "V4C03", {"scope": SCOPE, "as_of": AS_OF, "watchdog": wd,
                                 "billing": _s2([]).model_dump(mode="json")})


def inc(iid, service="api", kind="ABSENT", acked=False, level=0):
    return {"incident_id": iid, "service_id": service, "scope": "global", "kind": kind, "severity": "SEV1",
            "status": "ACKED" if acked else "OPEN", "escalation_level": level, "acknowledged": acked,
            "service_recovered": False, "opened_at": "2026-12-19T10:00:00.000Z"}


def test_w27_s3_watchdog_detects_outage_escalates_and_suppresses_duplicates():
    assert _s3(OK_WD).detection == "INDEPENDENT_WATCHDOG_OBSERVING"
    down = {**OK_WD, "services": [{**s, "state": "ABSENT"} for s in OK_WD["services"]],
            "open_incidents": [inc("i1"), inc("i2", level=2), inc("i3", acked=True, service="db"), inc("i4")]}
    out = _s3(down)
    assert out.detection == "TOTAL_OUTAGE_DETECTED"  # a total primary outage is still detected (independent)
    by = {r.incident_id: r for r in out.incidents}
    assert by["i2"].ack_state == "ESCALATED" and by["i3"].ack_state == "ACKED" and by["i1"].ack_state == "ACK_PENDING"
    assert by["i1"].fanout == "FAN_OUT_ONCE" and by["i2"].fanout == by["i4"].fanout == "DUPLICATE_SUPPRESSED"
    assert out.duplicates_suppressed == 2 and out.acked_or_reset_by_api is False and out.notifications_sent_by_api == 0
    for status in ("MISSING", "STALE", "INVALID"):
        o = _s3({"status": status, "reason": "x"})
        assert o.detection == "WATCHDOG_UNOBSERVABLE" and o.findings[0]["severity"] == "P0"


def _s4(lanes, events=(), billing=()):
    e = _s1(list(events))
    b = _run("A45", "V4C02", {"scope": SCOPE, "as_of": AS_OF, "billing": list(billing),
                              "errors": e.model_dump(mode="json")})
    w = _s3(OK_WD)
    return _run("A03", "V4C04", {"scope": SCOPE, "lanes": lanes, "errors": e.model_dump(mode="json"),
                                 "billing": b.model_dump(mode="json"), "watchdog": w.model_dump(mode="json")})


def test_w27_s4_outage_degrades_fallback_held_no_restriction_bypass():
    out = _s4([{"lane_id": "l-out", "provider_id": "gemini", "fallback_provider_id": "anthropic"},
               {"lane_id": "l-out-ok", "provider_id": "gemini", "fallback_provider_id": "anthropic",
                "fallback_approval_ref": "approval:fallback-1"},
               {"lane_id": "l-quota", "provider_id": "openai", "fallback_provider_id": "openai",
                "fallback_approval_ref": "approval:x"},
               {"lane_id": "l-quota-grp", "provider_id": "openai", "fallback_provider_id": "azure",
                "fallback_same_account_group": True, "fallback_approval_ref": "approval:x"},
               {"lane_id": "l-pay", "provider_id": "paid", "fallback_provider_id": "gemini",
                "fallback_approval_ref": "approval:x"},
               {"lane_id": "l-fine", "provider_id": "anthropic"}],
              events=[ev("g1", "server_error", "gemini"), ev("g2", "connect_timeout", "gemini"),
                      ev("q", "quota_exhausted", "openai")],
              billing=[bill("paid", payment_status="failed")])
    by = {r.lane_id: r for r in out.lanes}
    assert by["l-out"].lane_state == "DEGRADED_HELD" and by["l-out"].fallback == "FALLBACK_HELD"
    assert by["l-out-ok"].fallback == "FALLBACK_PROPOSED"
    assert by["l-quota"].fallback == by["l-quota-grp"].fallback == "FALLBACK_REFUSED"
    assert by["l-pay"].provider_state == "PAYMENT_FAILED" and by["l-pay"].fallback == "FALLBACK_REFUSED"  # fb degraded
    assert by["l-fine"].lane_state == "NOT_OBSERVED" and out.switched == 0 and out.degraded == 5


def _s5(backup=OK_BACKUP, receipt=None, security=()):
    fo = _s4([])
    return _run("A47", "V4C05", {"scope": SCOPE, "as_of": AS_OF, "backup": backup, "restore_receipt": receipt,
                                 "security_incidents": list(security), "failover": fo.model_dump(mode="json")})


RECEIPT = {"backup_id": "20261219T125734Z", "restored_into": "bn_restore_drill", "row_counts_match": True,
           "audit_chain_valid": True, "receipt_ref": "drill:2026-12-19", "verified_at": AS_OF, "synthetic": True}


def test_w27_s5_backup_checksums_restore_receipt_and_p0(tmp_path):
    ok = _s5(receipt=RECEIPT)
    assert ok.restore == "VERIFIED_BY_RECEIPT" and ok.p0 == () and ok.restore_executed is False
    assert _s5().restore == "UNVERIFIED" and any("restore not verified" in p for p in _s5().p0)
    assert _s5(receipt={**RECEIPT, "backup_id": "20250101T000000Z"}).restore == "UNVERIFIED"  # not the latest
    assert _s5(receipt={**RECEIPT, "audit_chain_valid": False}).restore == "UNVERIFIED"
    missing = _s5(backup={"status": "MISSING", "reason": "not configured", "latest_backup_id": None}, receipt=RECEIPT)
    assert missing.restore == "UNVERIFIED" and len(missing.p0) == 2
    sec = _s5(receipt=RECEIPT, security=[{"incident_id": "s1", "kind": "credential_leak", "severity": "P0"},
                                         {"incident_id": "s2", "kind": "other", "severity": "P2", "contained": False}])
    assert sec.p0 == ("security incident s1 (credential_leak) CONTAINMENT_UNKNOWN",)
    # the read-only backup reader: path from the argument (env in production), checksums re-verified, never written
    assert gp.read_backup_state(None)["status"] == "MISSING"
    assert gp.read_backup_state(str(tmp_path))["status"] == "MISSING"
    d = tmp_path / "20261219T125734Z"
    d.mkdir()
    (d / "bn.dump").write_bytes(b"dump-bytes")
    (d / "SHA256SUMS").write_text(f"{hashlib.sha256(b'dump-bytes').hexdigest()}  ./bn.dump\n", encoding="ascii")
    (tmp_path / "LATEST").write_text("20261219T125734Z\n", encoding="ascii")
    before = {p.name: p.stat().st_mtime_ns for p in d.iterdir()}
    st = gp.read_backup_state(str(tmp_path))
    assert st["status"] == "OK" and st["latest_backup_id"] == "20261219T125734Z" and st["files"][0]["checksum_ok"]
    assert {p.name: p.stat().st_mtime_ns for p in d.iterdir()} == before
    (d / "bn.dump").write_bytes(b"tampered")
    assert gp.read_backup_state(str(tmp_path))["status"] == "CHECKSUM_MISMATCH"
    (tmp_path / "LATEST").write_text("../etc\n", encoding="ascii")
    assert gp.read_backup_state(str(tmp_path))["status"] == "INVALID"


def test_w27_chain_and_finalize(reg):
    req = _req("W27", provider_events=[ev("q", "quota_exhausted")], billing=[bill("openai")],
               lanes=[{"lane_id": "l1", "provider_id": "openai"}], restore_receipt=RECEIPT)
    plan, prior = _chain(reg, req)
    brain = FakeBrain()
    st, fields, detail = gp.finalize_guardian(brain, _row(req), plan, prior)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and res["status"] == "NOT_GREEN" and res["published"] is False
    assert brain.inserts and brain.inserts[0]["h"] == res["payload_sha256"]
    # missing watchdog + unverified restore -> P0 -> HELD, nothing to approve
    req2 = _req("W27")
    plan2, prior2 = _chain(reg, req2, wd={"status": "MISSING", "reason": "not configured"})
    b2 = FakeBrain()
    st2, f2, _ = gp.finalize_guardian(b2, _row(req2), plan2, prior2)
    assert st2 == "HELD" and f2["failure"]["code"] == "P0_UNVERIFIED" and b2.inserts == []
    assert f2["result"]["status"] == "P0_OPEN"
    tampered = {**prior, "s2": {**prior["s2"], "alerts": 0}}
    st3, f3, _ = gp.finalize_guardian(FakeBrain(), _row(req), plan, tampered)
    assert st3 == "HELD" and "hash chain" in f3["failure"]["message"]


# ---- W28 -------------------------------------------------------------------------------------------------
def _w1(assets):
    return _run("A45", "V4C06", {"scope": SCOPE, "as_of": AS_OF, "assets": assets})


def test_w28_s1_expired_blocked_unknown_flagged_notice_persists():
    out = _w1([{"asset_id": "exp", "kind": "domain", "expires_at": "2026-12-01T00:00:00.000Z", "status_observed": "active"},
               {"asset_id": "exp2", "kind": "certificate", "status_observed": "expired",
                "renewal_evidence_ref": "invoice:1"},
               {"asset_id": "unk", "kind": "subscription"},
               {"asset_id": "soon", "kind": "domain", "expires_at": "2027-01-05T00:00:00.000Z", "status_observed": "active"},
               {"asset_id": "soon-renewed", "kind": "domain", "expires_at": "2027-01-05T00:00:00.000Z",
                "status_observed": "active", "renewal_evidence_ref": "renewal:2027"},
               {"asset_id": "fine", "kind": "domain", "expires_at": "2028-01-01T00:00:00.000Z", "status_observed": "active"}])
    assert out.blocked == ("exp", "exp2") and out.flagged == ("unk",) and out.notices == ("soon",)
    assert {r.asset_id: r.status for r in out.rows}["soon-renewed"] == "ACTIVE"


def _w2(endpoints):
    return _run("A45", "V4C07", {"scope": SCOPE, "as_of": AS_OF, "endpoints": endpoints,
                                 "assets": _w1([]).model_dump(mode="json")})


def obs(eid, result="ok", check="tls", cta=False, at="2026-12-19T09:00:00.000Z", **over):
    return {"endpoint_id": eid, "check": check, "result": result, "observed_at": at, "cta_destination": cta,
            "method": "synthetic", **over}


def test_w28_s2_alerts_and_unhealthy_cta_blocks_publishing():
    out = _w2([obs("ok", cta=True), obs("cert", "expired_certificate", cta=True), obs("dns", "dns_failure", "dns"),
               obs("stale", at="2026-12-01T00:00:00.000Z", cta=True), obs("unk", "unknown"),
               obs("exp-rec", certificate_expires_at="2026-12-18T00:00:00.000Z")])
    by = {r.endpoint_id: r for r in out.rows}
    assert by["ok"].status == "HEALTHY" and by["ok"].new_publishing == "ALLOWED_BY_THIS_CHECK"
    assert by["cert"].status == "ALERT" and by["dns"].status == "ALERT" and by["exp-rec"].status == "ALERT"
    assert by["stale"].status == "UNKNOWN" and by["unk"].status == "UNKNOWN"
    assert out.publishing_blocked_destinations == ("cert", "stale") and out.probed is False and out.alerts == 5


def cred(cid, lane="l1", **over):
    return {"credential_id": cid, "lane_id": lane, "secret_ref": "vault:bn/openai/key", "status": "active",
            "subscription_status": "active", "granted_scopes": ["model.read"], "requested_scopes": ["model.read"],
            **over}


def _w3(creds):
    return _run("A46", "V4C08", {"scope": SCOPE, "as_of": AS_OF, "credentials": creds,
                                 "endpoints": _w2([]).model_dump(mode="json")})


def test_w28_s3_revoked_halts_no_privilege_expansion_no_silent_downgrade():
    out = _w3([cred("ok", "l-ok", configured_model_ref="route:standard", observed_model_ref="route:standard"),
               cred("rev", "l-rev", status="revoked"),
               cred("exp", "l-exp", expires_at="2026-12-01T00:00:00.000Z"),
               cred("esc", "l-esc", requested_scopes=["model.read", "billing.write"]),
               cred("down", "l-down", configured_model_ref="route:complex", observed_model_ref="route:simple"),
               cred("silent", "l-sil", configured_model_ref="route:complex"),
               cred("raw", "l-raw", secret_ref="sk-" + "a" * 40),
               cred("unk", "l-unk", status="unknown")])
    by = {r.credential_id: r for r in out.rows}
    assert by["ok"].lane_action == "CONTINUE"
    assert {by[k].lane_action for k in ("rev", "exp", "down", "raw")} == {"HALT_LANE"}
    assert {by[k].lane_action for k in ("esc", "silent", "unk")} == {"HOLD_LANE"}
    assert out.privilege_expansions_refused == 1 and out.model_downgrades == 1 and out.secrets_withheld == 1
    assert by["raw"].secret_ref is None and "sk-" not in str(out.model_dump())  # never echoed
    assert set(out.halted_lanes) == {"l-rev", "l-exp", "l-down", "l-raw"}


def _w4(metrics, creds=()):
    a, e = _w1([]), _w2([])
    c = _run("A46", "V4C08", {"scope": SCOPE, "as_of": AS_OF, "credentials": list(creds),
                              "endpoints": e.model_dump(mode="json")})
    return _run("A63", "V4C09", {"scope": SCOPE, "as_of": AS_OF, "capacity": metrics,
                                 "assets": a.model_dump(mode="json"), "endpoints": e.model_dump(mode="json"),
                                 "credentials": c.model_dump(mode="json")})


def met(mid, value=5.0, at="2026-12-19T11:55:00.000Z", **over):
    return {"metric_id": mid, "lane_id": f"lane-{mid}", "value": value, "observed_at": at, "max_age_minutes": 15,
            "queue_depth": 1, "capacity_limit": 10, **over}


def test_w28_s4_stale_vs_true_zero_no_false_green():
    assert _w4([met("a"), met("z", value=0.0)]).overall == "GREEN"
    out = _w4([met("a"), met("z", value=0.0), met("old", at="2026-12-19T10:00:00.000Z"), met("miss", value=None),
               met("over", queue_depth=50)])
    by = {r.metric_id: r for r in out.rows}
    assert by["z"].reading == "TRUE_ZERO" and by["z"].value == 0.0
    assert by["old"].reading == "STALE" and by["old"].value is None  # stale is never reported as a value or zero
    assert by["miss"].reading == "MISSING" and by["miss"].value is None
    assert out.isolated_lanes == ("lane-over",) and out.overall == "NOT_GREEN"
    assert _w4([]).overall == "UNKNOWN" and _w4([met("old", at="2026-12-19T10:00:00.000Z")]).overall == "UNKNOWN"
    assert _w4([met("a")], creds=[cred("r", status="revoked")]).overall == "NOT_GREEN"  # upstream finding: no green


def test_w28_chain_and_finalize(reg):
    req = _req("W28", assets=[{"asset_id": "d", "kind": "domain", "expires_at": "2028-01-01T00:00:00.000Z",
                               "status_observed": "active"}],
               endpoints=[obs("site", cta=True)], credentials=[cred("c1")], capacity=[met("q")])
    plan, prior = _chain(reg, req)
    brain = FakeBrain()
    st, fields, _ = gp.finalize_guardian(brain, _row(req), plan, prior)
    assert st == "AWAITING_APPROVAL" and fields["result"]["status"] == "GREEN" and brain.inserts
    req2 = _req("W28")
    plan2, prior2 = _chain(reg, req2)
    st2, f2, _ = gp.finalize_guardian(FakeBrain(), _row(req2), plan2, prior2)
    assert st2 == "HELD" and f2["failure"]["code"] == "NO_OBSERVATIONS"


def test_guardian_decision_is_recorded_only():
    out = gp.on_guardian_decision({"spec_workflow_id": "W27"}, "approver-1", "GO")
    assert out["approved"] and out["recorded_only"] and out["applied"] is False and out["published"] is False
