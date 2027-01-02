"""Mission 48, fault scenario R1.14: a property that is only a draft stays off although another property of the same brand is active (PROPOSED)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.core import property_gate as G
from brain_nexus.tests.conftest import T1

BRAND = "brand-m48-mask"


@pytest.fixture(scope="module")
def two(db, admin_engine, as_in_production):
    """One active property with everything on, one draft with everything off (as the product makes a new one)."""
    on, draft = f"m48-on-{uuid.uuid4().hex[:6]}", f"m48-draft-{uuid.uuid4().hex[:6]}"
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M48 mask (tests)') ON CONFLICT DO NOTHING"), {"b": BRAND, "t": T1})
        for p in (on, draft):
            c.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class) VALUES (:p, :t, :b, :p, 'STANDARD')"),
                      {"p": p, "t": T1, "b": BRAND})
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE properties SET status='active', switches=CAST(:s AS jsonb) WHERE property_id=:p"), {"s": G.ALL_ON, "p": on})
        # the shared fixture makes every property ready; the product makes a draft with everything off
        c.execute(text("UPDATE properties SET status='draft', switches='{}', carried_over=false WHERE property_id=:p"), {"p": draft})
    yield on, draft
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM properties WHERE brand_id=:b"), {"b": BRAND})


@pytest.mark.parametrize("function", G.FUNCTIONS)
def test_r1_14_the_active_property_never_answers_for_the_draft(db, two, function):
    on, draft = two
    with db.scoped(T1, BRAND) as conn:
        assert G.check(conn, T1, BRAND, function, on).allowed
        for kw in ({}, {"every": True}):
            a = G.check(conn, T1, BRAND, function, draft, **kw)
            assert (a.allowed, a.code, a.property_id) == (False, G.NOT_ACTIVE, draft)
        # work of the whole brand goes on, and it goes on under the active one, never under the draft
        assert G.check(conn, T1, BRAND, function).property_id == on
        assert G.check(conn, T1, BRAND, function, every=True).property_id == on


def test_r1_14_a_draft_has_no_way_out_and_a_switch_alone_does_not_help(db, two, admin_engine):
    _, draft = two
    with db.scoped(T1, BRAND) as conn:
        for platform, fmt in (("youtube", "long_video"), ("whatsapp", "channel_update"), ("telegram", "text"), ("facebook", "text")):
            assert G.route_refusal(conn, T1, draft, platform=platform, account_id="none", fmt=fmt, automatic=True) == (G.DENY, "ROUTE_NOT_REGISTERED")
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE properties SET switches=CAST(:s AS jsonb) WHERE property_id=:p"), {"s": G.ALL_ON, "p": draft})
    with db.scoped(T1, BRAND) as conn:
        assert G.check(conn, T1, BRAND, "publishing", draft).code == G.NOT_ACTIVE
