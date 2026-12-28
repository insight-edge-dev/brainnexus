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

BA, BC, BB, BL = "brand-m45c-a", "brand-m45c-c", "brand-m45c-b", "brand-m45c-long"
SPECS = {
    "author": {"actor_id": "m45c-author", "roles": ["publisher", "brand_editor", "sandbox_approver"], "tenant_id": T1},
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
    for t, b in ((T1, BA), (T1, BC), (T1, BL), (T2, BB)):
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


def _time_passes(admin_engine, brand: str, *, minutes: int, runs_too: bool = False) -> None:
    """The stored times move back, as if this much time had gone by."""
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE brand_places SET since = since - make_interval(mins => :m), ended_at = ended_at - make_interval(mins => :m)"
                          " WHERE brand_id=:b"), {"m": minutes, "b": brand})
        if runs_too:
            conn.execute(text("UPDATE automation_runs SET created_at = created_at - make_interval(mins => :m), started_at = started_at -"
                              " make_interval(mins => :m), finished_at = finished_at - make_interval(mins => :m) WHERE brand_id=:b"),
                         {"m": minutes, "b": brand})


def _start(db, admin_engine, brand: str) -> int:
    """Every waiting run of the brand asks the queue for a place, the oldest first. How many run afterwards."""
    q = "SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND status='running'"
    with db.scoped(T1) as conn:
        waiting = [dict(r) for r in conn.execute(text("SELECT * FROM automation_runs WHERE tenant_id=:t AND brand_id=:b AND status='queued'"
                                                      " ORDER BY created_at"), {"t": T1, "b": brand}).mappings()]
    for r in waiting:
        with db.scoped(T1) as conn:
            n = conn.execute(text(q), {"t": T1}).scalar_one()
            if PL.why_wait(conn, T1, r, running=n, client_limit=BP.client_limit(conn, T1), lock=True) is None:
                conn.execute(text("UPDATE automation_runs SET status='running', started_at=now() WHERE run_id=:r"), {"r": r["run_id"]})
    with db.scoped(T1) as conn:
        return conn.execute(text(q + " AND brand_id=:b"), {"t": T1, "b": brand}).scalar_one()


def _end_running(admin_engine, brand: str, n: int) -> None:
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE automation_runs SET status='succeeded', finished_at=now() WHERE run_id IN (SELECT run_id FROM automation_runs"
                          " WHERE brand_id=:b AND status='running' ORDER BY started_at LIMIT :n)"), {"b": brand, "n": n})


def test_long_overload_raises_the_places_within_every_limit_and_they_go_back_without_losing_work(c, db, admin_engine, monkeypatch):
    """R07-02: a brand with two places gets six hours of far more work than it can do."""
    b = BL
    monkeypatch.setenv("BN_MAX_RUNNING_RUNS", "64")
    agree = lambda r: ok(decide(c, r["approval_id"], sha=hash_of(db, r["approval_id"])))  # noqa: E731
    try:
        runs(admin_engine, b, [("succeeded", 120 * i + 5, 120 * i + 4, 120 * i - 5) for i in range(1, 12)])
        agree(ok(review(c, brand=b), 202))
        assert places(c, brand=b)["in_force"] == 2
        # three windows of two hours: twelve pieces arrive in each, four are made, the rest waits
        for k in (3, 2, 1):
            runs(admin_engine, b, [("succeeded", 120 * k - 5, 120 * k - 10, 120 * k - 70)] * 4 + [("queued", 120 * k - 5, None, None)] * 8)
        assert [w["backlog_end"] for w in places(c, brand=b)["windows"]][-3:] == [8, 16, 24]
        assert _start(db, admin_engine, b) == 2  # the approved number holds, however much waits
        with admin_engine.begin() as conn:  # they were only started to see the limit
            conn.execute(text("UPDATE automation_runs SET status='queued', started_at=NULL WHERE brand_id=:b AND status='running'"), {"b": b})
        quick = ok(review(c, brand=b, provider_pieces_per_hour=100), 202)
        assert quick["approval_id"] is None and places(c, brand=b)["in_force"] == 2  # the number was changed a moment ago
        _time_passes(admin_engine, b, minutes=45)
        for allowed in (None, 3):  # what the provider allows is not known, or less than what arrives: never raised
            r = ok(review(c, brand=b, provider_pieces_per_hour=allowed), 202)
            assert r["approval_id"] is None and r["recommended_workers"] == 2, r
        up = ok(review(c, brand=b, provider_pieces_per_hour=100), 202)
        assert (up["action"], up["current_workers"], up["recommended_workers"]) == ("scale_up", 2, 4) and up["approval_id"], up
        assert places(c, brand=b)["in_force"] == 2  # until a second person agreed
        agree(up)
        assert places(c, brand=b)["in_force"] == 4 and _start(db, admin_engine, b) == 4
        _time_passes(admin_engine, b, minutes=45)
        most = ok(review(c, brand=b, provider_pieces_per_hour=100), 202)
        assert most["approval_id"] is None and places(c, brand=b)["in_force"] == 4  # the limit of the client, although work still waits
        # the rush is over: what waited is done or gone, four are still at work
        with admin_engine.begin() as conn:
            conn.execute(text("UPDATE automation_runs SET status='cancelled', finished_at=now() WHERE brand_id=:b AND status='queued'"), {"b": b})
        _time_passes(admin_engine, b, minutes=48 * 60, runs_too=True)
        with admin_engine.begin() as conn:
            conn.execute(text("UPDATE automation_runs SET created_at=now() - interval '5 minutes', started_at=now() - interval '4 minutes'"
                              " WHERE brand_id=:b AND status='running'"), {"b": b})
        runs(admin_engine, b, [("succeeded", 120 * i + 5, 120 * i + 4, 120 * i - 5) for i in range(1, 12)])
        down = ok(review(c, brand=b), 202)
        assert (down["action"], down["current_workers"], down["recommended_workers"]) == ("scale_down", 4, 2) and down["approval_id"], down
        agree(down)
        assert places(c, brand=b)["in_force"] == 2 and places(c, brand=b)["running"] == 4  # nothing that runs is stopped
        runs(admin_engine, b, [("queued", 1, None, None)])
        for n, at_work in ((2, 2), (1, 2)):  # a new piece starts only when fewer than two are at work
            assert why(db, b) == "BRAND_LIMIT"
            _end_running(admin_engine, b, n)
            assert _start(db, admin_engine, b) == at_work
        assert places(c, brand=b)["waiting"] == 0
        assert [(h["places_before"], h["places"]) for h in [places(c, brand=b)["current"], *places(c, brand=b)["earlier"]]] == [(4, 2), (2, 4), (4, 2)]
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text("UPDATE automation_runs SET status='cancelled', finished_at=now() WHERE brand_id=:b AND status IN ('queued', 'running')"),
                         {"b": b})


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
