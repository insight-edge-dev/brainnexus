"""Must-tests: disabled platforms cannot publish; duplicate execution never double-publishes;
synthetic evidence rejected by gates; regulated content needs named human approval (ADR-0020)."""

import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.config.settings import PlatformPolicy
from brain_nexus.core.contracts import Decision, EvidenceReceipt, PublishRequest, Route, Scope
from brain_nexus.core.evidence import validate_gate_evidence
from brain_nexus.publishing.gate import PublishGate
from brain_nexus.publishing.platforms.switches import CLOSED_AS_SHIPPED
from brain_nexus.tests.conftest import B1, P_REG, P_STD, T1, insert_approval, principal

POLICY = PlatformPolicy()
REAL_EVIDENCE = EvidenceReceipt(receipt_id="rcpt-001", kind="staging_receipt", source="PRIVATE_ACTUAL",
                                synthetic=False, observed_at="2026-12-18T10:00:00.000Z", digest="b" * 64)


def req(platform="youtube", prop=P_STD, mode="sandbox", asset="a" * 64, key=None, approval_id=None,
        evidence=(), author="author-1") -> PublishRequest:
    return PublishRequest(
        route=Route(scope=Scope(tenant_id=T1, brand_id=B1, property_id=prop), platform=platform,
                    account_id="acct-1", format="post"),
        asset_sha256=asset, idempotency_key=key or f"pub-{uuid.uuid4()}", config_generation=1, mode=mode,
        author_id=author, approval_id=approval_id, evidence=tuple(evidence),
    )


@pytest.fixture
def gate(db, settings):
    return PublishGate(db, settings)


def P(prop=P_STD, roles=("publisher",), actor="actor-a1"):
    return principal(prop=prop, roles=roles, actor=actor)


def test_live_publishing_is_off_in_settings(settings):
    assert settings.platforms.live_publishing_enabled is False


@pytest.mark.parametrize("platform", sorted(POLICY.known | {"tiktok", "linkedin", "unknown-platform"}))
@pytest.mark.parametrize("mode", ["sandbox", "live"])
def test_every_platform_disabled_or_live_off(gate, platform, mode):
    """Loops over every configured platform (plus unknown ones): no real publish ever succeeds;
    anything outside the planning scope is denied even in sandbox mode."""
    out = gate.publish(P(), req(platform=platform, mode=mode, evidence=[REAL_EVIDENCE]))
    if platform not in POLICY.in_planning_scope:
        assert (out.decision, out.reason) == (Decision.DENY, "PLATFORM_DISABLED")
    elif platform in CLOSED_AS_SHIPPED:  # Mission 48: built, and closed until a Super Admin opens it
        assert (out.decision, out.reason) == (Decision.DENY, "PLATFORM_CLOSED")
    elif mode == "live":
        assert (out.decision, out.reason) == (Decision.DENY, "NOT_APPROVED_FOR_PUBLICATION")  # Mission 44: asked first
    else:
        assert out.decision is Decision.ALLOW and out.receipt["synthetic"] is True
    assert not gate.delivery.deliveries or all(d["synthetic"] for d in gate.delivery.deliveries)


def test_platform_kill_switch(gate, kill_switch):
    with kill_switch("platform", "youtube"):
        assert gate.publish(P(), req()).reason == "KILL_SWITCH"
    assert gate.delivery.deliveries == []


SYNTHETIC_MARKERS = [
    {"receipt_id": "MOCK-123"},
    {"receipt_id": "mock-123"},
    {"kind": "VERIFIED_SYNTHETIC_ONLY"},
    {"kind": "SYNTHETIC_SANDBOX_ONLY"},
    {"reference": "SYNTHETIC TEST ONLY"},
    {"provider_receipt_ref": "synthetic-receipt"},
    {"synthetic": True},
    {"synthetic": None},
    {"synthetic": "false"},
    {"source": "SYNTHETIC"},
    {"source": None},
    {"nested": {"refs": ["ok", "MOCK-9"]}},
]


@pytest.mark.parametrize("marker", SYNTHETIC_MARKERS, ids=lambda m: repr(m))
def test_synthetic_evidence_rejected_by_validator(marker):
    base = REAL_EVIDENCE.model_dump(mode="json")
    assert validate_gate_evidence([base]) == (True, "ok")
    bad = {**base, **marker}
    assert validate_gate_evidence([base, bad]) == (False, "SYNTHETIC_EVIDENCE")


def test_missing_synthetic_flag_is_synthetic():
    base = REAL_EVIDENCE.model_dump(mode="json")
    del base["synthetic"]
    assert validate_gate_evidence([base])[0] is False
    assert validate_gate_evidence([]) == (False, "EVIDENCE_REQUIRED")


@pytest.mark.parametrize("receipt_id,kind", [("MOCK-1", "staging_receipt"), ("r1", "VERIFIED_SYNTHETIC_ONLY"),
                                             ("r2", "SYNTHETIC_SANDBOX_ONLY"), ("synthetic-receipt", "x")])
def test_synthetic_evidence_rejected_at_publish_gate(gate, receipt_id, kind):
    ev = EvidenceReceipt(receipt_id=receipt_id, kind=kind, source="PRIVATE_ACTUAL", synthetic=False,
                         observed_at="2026-12-18T10:00:00.000Z", digest="c" * 64)
    out = gate.publish(P(), req(mode="live", evidence=[REAL_EVIDENCE, ev]))
    assert (out.decision, out.reason) == (Decision.DENY, "SYNTHETIC_EVIDENCE")
    flagged = REAL_EVIDENCE.model_copy(update={"synthetic": True})
    assert gate.publish(P(), req(mode="live", evidence=[flagged])).reason == "SYNTHETIC_EVIDENCE"


def test_sandbox_receipt_cannot_satisfy_a_gate(gate):
    out = gate.publish(P(), req())
    assert out.decision is Decision.ALLOW
    assert validate_gate_evidence([out.receipt]) == (False, "SYNTHETIC_EVIDENCE")


def test_duplicate_execution_never_double_publishes(gate):
    r = req()
    first = gate.publish(P(), r)
    second = gate.publish(P(), r)
    assert first.decision is Decision.ALLOW and not first.duplicate
    assert second.duplicate and second.receipt["delivery_ref"] == first.receipt["delivery_ref"]
    assert len(gate.delivery.deliveries) == 1


def test_concurrent_duplicates_deliver_once(gate):
    r = req()
    results, errors = [], []

    def run():
        try:
            results.append(gate.publish(P(), r))
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=run) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert len(gate.delivery.deliveries) == 1
    assert sum(not o.duplicate for o in results) == 1


def test_same_key_different_asset_conflict(gate):
    r = req()
    gate.publish(P(), r)
    out = gate.publish(P(), req(key=r.idempotency_key, asset="d" * 64))
    assert (out.decision, out.reason) == (Decision.DENY, "IDEMPOTENCY_CONFLICT")
    assert len(gate.delivery.deliveries) == 1


def test_unauthorized_actor_denied(gate):
    assert gate.publish(P(roles=()), req()).reason == "FORBIDDEN"
    other = principal(tenant="tenant-b", brand="brand-b1", prop=None, actor="actor-b1")
    assert gate.publish(other, req()).reason == "SCOPE_MISMATCH"
    assert gate.delivery.deliveries == []


# --- ADR-0020 regulated property -------------------------------------------------------------
def test_regulated_without_approval_held(gate):
    out = gate.publish(P(P_REG), req(prop=P_REG))
    assert (out.decision, out.reason) == (Decision.HOLD, "REGULATED_APPROVAL_REQUIRED")
    assert gate.delivery.deliveries == []


@pytest.mark.parametrize("over,reason", [
    ({"asset_sha256": "e" * 64}, "ASSET_HASH_MISMATCH"),
    ({"approver_id": "author-1"}, "SELF_APPROVAL"),
    ({"approver_id": "actor-a1"}, "SELF_APPROVAL"),
    ({"approver_human": False}, "APPROVER_NOT_NAMED_HUMAN"),
    ({"approver_role": "qa"}, "APPROVER_NOT_NAMED_HUMAN"),
    ({"synthetic": True}, "SYNTHETIC_APPROVAL"),
    ({"source": "SYNTHETIC"}, "SYNTHETIC_APPROVAL"),
    ({"decision": "PENDING"}, "APPROVAL_NOT_GO"),
    ({"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}, "APPROVAL_EXPIRED"),
    ({"property_id": P_STD}, "APPROVAL_NOT_FOUND"),
])
def test_regulated_bad_approvals_held(gate, admin_engine, over, reason):
    aid = insert_approval(admin_engine, **over)
    out = gate.publish(P(P_REG), req(prop=P_REG, approval_id=aid))
    assert (out.decision, out.reason) == (Decision.HOLD, reason)


def test_regulated_with_exact_human_approval_sandbox_only(gate, admin_engine):
    aid = insert_approval(admin_engine)
    out = gate.publish(P(P_REG), req(prop=P_REG, approval_id=aid))
    assert out.decision is Decision.ALLOW and out.receipt["synthetic"] is True
    live = gate.publish(P(P_REG), req(prop=P_REG, approval_id=aid, mode="live", evidence=[REAL_EVIDENCE]))
    assert (live.decision, live.reason) == (Decision.DENY, "NOT_APPROVED_FOR_PUBLICATION")  # a rehearsal approval; Mission 44


def test_held_item_can_proceed_after_approval_without_double_delivery(gate, admin_engine):
    r = req(prop=P_REG)
    assert gate.publish(P(P_REG), r).decision is Decision.HOLD
    aid = insert_approval(admin_engine)
    r2 = r.model_copy(update={"approval_id": aid})
    assert gate.publish(P(P_REG), r2).decision is Decision.ALLOW
    assert gate.publish(P(P_REG), r2).duplicate
    assert len(gate.delivery.deliveries) == 1
