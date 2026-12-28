"""Mission 40 closure: Intelligence Hub API against the real DB (tenant isolation of competitor/source links, wire)."""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests.conftest import B1, B3, T1, T2, TOKEN_TABLE, TOKENS
from brain_nexus.tests.wire_rules import wire_errors

I = "/sandbox/v1/intelligence"
HA = {"Authorization": f"Bearer {TOKENS['publisher']}"}
HB = {"Authorization": f"Bearer {TOKENS['publisher_t2']}"}
WHOLE = secrets.token_urlsafe(32)  # the same work as ``publisher``, for the whole brand and not for one property
HW = {"Authorization": f"Bearer {WHOLE}"}


@pytest.fixture(scope="module")
def client(db, settings):
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(
        {**TOKEN_TABLE, WHOLE: {**TOKEN_TABLE[TOKENS["publisher"]], "actor_id": "actor-a1-whole", "property_id": None}})))


def _competitor(client) -> str:
    body = {"name": f"Closure Rival {uuid.uuid4().hex[:8]}"}
    r = client.post(f"{I}/competitors", headers=HA, params={"brand_id": B1}, json=body)  # Mission 46: watched for the whole brand
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    r = client.post(f"{I}/competitors", headers=HW, params={"brand_id": B1}, json=body)
    assert r.status_code == 201, r.text
    return str(r.json()["competitor_id"])


def test_other_tenant_cannot_link_a_source_to_a_foreign_competitor(client, admin_engine):
    cid = _competitor(client)
    name = f"foreign-link-{uuid.uuid4().hex[:8]}"
    r = client.post(f"{I}/sources", headers=HB, params={"brand_id": B3},
                    json={"source_type": "manual_entry", "name": name, "competitor_ids": [cid]})
    assert r.status_code == 404, r.text
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM research_sources WHERE name = :n"), {"n": name}).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM competitor_sources WHERE competitor_id = :c"),
                         {"c": cid}).scalar_one() == 0


def test_same_brand_link_is_scoped_and_wire_clean(client, admin_engine):
    cid = _competitor(client)
    body = {"source_type": "manual_entry", "name": f"own-{uuid.uuid4().hex[:8]}", "competitor_ids": [cid, cid]}
    r = client.post(f"{I}/sources", headers=HA, params={"brand_id": B1}, json=body)  # Mission 46: a source is read for the whole brand
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    r = client.post(f"{I}/sources", headers=HW, params={"brand_id": B1}, json=body)
    assert r.status_code == 201, r.text
    assert wire_errors(r.json()) == []
    got = client.get(f"{I}/competitors/{cid}", headers=HA, params={"brand_id": B1})
    assert got.status_code == 200 and got.json()["source_count"] == 1
    assert wire_errors(got.json()) == []
    with admin_engine.connect() as c:
        row = c.execute(text("SELECT tenant_id, brand_id FROM competitor_sources WHERE competitor_id = :c"),
                        {"c": cid}).one()
    assert tuple(row) == (T1, B1)
    assert client.get(f"{I}/competitors/{cid}", headers=HB, params={"brand_id": B3}).status_code == 404


def test_database_refuses_a_cross_brand_link_even_without_rls(client, admin_engine):
    cid = _competitor(client)
    with admin_engine.begin() as c:
        sid = c.execute(text("INSERT INTO research_sources (tenant_id, brand_id, source_type, name) "
                             "VALUES (:t, :b, 'manual_entry', :n) RETURNING source_id"),
                        {"t": T2, "b": B3, "n": f"b-src-{uuid.uuid4().hex[:8]}"}).scalar_one()
    with pytest.raises(IntegrityError):
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO competitor_sources (competitor_id, source_id, tenant_id, brand_id) "
                           "VALUES (:c, :s, :t, :b)"), {"c": cid, "s": sid, "t": T1, "b": B1})
