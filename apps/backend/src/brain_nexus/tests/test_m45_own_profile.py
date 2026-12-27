"""Mission 45: a person changes the own name, only the own, and no record is rewritten by it (throwaway DB, real routes)."""

from __future__ import annotations

import secrets

import pytest
from sqlalchemy import text

from brain_nexus.core.clients import ClientError
from brain_nexus.core.own_profile import clean_name
from brain_nexus.scenarios import inprocess

T1, T2, B1, B2 = "tenant-m45-own-a", "tenant-m45-own-b", "brand-m45-own-a", "brand-m45-own-b"
P = {"ann": (T1, ["publisher"]), "bob": (T1, ["publisher"]), "out": (T1, ["publisher"]), "nolist": (T1, ["publisher"]),
     "reader": (T1, ["client_viewer"]), "other": (T2, ["publisher"]), "agent": (T1, ["agent"])}
TOK = {k: secrets.token_urlsafe(32) for k in P}
TABLE = {TOK[k]: {"actor_id": f"m45own-{k}", "roles": r, "tenant_id": t, "brand_id": None, "property_id": None, "human": k != "agent"}
         for k, (t, r) in P.items()}
URL = "/sandbox/v1/me/profile"


@pytest.fixture(scope="module")
def c(db, settings, admin_engine):
    with admin_engine.begin() as x:
        x.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:a, 'Own one'), (:b, 'Own two')"), {"a": T1, "b": T2})
    for t, b in ((T1, B1), (T2, B2)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=f"prop-{b}")
    with admin_engine.begin() as x:
        for k, name, status in (("ann", "Ann", "active"), ("bob", "Bob", "active"), ("out", "Out", "disabled"), ("reader", "Reader", "active"),
                                ("other", "Other", "active")):
            x.execute(text("INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, status, created_by, updated_by)"
                           " VALUES (:t, :a, :n, :r, :s, 'm45', 'm45')"), {"t": P[k][0], "a": f"m45own-{k}", "n": name, "r": P[k][1], "s": status})
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client


def get(c, who):
    r = c.get(URL, headers={"Authorization": f"Bearer {TOK[who]}"})
    assert r.status_code == 200, r.text
    return r.json()


def put(c, who, name, version):
    return c.put(URL, headers={"Authorization": f"Bearer {TOK[who]}"}, json={"display_name": name, "expected_version": version})


def test_the_new_name_is_stored_and_the_record_keeps_the_person(c, admin_engine):
    before = get(c, "ann")
    assert before["may_rename"] and before["every_brand"] and [b["brand_id"] for b in before["brands"]] == [B1]
    r = put(c, "ann", "  Ann   of Sales ", before["version"])
    assert r.status_code == 200, r.text
    assert get(c, "ann")["display_name"] == "Ann of Sales" and get(c, "ann")["actor_id"] == "m45own-ann"
    assert put(c, "ann", "Too late", before["version"]).json()["error_code"] == "VERSION_CONFLICT"
    now = get(c, "ann")["version"]
    assert put(c, "ann", "Ann of Sales", now).json()["version"] == now  # the same name changes nothing
    with admin_engine.begin() as x:
        n = x.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND"
                           " event->'envelope'->>'event_type'='team.member_renamed_self'"), {"t": T1}).scalar()
        row = x.execute(text("SELECT roles, status FROM client_team_members WHERE tenant_id=:t AND actor_id='m45own-ann'"), {"t": T1}).one()
    assert n == 1 and list(row) == [["publisher"], "active"]


def test_nobody_takes_the_name_of_a_colleague(c):
    v = get(c, "bob")["version"]
    assert put(c, "bob", "OUT", v).json()["error_code"] == "NAME_TAKEN"
    assert get(c, "bob")["display_name"] == "Bob"
    assert put(c, "other", "Bob", get(c, "other")["version"]).status_code == 200  # another client knows nothing of this name
    assert get(c, "bob")["display_name"] == "Bob"


@pytest.mark.parametrize("who", ["reader", "nolist", "out", "agent"])
def test_who_may_not_is_told_why_and_refused(c, who):
    r = put(c, who, "Somebody", 0)
    assert r.status_code == 403, (who, r.text)
    if who != "agent":
        seen = get(c, who)
        assert seen["may_rename"] is False and seen["reason"]


@pytest.mark.parametrize("bad", ["", "   ", "a\u202eb", "a\u0000b", "x" * 81])
def test_a_name_is_one_line_of_visible_characters(bad):
    with pytest.raises(ClientError):
        clean_name(bad)


def test_no_sign_in_no_name(c):
    assert c.get(URL).status_code == 401
    assert c.put(URL, json={"display_name": "X", "expected_version": 0}).status_code == 401
