"""Mission 45 (O61-O65): the number of pieces a brand makes at the same time. Counted from the stored runs, proposed by the
capacity review, approved by a second person, and then followed by the queue. Never above the limit of the client, never for
a state that has changed, never decided by the person who asked."""

from __future__ import annotations

import json
import secrets
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import brand_places as BP
from brain_nexus.sandbox import brand_places_router
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.workflows.automation import places as PL

BA, BC, BB, BD = "brand-m45c-a", "brand-m45c-c", "brand-m45c-b", "brand-m45c-d"
SPECS = {
    "author": {"actor_id": "m45c-author", "roles": ["publisher", "brand_editor", "sandbox_approver"], "tenant_id": T1, "brand_id": BA},
    "busy": {"actor_id": "m45c-busy", "roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": BD},
    "approver": {"actor_id": "m45c-approver", "roles": ["sandbox_approver"], "tenant_id": T1},
    "admin": {"actor_id": "m45c-admin", "roles": ["tenant_admin"], "tenant_id": T1},
    "viewer": {"actor_id": "m45c-viewer", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": BA},
    "other": {"actor_id": "m45c-other", "roles": ["publisher", "brand_editor"], "tenant_id": T2, "brand_id": BB},
}
TOK = {k: secrets.token_urlsafe(32) for k in SPECS}
TABLE = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, **v} for k, v in SPECS.items()}
F = "/sandbox/v1/factory"


def H(who):
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45c-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def c(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m45c-runs")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m45c-cfg") / "absent.json"))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    mp.setattr(brand_places_router, "memory_used", lambda: 40.0)
    for t, b in ((T1, BA), (T1, BC), (T1, BD), (T2, BB)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=f"prop-{b}")
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO client_entitlements (tenant_id, max_concurrent_runs, updated_by) VALUES (:t, 4, 'm45c')"
                          " ON CONFLICT (tenant_id) DO UPDATE SET max_concurrent_runs = 4"), {"t": T1})
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:900]}"
    return r.json()


def refused(r, status, code):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:500]


def runs(admin_engine, brand, rows):
    """Stored runs as the queue leaves them: (status, minutes ago created, started, finished)."""
    aid, out = uuid.uuid4(), []
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO automations (automation_id, tenant_id, brand_id, name, template_id, status, approved_version,"
                          " created_by) VALUES (:a, :t, :b, 'M45 places', 'whatsapp_educational', 'active', 1, 'm45c')"),
                     {"a": aid, "t": T1, "b": brand})
        for status, made, began, ended in rows:
            rid = uuid.uuid4()
            conn.execute(text(
                "INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, trigger, idempotency_key,"
                " created_by, status, created_at, started_at, finished_at, detail) VALUES (:r, :t, :b, :a, 1, 'schedule', :k, 'm45c',"
                " :s, now() - make_interval(mins => :c), now() - make_interval(mins => CAST(:st AS int)), now() -"
                " make_interval(mins => CAST(:f AS int)), CAST(:d AS jsonb))"),
                {"r": rid, "t": T1, "b": brand, "a": aid, "k": f"m45c-{rid}", "s": status, "c": made, "st": began, "f": ended,
                 "d": json.dumps({"plan": {}})})
            out.append(rid)
    return out


def review(c, who="author", brand=BA, **over):
    return c.post(f"{F}/measured", headers=H(who), json={"brand_id": brand, "hours": 24, "longest_wait_minutes": 60, **over})


def places(c, who="author", brand=BA):
    return ok(c.get(f"{F}/places", headers=H(who), params={"brand_id": brand}))


def decide(c, aid, who="approver", decision="approve", sha=None):
    return c.post(f"/sandbox/v1/approvals/{aid}/decision", headers=H(who), json={"decision": decision, "asset_hash": sha})


def hash_of(db, aid):
    with db.scoped(T1) as conn:
        return conn.execute(text("SELECT asset_sha256 FROM approvals WHERE approval_id=:a"), {"a": uuid.UUID(aid)}).scalar_one()


def why(db, brand):
    with db.scoped(T1) as conn:
        r = conn.execute(text("SELECT * FROM automation_runs WHERE tenant_id=:t AND brand_id=:b AND status='queued'"),
                         {"t": T1, "b": brand}).mappings().first()
        return PL.why_wait(conn, T1, dict(r), running=2, client_limit=4)


def test_without_stored_work_there_is_nothing_to_propose(c):
    assert places(c)["in_force"] == places(c)["client_limit"] == 4 and places(c)["current"] is None
    r = ok(review(c), 202)
    assert r["approval_id"] is None and r["measured_here"] and not r["activated"], r
    assert places(c)["in_force"] == 4


def test_a_quiet_brand_gets_fewer_places_after_a_second_person_agreed_and_the_queue_follows(c, db, admin_engine):
    # one short run in every window of two hours of the last day
    runs(admin_engine, BA, [("succeeded", 120 * i + 5, 120 * i + 4, 120 * i - 5) for i in range(1, 12)])
    w = places(c)["windows"]
    assert len(w) == 12 and sum(x["arrivals"] for x in w) == 11 and sum(x["completed"] for x in w) == 11
    r = ok(review(c), 202)
    assert (r["action"], r["current_workers"], r["recommended_workers"]) == ("scale_down", 4, 2) and r["approval_id"], r
    assert not r["activated"] and places(c)["in_force"] == 4  # a proposal changes nothing
    sha = hash_of(db, r["approval_id"])
    assert decide(c, r["approval_id"], who="author", sha=sha).json()["error_code"] == "SELF_APPROVAL"
    refused(decide(c, r["approval_id"], sha="0" * 64), 409, "ASSET_HASH_MISMATCH")
    assert places(c)["in_force"] == 4
    ok(decide(c, r["approval_id"], sha=sha))
    now = places(c)
    assert now["in_force"] == 2 and now["current"]["decided_by"] == "m45c-approver" and now["current"]["places_before"] == 4
    listed = ok(c.get(f"{F}/proposals", headers=H("author"), params={"brand_id": BA}))["items"]
    assert next(x for x in listed if x["execution_id"] == r["execution_id"])["activated"] is True
    # the queue: two are running, the third waits although the client has free places; the other brand starts
    going = runs(admin_engine, BA, [("running", 5, 4, None), ("running", 5, 4, None), ("queued", 3, None, None)])
    other = runs(admin_engine, BC, [("queued", 3, None, None)])
    try:
        assert why(db, BA) == "BRAND_LIMIT" and why(db, BC) != "BRAND_LIMIT" and PL.TEXT["BRAND_LIMIT"]
        # a person ends it again, with a reason; a member without the right does not
        body = {"brand_id": BA, "reason": "a campaign starts tomorrow"}
        refused(c.post(f"{F}/places/end", headers=H("author"), json=body), 403, "CLIENT_ADMIN_REQUIRED")
        assert ok(c.post(f"{F}/places/end", headers=H("admin"), json=body))["in_force"] == 4
        refused(c.post(f"{F}/places/end", headers=H("admin"), json=body), 409, "NOTHING_TO_END")
        assert why(db, BA) != "BRAND_LIMIT" and places(c)["earlier"][0]["end_reason"] == "a campaign starts tomorrow"
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text("UPDATE automation_runs SET status='cancelled', finished_at=now() WHERE run_id = ANY(:r)"),
                         {"r": [*going, *other]})


def test_a_long_overload_raises_the_number_step_by_step_and_it_goes_back_afterwards(c, db, admin_engine):
    """TR07-02: not a short rush, but a whole day in which more arrives than one place can make."""
    def later(sql, **kw):  # time goes on: the same records, seen some days later
        with admin_engine.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text(sql), {"b": BD, **kw})

    def agreed(r):
        ok(decide(c, r["approval_id"], sha=hash_of(db, r["approval_id"])))
        return places(c, "busy", BD)["in_force"]

    ask = {"who": "busy", "brand": BD, "provider_pieces_per_hour": 100}
    with db.scoped(T1, BD) as conn:
        conn.execute(text("INSERT INTO brand_places (tenant_id, brand_id, places, places_before, execution_id, approval_id, decided_by)"
                          " VALUES (:t, :b, 1, 4, gen_random_uuid(), gen_random_uuid(), 'm45c')"), {"t": T1, "b": BD})
    later("UPDATE brand_places SET since = since - interval '3 days' WHERE brand_id=:b")
    # every two hours six new pieces, and one place makes four of them
    made = [("succeeded", 120 * i - 2, 120 * i - 10 - 25 * k, 120 * i - 33 - 25 * k) for i in range(1, 13) for k in range(4)]
    waiting = [("queued", 120 * i - 2, None, None) for i in range(1, 13) for _ in range(2)]
    runs(admin_engine, BD, made + waiting)
    v = places(c, "busy", BD)
    assert v["in_force"] == 1 and v["waiting"] == 24 and v["windows"][-1]["backlog_end"] == 24 > v["windows"][0]["backlog_end"]

    unknown = ok(review(c, "busy", BD), 202)
    assert unknown["approval_id"] is None and places(c, "busy", BD)["in_force"] == 1  # what the accounts allow is not known: no rise
    r = ok(review(c, **ask), 202)
    assert (r["action"], r["current_workers"], r["recommended_workers"]) == ("scale_up", 1, 2) and r["approval_id"], r  # at most twice as many
    assert places(c, "busy", BD)["in_force"] == 1 and agreed(r) == 2

    soon = ok(review(c, **ask), 202)
    assert soon["approval_id"] is None and any("cool-down" in x for x in soon["holds"]), soon  # not two steps at once
    later("UPDATE brand_places SET since = since - interval '2 hours' WHERE brand_id=:b AND ended_at IS NULL")
    r = ok(review(c, **ask), 202)
    assert (r["action"], r["current_workers"], r["recommended_workers"]) == ("scale_up", 2, 4) and agreed(r) == 4, r
    later("UPDATE brand_places SET since = since - interval '2 hours' WHERE brand_id=:b AND ended_at IS NULL")
    full = ok(review(c, **ask), 202)
    assert full["action"] == "backpressure" and full["approval_id"] is None, full  # never above the limit of the client
    assert places(c, "busy", BD)["in_force"] == places(c, "busy", BD)["client_limit"] == 4

    # days later: the overload is over, one short piece in two hours, one still running
    later("UPDATE automation_runs SET status = CASE WHEN status='queued' THEN 'cancelled' ELSE status END, created_at = created_at -"
          " interval '3 days', started_at = started_at - interval '3 days', finished_at = coalesce(finished_at, created_at) - interval '3 days'"
          " WHERE brand_id=:b")
    runs(admin_engine, BD, [("succeeded", 120 * i + 5, 120 * i + 4, 120 * i - 5) for i in range(1, 12)])
    r = ok(review(c, **ask), 202)
    assert (r["action"], r["current_workers"], r["recommended_workers"]) == ("scale_down", 4, 2), r
    going = runs(admin_engine, BD, [("running", 5, 4, None)])
    try:
        assert agreed(r) == 2
        with admin_engine.connect() as conn:  # fewer places stop no piece that is being made
            assert conn.execute(text("SELECT status FROM automation_runs WHERE run_id=:r"), {"r": going[0]}).scalar_one() == "running"
        assert [(h["places_before"], h["places"]) for h in reversed(places(c, "busy", BD)["earlier"])] == [(4, 1), (1, 2), (2, 4)]
    finally:
        later("UPDATE automation_runs SET status='cancelled', finished_at=now() WHERE brand_id=:b AND status='running'")


def test_an_approval_for_a_state_that_has_changed_applies_nothing(c, db, settings, admin_engine):
    row = {"tenant_id": T1, "brand_id": BA, "execution_id": uuid.uuid4(), "approval_id": uuid.uuid4(),
           "result": {"diagnosis": {"current_workers": 3, "recommended_workers": 2}}}
    out = BP.on_decision(db, settings, row, "GO", "m45c-approver")
    assert out["activated"] is False and "changed" in out["why"] and places(c)["in_force"] == 4
    row["result"]["diagnosis"] = {"current_workers": 4, "recommended_workers": 9}
    assert "may run 4" in BP.on_decision(db, settings, row, "GO", "m45c-approver")["why"]
    row["result"]["diagnosis"] = {"current_workers": 4, "recommended_workers": 2}
    assert BP.on_decision(db, settings, row, "REJECTED", "m45c-approver")["activated"] is False and places(c)["in_force"] == 4


def test_the_window_comes_from_the_address(c):
    # the page always sends it; an address carries text
    for h in (6, 24, 72):
        ok(c.get(f"{F}/places", headers=H("author"), params={"brand_id": BA, "hours": h}))
    for bad in ("5", "x", "24.5", ""):
        assert c.get(f"{F}/places", headers=H("author"), params={"brand_id": BA, "hours": bad}).status_code == 422, bad


def test_typed_figures_never_change_the_queue_and_other_clients_see_nothing(c):
    refused(review(c, who="approver"), 403, "FORBIDDEN")
    assert review(c, who="viewer").status_code == 403 and review(c, who="other").status_code == 403
    assert c.get(f"{F}/places", headers=H("viewer"), params={"brand_id": BA}).status_code == 403
    assert c.get(f"{F}/places", headers=H("other"), params={"brand_id": BA}).status_code in (403, 404)
    assert review(c, hours=5).status_code == 422
    from brain_nexus.agents.central_brain.factory_pipeline import takes_effect

    res = {"result": {"proposal_kind": "worker_pool_change"}}
    assert takes_effect({**res, "objective": {"agent_factory": {"measured": "stored_runs"}}})
    assert not takes_effect({**res, "objective": {"agent_factory": {"measured": "stated"}}}) and not takes_effect({**res, "objective": {}})


def test_the_database_keeps_one_number_and_its_history(c, db):
    q = ("INSERT INTO brand_places (tenant_id, brand_id, places, places_before, execution_id, approval_id, decided_by) VALUES"
         " (:t, :b, 2, 4, gen_random_uuid(), gen_random_uuid(), 'm45c')")
    with db.scoped(T1, BC) as conn:
        conn.execute(text(q), {"t": T1, "b": BC})
    for sql, who in ((q, T1), ("UPDATE brand_places SET places=60 WHERE brand_id=:b", T1), ("DELETE FROM brand_places WHERE brand_id=:b", T1),
                     (q, T2)):
        with pytest.raises(DBAPIError), db.scoped(who) as conn:
            conn.execute(text(sql), {"t": T1, "b": BC})
    with db.scoped(T2) as conn:
        assert conn.execute(text("SELECT count(*) FROM brand_places WHERE brand_id=:b"), {"b": BC}).scalar_one() == 0
    with db.scoped(T1, BC) as conn:
        conn.execute(text("UPDATE brand_places SET ended_at=now(), ended_by='m45c', end_reason='the test ends' WHERE brand_id=:b"), {"b": BC})
