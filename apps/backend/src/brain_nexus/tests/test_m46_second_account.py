"""Mission 46: a platform administrator who also has an account in the client's team is one person, whoever asked and whoever decides.

The comparison read only the team list of the client, where the account of the platform does not stand."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.core import approval_decision as AD
from brain_nexus.core import separation as SEP
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientStore
from brain_nexus.core.contracts import Scope
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m46_second_account import one_person

BRAND = "brand-a1"


@pytest.fixture()
def pair(db, settings, admin_engine):
    ClientStore(db, settings).ensure_operator()
    s = uuid.uuid4().hex[:8]
    ours, theirs = f"m46-boss-{s}", f"m46-team-{s}"
    with one_person(admin_engine, ours, T1, theirs) as uid:
        yield ours, theirs, uid


def person(actor: str) -> Principal:
    return Principal(actor_id=actor, roles=frozenset({"sandbox_approver"}), human=True, scope=Scope(tenant_id=T1, brand_id=None, property_id=None))


def asked_by(admin_engine, actor: str) -> dict:
    with admin_engine.begin() as conn:
        return dict(conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, asset_sha256, author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, 'm46 second account', :h, :w, 'standard', 'sandbox_review', 'PENDING', 'SYNTHETIC', true) RETURNING *"),
            {"a": uuid.uuid4(), "t": T1, "b": BRAND, "h": "4" * 64, "w": actor}).mappings().one())


@pytest.mark.parametrize("way", ["the platform asked", "the team asked"])
def test_one_person_with_two_accounts_is_never_the_second_person(db, admin_engine, pair, way):
    ours, theirs, uid = pair
    asks, decides = (ours, theirs) if way == "the platform asked" else (theirs, ours)
    row = asked_by(admin_engine, asks)
    aid, other = str(row["approval_id"]), person(f"m46-somebody-{uuid.uuid4().hex[:6]}")
    with db.scoped(T1) as conn:
        assert f"user:{uid}" in AD.forbidden_keys(conn, row, None) and AD._forbidden_all(conn, T1, [row])[aid] == AD.forbidden_keys(conn, row, None)
        assert AD.why_not_all(conn, person(decides), T1, [row]) == {aid: "OWN_WORK"} and AD.why_not_all(conn, other, T1, [row]) == {aid: None}
        assert SEP.is_same_person(conn, T1, person(decides), asks) and not SEP.is_same_person(conn, T1, other, asks)
        assert SEP.own_accounts(conn, T1, person(decides), [asks, "agent:A15", "somebody"]) == {asks}
        for decision in ("approve", "reject"):
            with pytest.raises(AD.DecisionRefused) as e:
                AD.decide(conn, row=row, p=person(decides), decision=decision, asset_hash=row["asset_sha256"])
            assert e.value.code == "SELF_APPROVAL"
        assert conn.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar() == T1  # still in the client's own scope
        assert conn.execute(text("SELECT decision FROM approvals WHERE approval_id = :a"), {"a": row["approval_id"]}).scalar() == "PENDING"


def test_both_lists_are_asked_and_the_one_of_the_platform_stays_closed_to_the_client(db, pair):
    ours, theirs, uid = pair
    with db.scoped(T1) as conn:
        assert AD.sign_ins(conn, T1, {ours, theirs, "agent:A15", "nobody"}) == {ours: uid, theirs: uid} and AD.sign_ins(conn, T1, set()) == {}
        assert conn.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar() == T1
        assert conn.execute(text("SELECT count(*) FROM tenant_memberships WHERE actor_id = :a"), {"a": ours}).scalar() == 0
    with db.scoped("platform-operator") as conn:
        assert AD.sign_ins(conn, "platform-operator", {ours, theirs}) == {ours: uid}
    with db.scoped(T1, BRAND) as conn:  # the brand of the scope is still there as well
        assert AD.human_key(conn, T1, ours) == f"user:{uid}" and conn.execute(text("SELECT current_setting('app.brand_id', true)")).scalar() == BRAND
