"""Mission 41 Lane D (operator-approved beyond RC4; OP-05, OP-17): dynamic taxonomy, per-client authorization and
per-brand niche selection, through the API and again in the database (FORCE RLS). Sandbox, pre-T00.

Two synthetic clients are onboarded through the platform API (``m41ld_support``); the sandbox seed is loaded as data.
Negatives: a client cannot manage the taxonomy; tenant A cannot see or assign tenant B's authorizations; a brand niche
outside the authorized set is refused by the API AND by the RLS policy; nodes are versioned and never deleted.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.wire_rules import wire_errors

W = S.world("ldtax")
A, B = W.clients
P = "/sandbox/v1/platform"
C = "/sandbox/v1/clients"


@pytest.fixture(scope="module")
def c(db, settings):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        yield client


@pytest.fixture(scope="module")
def nodes(c):
    return S.seed(c, W)


def _ok(r, code: int = 200):
    assert r.status_code == code, r.text
    body = r.json()
    assert wire_errors(body) == [], wire_errors(body)[:3]
    return body


# ---- the catalogue ---------------------------------------------------------------------------------------------
def test_seed_is_diverse_synthetic_labelled_and_idempotent(c, nodes):
    again = _ok(c.post(f"{P}/taxonomy/seed", headers=W.h("padmin1")))
    assert again["created"] == 0 and again["existing"] >= 41 and again["synthetic"] is True
    assert "not client data" in again["label"]
    industries = {p for p in nodes if "/" not in p}
    assert {"finance", "health-fitness", "food-beverage", "education", "travel-hospitality", "technology"} <= industries
    seeded = [n for n in nodes.values() if n["sandbox_seed"] == S.SEED_ID]
    assert {n["level"] for n in seeded} == {"industry", "category", "subcategory", "niche"}
    fx = nodes[S.FOREX_BEGINNERS]
    assert fx["path_label"] == "Finance > Trading > Forex > Forex education for beginners"
    assert [x["level"] for x in fx["path"]] == ["industry", "category", "subcategory", "niche"]
    assert fx["keywords"] and fx["effective_status"] == "active" and fx["version"] >= 1
    listing = _ok(c.get(f"{P}/taxonomy/nodes", headers=W.h("padmin1")))
    assert set(listing["counts"]) == {"industry", "category", "subcategory", "niche"}
    assert listing["sandbox_seed_nodes"] >= 41 and "Lane D" in listing["label"]


def test_only_a_human_platform_admin_manages_the_taxonomy(c, nodes):
    body = {"level": "industry", "slug": f"x-{uuid.uuid4().hex[:6]}", "name": "Client-made industry"}
    for key, code, err in ((f"{A}:admin1", 403, "PLATFORM_ADMIN_REQUIRED"), ("pbot", 403, "FORBIDDEN"),
                           (f"{A}-one:editor", 403, "PLATFORM_ADMIN_REQUIRED")):
        r = c.post(f"{P}/taxonomy/nodes", headers=W.h(key), json=body)
        assert (r.status_code, r.json()["error_code"]) == (code, err), r.text
    assert c.post(f"{P}/taxonomy/nodes", headers=W.h(f"{A}:viewer"), json=body).status_code == 403
    nid = nodes[S.FOREX]["node_id"]
    for key in (f"{A}:admin1", f"{B}:admin1"):
        assert c.get(f"{P}/taxonomy/nodes", headers=W.h(key)).status_code == 403
        assert c.patch(f"{P}/taxonomy/nodes/{nid}", headers=W.h(key),
                       json={"expected_version": 1, "name": "hijack"}).status_code == 403
        assert c.post(f"{P}/taxonomy/nodes/{nid}/retire", headers=W.h(key),
                      json={"expected_version": 1, "reason": "client tries"}).status_code == 403
        assert c.post(f"{P}/taxonomy/seed", headers=W.h(key)).status_code == 403
    assert c.get(f"{P}/taxonomy/nodes", headers=W.h("padmin1")).json()["nodes"]  # unchanged and readable
    assert c.post(f"{P}/taxonomy/nodes", headers=W.h("padmin1"), json={**body, "extra": 1}).status_code == 422


def test_node_lifecycle_is_versioned_audited_and_never_deletes(c, db, admin_engine, nodes):
    t = uuid.uuid4().hex[:6]

    def mk(level, slug, parent=None, **kw):
        return _ok(c.post(f"{P}/taxonomy/nodes", headers=W.h("padmin1"),
                          json={"level": level, "slug": slug, "name": f"LD {slug}", "parent_id": parent, **kw}), 201)

    ind = mk("industry", f"ld-ind-{t}", keywords=["Alpha", "alpha", " Beta  Gamma "])
    assert ind["keywords"] == ["alpha", "beta gamma"] and ind["version"] == 1
    cat = mk("category", f"ld-cat-{t}", ind["node_id"])
    cat2 = mk("category", f"ld-cat2-{t}", ind["node_id"])
    sub = mk("subcategory", f"ld-sub-{t}", cat["node_id"])
    niche = mk("niche", f"ld-niche-{t}", sub["node_id"])
    r = c.post(f"{P}/taxonomy/nodes", headers=W.h("padmin1"),
               json={"level": "niche", "slug": f"bad-{t}", "name": "x", "parent_id": cat["node_id"]})
    assert (r.status_code, r.json()["error_code"]) == (422, "LEVEL_MISMATCH")
    r = c.post(f"{P}/taxonomy/nodes", headers=W.h("padmin1"),
               json={"level": "subcategory", "slug": f"ld-sub-{t}", "name": "dup", "parent_id": cat["node_id"]})
    assert (r.status_code, r.json()["error_code"]) == (409, "NODE_EXISTS")

    nid = niche["node_id"]
    ren = _ok(c.patch(f"{P}/taxonomy/nodes/{nid}", headers=W.h("padmin1"),
                      json={"expected_version": 1, "name": "LD renamed niche", "reason": "clearer name"}))
    assert ren["version"] == 2 and ren["name"] == "LD renamed niche"
    stale = c.patch(f"{P}/taxonomy/nodes/{nid}", headers=W.h("padmin1"), json={"expected_version": 1, "name": "x"})
    assert (stale.status_code, stale.json()["error_code"]) == (409, "VERSION_CONFLICT")
    bad_move = c.post(f"{P}/taxonomy/nodes/{sub['node_id']}/move", headers=W.h("padmin1"),
                      json={"expected_version": 1, "parent_id": ind["node_id"]})
    assert (bad_move.status_code, bad_move.json()["error_code"]) == (422, "LEVEL_MISMATCH")
    moved = _ok(c.post(f"{P}/taxonomy/nodes/{sub['node_id']}/move", headers=W.h("padmin1"),
                       json={"expected_version": 1, "parent_id": cat2["node_id"], "reason": "regroup"}))
    assert moved["parent_id"] == cat2["node_id"] and moved["path_label"].startswith(f"LD ld-ind-{t} > LD ld-cat2-{t}")

    busy = c.post(f"{P}/taxonomy/nodes/{sub['node_id']}/retire", headers=W.h("padmin1"),
                  json={"expected_version": 2, "reason": "too broad"})
    assert (busy.status_code, busy.json()["error_code"]) == (409, "NODE_HAS_ACTIVE_CHILDREN")
    assert c.post(f"{P}/taxonomy/nodes/{nid}/retire", headers=W.h("padmin1"),
                  json={"expected_version": 2, "reason": "x"}).status_code == 422  # a reason of 3+ characters
    ret = _ok(c.post(f"{P}/taxonomy/nodes/{nid}/retire", headers=W.h("padmin1"),
                     json={"expected_version": 2, "reason": "merged elsewhere"}))
    assert ret["status"] == ret["effective_status"] == "retired" and ret["retired_by"] and ret["retired_at"]
    again = c.post(f"{P}/taxonomy/nodes/{nid}/retire", headers=W.h("padmin1"),
                   json={"expected_version": 3, "reason": "again please"})
    assert (again.status_code, again.json()["error_code"]) == (409, "NO_CHANGE")
    back = _ok(c.post(f"{P}/taxonomy/nodes/{nid}/restore", headers=W.h("padmin1"),
                      json={"expected_version": 3, "reason": "still needed"}))
    assert back["status"] == "active" and back["retired_at"] is None and back["version"] == 4

    detail = _ok(c.get(f"{P}/taxonomy/nodes/{nid}", headers=W.h("padmin1")))
    assert [v["action"] for v in sorted(detail["versions"], key=lambda v: v["version"])] == \
        ["create", "rename", "retire", "restore"]
    assert {v["actor_id"] for v in detail["versions"]} == {W.spec("padmin1")["actor_id"]}
    assert detail["versions"][0]["reason"] == "still needed"
    sub_detail = _ok(c.get(f"{P}/taxonomy/nodes/{sub['node_id']}", headers=W.h("padmin1")))
    assert [k["node_id"] for k in sub_detail["children"]] == [nid]
    assert c.get(f"{P}/taxonomy/nodes/{uuid.uuid4()}", headers=W.h("padmin1")).status_code == 404
    assert c.get(f"{P}/taxonomy/nodes/not-a-uuid", headers=W.h("padmin1")).status_code == 422

    with pytest.raises(DBAPIError):  # never hard-deleted, not even by the database owner
        with admin_engine.begin() as conn:
            conn.execute(text("DELETE FROM taxonomy_nodes WHERE node_id = :n"), {"n": nid})
    with admin_engine.connect() as conn:  # every change is in the operator's audit chain (K01 envelope)
        events = [r[0] for r in conn.execute(text(
            "SELECT event->'envelope'->>'event_type' FROM audit_log WHERE tenant_id = :t AND"
            " event->'envelope'->>'task_id' = :n ORDER BY chain_index"), {"t": S.OP, "n": nid})]
    assert events == ["platform.taxonomy.node_created", "platform.taxonomy.node_updated",
                      "platform.taxonomy.node_retired", "platform.taxonomy.node_restored"]


# ---- client authorization -------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def authorized(c, nodes):
    """A: Finance > Trading (subtree). B: Health & Fitness (subtree)."""
    out = {}
    for tenant, path in ((A, S.TRADING), (B, S.FITNESS)):
        r = _ok(c.post(f"{P}/clients/{tenant}/taxonomy", headers=W.h("padmin1"),
                       json={"node_id": nodes[path]["node_id"], "reason": "Lane D test scope"}), 201)
        assert r["created"] is True and r["node"]["node_id"] == nodes[path]["node_id"]
        out[tenant] = r
    dup = c.post(f"{P}/clients/{A}/taxonomy", headers=W.h("padmin1"), json={"node_id": nodes[S.TRADING]["node_id"]})
    assert dup.status_code == 200 and dup.json()["created"] is False  # idempotent
    return out


def test_authorization_is_platform_only_and_tenant_isolated(c, db, nodes, authorized):
    fit = nodes[S.HOME_WORKOUTS]["node_id"]
    for key in (f"{A}:admin1", f"{A}-one:editor"):
        r = c.post(f"{P}/clients/{A}/taxonomy", headers=W.h(key), json={"node_id": fit})
        assert r.status_code == 403, r.text  # a client can never authorize itself
    assert c.post(f"{P}/clients/{S.OP}/taxonomy", headers=W.h("padmin1"),
                  json={"node_id": fit}).json()["error_code"] == "VALIDATION_FAILED"
    assert c.post(f"{P}/clients/ld-nobody-{uuid.uuid4().hex[:6]}/taxonomy", headers=W.h("padmin1"),
                  json={"node_id": fit}).status_code == 404

    mine = _ok(c.get(f"{C}/{A}/taxonomy", headers=W.h(f"{A}:admin1")))
    paths = {n["path_label"] for n in mine["nodes"]}
    assert "Finance > Trading > Forex > Forex education for beginners" in paths
    assert not any(p.startswith("Health & Fitness") for p in paths)
    assert all(n["authorization_id"] == authorized[A]["authorization_id"] for n in mine["nodes"])
    assert _ok(c.get(f"{C}/{A}/taxonomy", headers=W.h(f"{A}:viewer")))["nodes"]  # client viewers read their own
    assert _ok(c.get(f"{C}/{A}/taxonomy", headers=W.h(f"{A}-two:viewer")))["nodes"]
    for key in (f"{A}:admin1", f"{A}:viewer", f"{A}-one:editor"):
        r = c.get(f"{C}/{B}/taxonomy", headers=W.h(key))
        assert (r.status_code, r.json()["error_code"]) == (403, "SCOPE_DENIED"), r.text
    r = c.post(f"{P}/clients/{B}/taxonomy/{authorized[B]['authorization_id']}/revoke", headers=W.h(f"{A}:admin1"),
               json={"reason": "tenant A tries"})
    assert r.status_code == 403
    r = c.post(f"{P}/clients/{A}/taxonomy/{authorized[B]['authorization_id']}/revoke", headers=W.h("padmin1"),
               json={"reason": "wrong client id"})
    assert r.status_code == 404  # an authorization is addressed only inside its own client

    m = _ok(c.get(f"{P}/taxonomy/authorizations", headers=W.h("padmin1")))
    cells = {(x["tenant_id"], x["node_id"]) for x in m["authorizations"]}
    assert {(A, nodes[S.TRADING]["node_id"]), (B, nodes[S.FITNESS]["node_id"])} <= cells
    assert {A, B} <= {x["tenant_id"] for x in m["clients"]} and S.OP not in {x["tenant_id"] for x in m["clients"]}
    assert {n["level"] for n in m["nodes"]} == {"industry", "category"}
    assert c.get(f"{P}/taxonomy/authorizations", headers=W.h(f"{A}:admin1")).status_code == 403

    with db.scoped(A) as conn:  # RLS: B's authorizations do not exist for A, and A cannot write its own
        assert conn.execute(text("SELECT count(*) FROM client_taxonomy_authorizations WHERE tenant_id = :t"),
                            {"t": B}).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM client_taxonomy_authorizations")).scalar_one() == 1
    with pytest.raises(DBAPIError):
        with db.scoped(A) as conn:
            conn.execute(text("INSERT INTO client_taxonomy_authorizations (tenant_id, node_id, granted_by)"
                              " VALUES (:t, :n, 'self')"), {"t": A, "n": fit})


# ---- brand niche selection ----------------------------------------------------------------------------------------
def test_brand_niches_only_inside_the_authorized_set(c, db, nodes, authorized):
    fx, risk = nodes[S.FOREX_BEGINNERS]["node_id"], nodes[S.FOREX_RISK]["node_id"]
    fit = nodes[S.HOME_WORKOUTS]["node_id"]
    url = f"{C}/{A}/brands/{A}-one/niches"
    out = _ok(c.put(url, headers=W.h(f"{A}:admin1"), json={"node_ids": [fx, risk], "primary_node_id": fx}))
    assert {s["node_id"] for s in out["selections"]} == {fx, risk} and out["changes"]["added"]
    assert [s["node_id"] for s in out["selections"] if s["is_primary"]] == [fx]
    assert all(s["usable"] for s in out["selections"]) and out["active_knowledge_grants"] == 0
    assert {n["node_id"] for n in out["available"]} >= {fx, risk} and fit not in {n["node_id"] for n in out["available"]}

    r = c.put(url, headers=W.h(f"{A}:admin1"), json={"node_ids": [fx, fit]})
    assert (r.status_code, r.json()["error_code"]) == (403, "NICHE_NOT_AUTHORIZED") and r.json()["details"]["node_ids"] \
        == [fit]
    for key in (f"{A}-one:editor", f"{A}:viewer", f"{A}:approver", f"{B}:admin1"):
        assert c.put(url, headers=W.h(key), json={"node_ids": [fx]}).status_code == 403, key
    assert c.put(f"{C}/{A}/brands/{A}-one/niches", headers=W.h(f"{A}:admin1"),
                 json={"node_ids": [fx], "primary_node_id": risk}).status_code == 422
    assert c.put(f"{C}/{A}/brands/{B}-one/niches", headers=W.h(f"{A}:admin1"), json={"node_ids": [fx]}).status_code \
        == 404  # another client's brand does not exist in A's scope
    assert _ok(c.get(url, headers=W.h(f"{A}-one:viewer")))["selections"]
    assert c.get(url, headers=W.h(f"{A}-two:editor")).status_code == 403  # another brand's member
    assert c.get(url, headers=W.h(f"{B}:admin1")).status_code == 403

    with pytest.raises(DBAPIError):  # the database refuses the same thing (policy WITH CHECK)
        with db.scoped(A, f"{A}-one") as conn:
            conn.execute(text("INSERT INTO brand_niche_selections (tenant_id, brand_id, node_id, selected_by)"
                              " VALUES (:t, :b, :n, 'direct')"), {"t": A, "b": f"{A}-one", "n": fit})
    with db.scoped(A, f"{A}-two") as conn:  # brand predicate: brand two sees none of brand one's selections
        assert conn.execute(text("SELECT count(*) FROM brand_niche_selections WHERE brand_id = :b"),
                            {"b": f"{A}-one"}).scalar_one() == 0
    with db.scoped(B, f"{B}-one") as conn:
        assert conn.execute(text("SELECT count(*) FROM brand_niche_selections WHERE tenant_id = :t"),
                            {"t": A}).scalar_one() == 0

    # B's own admin may select inside B's authorized subtree only
    _ok(c.put(f"{C}/{B}/brands/{B}-one/niches", headers=W.h(f"{B}:admin1"), json={"node_ids": [fit]}))
    assert c.put(f"{C}/{B}/brands/{B}-one/niches", headers=W.h(f"{B}:admin1"),
                 json={"node_ids": [fx]}).json()["error_code"] == "NICHE_NOT_AUTHORIZED"


def test_revoked_or_retired_nodes_stay_visible_but_unusable(c, nodes):
    t = uuid.uuid4().hex[:6]
    ind = _ok(c.post(f"{P}/taxonomy/nodes", headers=W.h("padmin1"),
                     json={"level": "industry", "slug": f"ld-r-{t}", "name": f"LD revoke {t}"}), 201)
    cat = _ok(c.post(f"{P}/taxonomy/nodes", headers=W.h("padmin1"), json={
        "level": "category", "slug": "cat", "name": "Cat", "parent_id": ind["node_id"]}), 201)
    sub = _ok(c.post(f"{P}/taxonomy/nodes", headers=W.h("padmin1"), json={
        "level": "subcategory", "slug": "sub", "name": "Sub", "parent_id": cat["node_id"]}), 201)
    n1 = _ok(c.post(f"{P}/taxonomy/nodes", headers=W.h("padmin1"), json={
        "level": "niche", "slug": "n1", "name": "N1", "parent_id": sub["node_id"]}), 201)
    n2 = _ok(c.post(f"{P}/taxonomy/nodes", headers=W.h("padmin1"), json={
        "level": "niche", "slug": "n2", "name": "N2", "parent_id": sub["node_id"]}), 201)
    auth = _ok(c.post(f"{P}/clients/{A}/taxonomy", headers=W.h("padmin1"), json={"node_id": cat["node_id"]}), 201)
    url = f"{C}/{A}/brands/{A}-two/niches"
    _ok(c.put(url, headers=W.h(f"{A}:admin1"), json={"node_ids": [n1["node_id"], n2["node_id"]]}))
    _ok(c.post(f"{P}/taxonomy/nodes/{n2['node_id']}/retire", headers=W.h("padmin1"),
               json={"expected_version": 1, "reason": "no longer offered"}))
    sel = {s["node_id"]: s for s in _ok(c.get(url, headers=W.h(f"{A}:admin1")))["selections"]}
    assert sel[n1["node_id"]]["usable"] is True
    assert (sel[n2["node_id"]]["usable"], sel[n2["node_id"]]["unusable_reason"]) == (False, "node retired")
    _ok(c.post(f"{P}/clients/{A}/taxonomy/{auth['authorization_id']}/revoke", headers=W.h("padmin1"),
               json={"reason": "contract scope reduced"}))
    sel = {s["node_id"]: s for s in _ok(c.get(url, headers=W.h(f"{A}:admin1")))["selections"]}
    assert sel[n1["node_id"]]["usable"] is False
    assert sel[n1["node_id"]]["unusable_reason"] == "no longer inside an authorized subtree"
    r = c.put(url, headers=W.h(f"{A}:admin1"), json={"node_ids": [n1["node_id"]]})
    assert r.json()["error_code"] == "NICHE_NOT_AUTHORIZED"  # nothing new may be selected there
    cleared = _ok(c.put(url, headers=W.h(f"{A}:admin1"), json={"node_ids": []}))
    assert cleared["selections"] == [] and set(cleared["changes"]["removed"]) == {n1["node_id"], n2["node_id"]}
    again = c.post(f"{P}/clients/{A}/taxonomy/{auth['authorization_id']}/revoke", headers=W.h("padmin1"),
                   json={"reason": "twice"})
    assert again.status_code == 404  # final once revoked
