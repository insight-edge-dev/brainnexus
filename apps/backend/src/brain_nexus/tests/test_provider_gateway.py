"""Must-test: unapproved paid call denied (ADR-0017 PROPOSED order) + mock path is synthetic."""

import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.connectors.provider_gateway import (
    DEFAULT_REGISTRY,
    DisabledRealAdapter,
    ProviderGateway,
    RealProviderDisabled,
)
from brain_nexus.core.contracts import Decision, Scope
from brain_nexus.core.evidence import validate_gate_evidence
from brain_nexus.tests.conftest import T1, T2, principal


def key() -> str:
    return f"k-{uuid.uuid4()}"


@pytest.fixture
def gw(db, settings):
    return ProviderGateway(db, settings)


def approved_registry():
    reg = dict(DEFAULT_REGISTRY)
    reg["openai"] = replace(reg["openai"], decision="APPROVED", rate_card_id="rate-x", rate_microcredits_per_unit=10)
    return reg


def insert_limit(admin_engine, **over):
    row = {"limit_id": uuid.uuid4(), "tenant_id": T1, "provider_id": "openai", "decision": "APPROVED",
           "max_microcredits": 1_000_000, "requested_by": "actor-a1", "approved_by": "billing-human-1",
           "approver_role": "billing_approver", "source": "PRIVATE_ACTUAL", "synthetic": False,
           "expires_at": datetime.now(timezone.utc) + timedelta(hours=1)}
    row.update(over)
    with admin_engine.begin() as c:
        c.execute(text(f"INSERT INTO spend_limits ({', '.join(row)}) VALUES ({', '.join(':' + k for k in row)})"), row)
    return row["limit_id"]


def delete_limits(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("DELETE FROM spend_limits"))


def test_real_provider_not_approved_denied_no_adapter_touched(gw):
    p = principal()
    out = gw.invoke(p, p.scope, "openai", "please call the paid model", 10, key())
    assert (out.decision, out.reason) == (Decision.DENY, "PROVIDER_NOT_APPROVED")
    assert gw.real_adapter_constructions == 0 and gw.mock.calls == 0


def test_unknown_provider_denied(gw):
    p = principal()
    assert gw.reserve(p, p.scope, "some-new-llm", 1, key()).reason == "PROVIDER_NOT_APPROVED"


def test_approved_provider_but_zero_cap_denied(db, settings):
    gw = ProviderGateway(db, settings, registry=approved_registry())
    p = principal()
    out = gw.invoke(p, p.scope, "openai", "x", 10, key())
    assert (out.decision, out.reason) == (Decision.DENY, "NO_APPROVED_SPEND_CAP")
    assert gw.real_adapter_constructions == 0


@pytest.mark.parametrize("bad", [
    {"max_microcredits": 0},
    {"approved_by": "actor-a1"},                  # self-approved
    {"synthetic": True},
    {"source": "SYNTHETIC"},
    {"approver_role": "agent"},
    {"decision": "PENDING"},
    {"expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)},
    {"tenant_id": T2},                            # wrong scope
    {"provider_id": "other"},                     # wrong provider
    {"approved_by": None},
])
def test_invalid_spend_limit_claims_denied(db, settings, admin_engine, bad):
    gw = ProviderGateway(db, settings, registry=approved_registry())
    insert_limit(admin_engine, **bad)
    try:
        p = principal()
        out = gw.reserve(p, p.scope, "openai", 1, key())
        assert (out.decision, out.reason) == (Decision.DENY, "NO_APPROVED_SPEND_CAP")
    finally:
        delete_limits(admin_engine)


def test_even_forged_valid_cap_cannot_reach_a_real_adapter(db, settings, admin_engine):
    gw = ProviderGateway(db, settings, registry=approved_registry())
    insert_limit(admin_engine)
    try:
        p = principal()
        with pytest.raises(RealProviderDisabled):
            gw.invoke(p, p.scope, "openai", "x", 1, key())
    finally:
        delete_limits(admin_engine)


def test_real_adapter_stub_raises_on_construction():
    with pytest.raises(RealProviderDisabled):
        DisabledRealAdapter("openai")


def test_scope_claim_mismatch_denied_first(gw):
    p = principal()
    out = gw.reserve(p, Scope(tenant_id=T2, brand_id="brand-b1", property_id=None), "mock", 1, key())
    assert (out.decision, out.reason) == (Decision.DENY, "SCOPE_MISMATCH")


@pytest.mark.parametrize("level,k", [("global", "*"), ("tenant", T1), ("provider", "mock"), ("worker", "proto-worker")])
def test_kill_switch_denies(gw, kill_switch, level, k):
    p = principal()
    with kill_switch(level, k):
        assert gw.reserve(p, p.scope, "mock", 1, key()).reason == "KILL_SWITCH"
    assert gw.reserve(p, p.scope, "mock", 1, key()).decision is Decision.ALLOW


def test_mock_path_synthetic_reserved_settled_once(gw, admin_engine):
    p = principal()
    k = key()
    out = gw.invoke(p, p.scope, "mock", "write a caption", 10, k)
    assert out.decision is Decision.ALLOW and out.result.synthetic is True
    assert out.result.provider_account_ref == "mock"
    again = gw.reserve(p, p.scope, "mock", 10, k)
    assert again.duplicate and again.reservation_id == out.reservation_id
    assert gw.settle(p, out.reservation_id, 5) is False  # no second debit
    with admin_engine.connect() as c:
        kinds = c.execute(text("SELECT kind, synthetic FROM spend_ledger WHERE reservation_id=:r ORDER BY entry_id"),
                          {"r": out.reservation_id}).all()
    assert kinds == [("reserve", True), ("settle", True)]
    # A synthetic provider result can never serve as gate evidence.
    assert validate_gate_evidence([out.result.model_dump(mode="json")]) == (False, "SYNTHETIC_EVIDENCE")


def test_synthetic_cap_exceeded_denied(db, settings, admin_engine):
    gw = ProviderGateway(db, replace(settings, synthetic_cap_microcredits=1))
    p = principal(tenant=T2, brand="brand-b1", prop=None, actor="actor-b1")
    try:
        out = gw.reserve(p, p.scope, "mock", 10_000_000, key())
        assert (out.decision, out.reason) == (Decision.DENY, "CAP_EXCEEDED")
    finally:  # the first reservation records the client's cap: the tests after this one get the normal one back
        with admin_engine.begin() as c:
            c.execute(text("UPDATE spend_accounts SET cap_microcredits=:c WHERE tenant_id=:t AND provider_id='mock' AND"
                           " synthetic"), {"c": settings.synthetic_cap_microcredits, "t": T2})


def test_every_denial_is_audited(gw, db):
    p = principal()
    k = key()
    gw.reserve(p, p.scope, "openai", 1, k)
    with db.scoped(T1) as c:
        n = c.execute(text("SELECT count(*) FROM audit_log WHERE event->'envelope'->>'idempotency_key' = :k"
                           " AND event->'detail'->>'reason' = 'PROVIDER_NOT_APPROVED'"), {"k": k}).scalar_one()
    assert n == 1
