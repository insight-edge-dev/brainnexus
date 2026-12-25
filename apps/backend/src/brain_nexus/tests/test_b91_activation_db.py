"""Batch 9 lane 1 (DB): provider_activation_records (migration 0019) and the gateway's named-human activation gate.

Fake in-process adapter only (no SDK, no network). Records are append-only, so each test ends with a REVOKE ALL."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.connectors import activation_b91 as act
from brain_nexus.connectors import staging_usage as su
from brain_nexus.tests.conftest import T1, T2, principal
from brain_nexus.tests.test_staging_usage_db import FakeReal, gateway, oreq

SHA = "a" * 64
OWNER = principal(actor="owner-b91", roles=("account_owner",), human=True)
BILLING = principal(actor="billing-b91", roles=("billing_approver",), human=True)
OPERATOR = principal(actor="operator-b91", roles=("operator",), human=True)
H_OWNER = act.Human("owner-b91", "Olga Owner", "account_owner", "TTY_TYPED_PHRASE")
H_BILL = act.Human("billing-b91", "Bill Approver", "billing_approver", "TTY_TYPED_PHRASE")


def _in(days=0, hours=0):
    return datetime.now(timezone.utc) + timedelta(days=days, hours=hours)


@pytest.fixture
def clean(db, settings):
    yield
    act.revoke(db, settings, OWNER, provider_id="openai", what="ALL", reason="test teardown")


def activate(db, settings, *, go_requests=2, go_max=10_000):
    act.owner_verify(db, settings, OWNER, H_OWNER, provider_id="openai", config_sha256=SHA, models=["test-model"],
                     expires_at=_in(days=7), evidence_ref="decision:test")
    act.provider_approve(db, settings, OWNER, H_OWNER, provider_id="openai", allowed_models=["test-model"],
                         expires_at=_in(days=1), evidence_ref="decision:test")
    act.billing_approve(db, settings, BILLING, H_BILL, provider_id="openai", operator_actor_id="operator-b91",
                        operator_name="Opal Operator", max_microcredits=100_000, per_request_max_microcredits=5_000,
                        per_run_max_microcredits=20_000, daily_max_microcredits=50_000, expires_at=_in(days=1),
                        evidence_ref="decision:test")
    act.go(db, settings, OWNER, H_OWNER, provider_id="openai", operator_actor_id="operator-b91",
           max_requests=go_requests, max_microcredits=go_max, expires_at=_in(hours=2), evidence_ref="decision:test")


def gw_on(db, settings, fake, sha=SHA):
    gw, _ = gateway(db, settings, fake)
    gw.activation_required, gw.provider_config_sha256 = True, sha
    return gw


def test_activation_records_gate_the_real_path_and_the_go_is_bounded(db, settings, clean):
    fake = FakeReal()
    gw = gw_on(db, settings, fake)
    out = gw.execute(OPERATOR, OPERATOR.scope, oreq())
    assert out.reason in ("NO_APPROVED_SPEND_CAP", "OWNER_VERIFICATION_PENDING") and fake.calls == 0
    codes = {m["code"] for m in gw.staging_readiness(T1, "openai", ["test-model"])}
    assert {"OWNER_VERIFICATION_PENDING", "PROVIDER_APPROVAL_MISSING", "BILLING_APPROVAL_MISSING",
            "HUMAN_GO_MISSING"} <= codes
    activate(db, settings)
    assert gw.approved_cap(T1, "openai") == 100_000
    assert gw.staging_readiness(T1, "openai", ["test-model"]) == [] or \
        {m["code"] for m in gw.staging_readiness(T1, "openai", ["test-model"])} == set()
    # someone other than the GO's operator is refused
    other = principal(actor="intruder-b91", roles=("operator",), human=True)
    assert gw.execute(other, other.scope, oreq()).reason == "GO_OPERATOR_MISMATCH"
    assert gw.execute(OPERATOR, OPERATOR.scope, oreq()).reason == "SUCCEEDED"
    assert gw.execute(OPERATOR, OPERATOR.scope, oreq()).reason == "SUCCEEDED"
    assert gw.execute(OPERATOR, OPERATOR.scope, oreq()).reason == "GO_EXHAUSTED" and fake.calls == 2
    # a changed config file is not the verified one
    assert gw_on(db, settings, FakeReal(), sha="b" * 64).execute(OPERATOR, OPERATOR.scope, oreq()).reason \
        == "OWNER_VERIFICATION_STALE"


def test_a_caller_clock_ahead_of_the_database_never_extends_or_breaks_an_approval(db, settings, admin_engine, clean):
    """Regression 2026-12-24: the PC clock ran ahead of the database container, so "7 days" broke the table's CHECK."""
    kw = dict(provider_id="openai", config_sha256=SHA, models=["test-model"], evidence_ref="decision:test")
    seq = act.owner_verify(db, settings, OWNER, H_OWNER, expires_at=_in(days=7) + timedelta(seconds=3), **kw)
    with admin_engine.connect() as c:
        left = c.execute(text("SELECT expires_at - created_at FROM provider_activation_records WHERE seq=:s"),
                         {"s": seq}).scalar_one()
    assert timedelta(days=7) - timedelta(seconds=5) < left <= timedelta(days=7)
    with pytest.raises(act.ActivationError) as e:  # a real request for more than the ceiling is still refused
        act.owner_verify(db, settings, OWNER, H_OWNER, expires_at=_in(days=7) + timedelta(minutes=1), **kw)
    assert e.value.code == "EXPIRY_INVALID"


def test_revoking_the_go_or_the_approval_stops_immediately(db, settings, clean):
    activate(db, settings, go_requests=5)
    fake = FakeReal()
    gw = gw_on(db, settings, fake)
    assert gw.execute(OPERATOR, OPERATOR.scope, oreq()).reason == "SUCCEEDED"
    act.revoke(db, settings, OPERATOR, provider_id="openai", what="GO", reason="auto-disable test", auto=True)
    assert gw.execute(OPERATOR, OPERATOR.scope, oreq()).reason == "HUMAN_GO_MISSING"
    act.revoke(db, settings, OPERATOR, provider_id="openai", what="PROVIDER_APPROVE", reason="test", auto=True)
    with db.scoped(T1) as conn:
        assert su.active_authorization(conn, T1, "openai") is None  # staging authorization revoked too
        assert act.latest(conn, T1, "openai", "BILLING_APPROVE") is not None  # billing stays for reconciliation
    assert fake.calls == 1


def test_billing_approval_must_be_independent_by_name_and_id(db, settings, clean):
    act.provider_approve(db, settings, OWNER, H_OWNER, provider_id="openai", allowed_models=["test-model"],
                         expires_at=_in(days=1), evidence_ref="decision:test")
    kw = dict(provider_id="openai", operator_actor_id="operator-b91", operator_name="Opal Operator",
              max_microcredits=100_000, per_request_max_microcredits=5_000, per_run_max_microcredits=20_000,
              daily_max_microcredits=50_000, expires_at=_in(days=1), evidence_ref="decision:test")
    same_name = principal(actor="other-id", roles=("billing_approver",), human=True)
    with pytest.raises(act.ActivationError) as e:
        act.billing_approve(db, settings, same_name, act.Human("other-id", "OLGA  owner", "billing_approver",
                                                                "TTY_TYPED_PHRASE"), **kw)
    assert e.value.code == "BILLING_APPROVAL_NOT_INDEPENDENT"
    owner_as_billing = principal(actor="Owner-B91", roles=("billing_approver",), human=True)
    with pytest.raises(act.ActivationError) as e:
        act.billing_approve(db, settings, owner_as_billing, act.Human("Owner-B91", "Someone Else", "billing_approver",
                                                                       "TTY_TYPED_PHRASE"), **kw)
    assert e.value.code == "BILLING_APPROVAL_NOT_INDEPENDENT"
    with pytest.raises(act.ActivationError) as e:
        act.billing_approve(db, settings, BILLING, H_BILL, **{**kw, "operator_actor_id": "OWNER-b91"})
    assert e.value.code == "OPERATOR_NOT_INDEPENDENT"
    with pytest.raises(act.ActivationError) as e:  # GO needs the billing approval first
        act.go(db, settings, OWNER, H_OWNER, provider_id="openai", operator_actor_id="operator-b91", max_requests=2,
               max_microcredits=1_000, expires_at=_in(hours=1), evidence_ref="decision:test")
    assert e.value.code == "BILLING_APPROVAL_MISSING"
    act.billing_approve(db, settings, BILLING, H_BILL, **kw)
    with pytest.raises(act.ActivationError) as e:  # the operator cannot give their own GO
        act.go(db, settings, principal(actor="operator-b91", roles=("account_owner",), human=True),
               act.Human("operator-b91", "Opal Operator", "account_owner", "TTY_TYPED_PHRASE"), provider_id="openai",
               operator_actor_id="operator-b91", max_requests=2, max_microcredits=1_000, expires_at=_in(hours=1),
               evidence_ref="decision:test")
    assert e.value.code == "SELF_APPROVAL"
    with pytest.raises(act.ActivationError) as e:  # GO above the approved per-run limit
        act.go(db, settings, OWNER, H_OWNER, provider_id="openai", operator_actor_id="operator-b91", max_requests=2,
               max_microcredits=20_001, expires_at=_in(hours=1), evidence_ref="decision:test")
    assert e.value.code == "GO_INVALID"


def test_table_is_append_only_rls_forced_and_db_checks_hold(db, settings, admin_engine, clean):
    act.owner_verify(db, settings, OWNER, H_OWNER, provider_id="openai", config_sha256=SHA, models=["m"],
                     expires_at=_in(days=1), evidence_ref="decision:test")
    with admin_engine.connect() as c:
        forced = c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class"
                                " WHERE relname='provider_activation_records'")).scalar_one()
    assert forced
    with pytest.raises(DBAPIError):
        with admin_engine.begin() as c:
            c.execute(text("UPDATE provider_activation_records SET human_name='x'"))
    with pytest.raises(DBAPIError):
        with admin_engine.begin() as c:
            c.execute(text("DELETE FROM provider_activation_records"))
    with db.scoped(T2) as conn:  # tenant isolation
        assert act.latest(conn, T2, "openai", "OWNER_VERIFY") is None
    base = ("INSERT INTO provider_activation_records (tenant_id, provider_id, kind, purpose, actor_id, human_name,"
            " human_role, human, attestation, operator_actor_id, max_microcredits, per_request_max_microcredits,"
            " per_run_max_microcredits, daily_max_microcredits, usd_per_microcredit, scope, evidence_ref,"
            " expires_at, synthetic) VALUES (:t, 'openai', 'BILLING_APPROVE', 'staging_evaluation', 'b', 'B B',"
            " 'billing_approver', true, 'TTY_TYPED_PHRASE', 'op', :m, 1, 1, 1, '0.000001', 's', 'e',"
            " now() + :x * interval '1 day', :syn)")
    for m, x, syn in ((10_000_001, 1, False), (1000, 8, False), (1000, 1, True)):
        with pytest.raises(DBAPIError):
            with db.scoped(T1) as conn:
                conn.execute(text(base), {"t": T1, "m": m, "x": x, "syn": syn})
