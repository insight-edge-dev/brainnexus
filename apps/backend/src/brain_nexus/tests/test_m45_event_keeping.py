"""Mission 45 (T05, PLAN-06; migration 0119): how long the events of finished work are kept. Nothing recorded keeps everything; a duration
counts after seven days; then only the technical trail of old finished work goes, for each client by itself. Throwaway database."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.guardian import event_keeping as EK
from brain_nexus.infra import bootstrap
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import test_m45_migration_0087 as before
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m45_guardian_db import OP, TABLE, H, no, ok, two_clients
from brain_nexus.tests.test_m45_guardian_db import people as _people

REV, A, B = "0119_event_keeping", "m45ka", "m45kb"
URL = "/sandbox/v1/guardian/event-keeping"
TRAIL = ("transition", "step_leased", "step_started", "step", "handoff", "memory")
STAYS = ("routing", "policy", "approval")
_people(A, B)


@pytest.fixture(scope="module")
def c(db, settings, admin_engine):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, TABLE) as client:
        two_clients(client, A, B)
        yield client
    mp.undo()
    drop_m44_rows(admin_engine)


@pytest.fixture(autouse=True)
def clean(c, admin_engine):
    def wipe():
        with admin_engine.begin() as a:
            a.execute(text("SET LOCAL session_replication_role = replica"))
            for x in ("event_keeping", "guardian_incident_events", "guardian_incidents"):
                a.execute(text(f"DELETE FROM {x}"))
            a.execute(text("DELETE FROM guardian_measurements WHERE measure = 'event_keeping'"))
            a.execute(text("DELETE FROM legal_holds WHERE tenant_id = ANY(:t)"), {"t": [A, B]})
            for t in ("brain_execution_events", "brain_executions", "media_job_events", "media_jobs"):
                a.execute(text(f"DELETE FROM {t} WHERE tenant_id = ANY(:t)"), {"t": [A, B]})
    wipe()
    yield
    wipe()


def run(admin_engine, tenant: str, status: str, days_old: int) -> str:
    """A run of the Central Brain with one event of every kind, all of the same age."""
    eid = uuid.uuid4()
    a = {"e": eid, "t": tenant, "b": f"{tenant}-one", "k": f"keep-{eid}", "h": "0" * 64, "s": status, "at": datetime.now(timezone.utc) - timedelta(days=days_old)}
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256,"
                       " temporal_workflow_id, spec_workflow_id, status, objective, result, created_at, updated_at) VALUES (:e, :t, :b, 'someone', 'c', :k, :h, :k,"
                       " 'W06', :s, '{}', '{\"kept\": true}', :at, :at)"), a)
        for n, kind in enumerate(TRAIL + STAYS, 1):
            x.execute(text("INSERT INTO brain_execution_events (tenant_id, execution_id, seq, kind, created_at) VALUES (:t, :e, :n, :k, :at)"),
                      {**a, "n": n, "k": kind})
    return str(eid)


def job(admin_engine, tenant: str, state: str, days_old: int) -> str:
    jid = uuid.uuid4()
    a = {"j": jid, "t": tenant, "b": f"{tenant}-one", "k": f"keep-{jid}", "h": "0" * 64, "s": state, "at": datetime.now(timezone.utc) - timedelta(days=days_old),
         "end": state == "SUCCEEDED"}
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("INSERT INTO media_jobs (job_id, tenant_id, brand_id, job_type, idempotency_key, request_sha256, state, workflow_id, params, output_sha256,"
                       " correlation_id, created_by, finished_at, created_at, updated_at) VALUES (:j, :t, :b, 'image_static', :k, :h, :s, :k, '{}',"
                       " CASE WHEN :end THEN :h END, 'c', 'someone', CASE WHEN :end THEN CAST(:at AS timestamptz) END, :at, :at)"), a)
        x.execute(text("INSERT INTO media_job_events (tenant_id, brand_id, job_id, attempt, to_state, cause, actor_id, created_at)"
                       " VALUES (:t, :b, :j, 1, :s, 'a test', 'someone', :at)"), a)
    return str(jid)


def rule(admin_engine, days: int | None, before_days: int | None = None, since: int = 1) -> None:
    """A record that already counts: the database would let it count in seven days only."""
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("INSERT INTO event_keeping (tenant_id, days, before_days, effective_from, person_name, reason, recorded_by) VALUES (:t, :d, :b,"
                       " now() - make_interval(days => :s), 'Test Person', 'for the test', 'x')"), {"t": OP, "d": days, "b": before_days, "s": since})


def kinds(admin_engine, eid: str) -> set[str]:
    with admin_engine.connect() as x:
        return {r[0] for r in x.execute(text("SELECT kind FROM brain_execution_events WHERE execution_id = CAST(:e AS uuid)"), {"e": eid})}


def states(admin_engine, jid: str) -> int:
    with admin_engine.connect() as x:
        return x.execute(text("SELECT count(*) FROM media_job_events WHERE job_id = CAST(:j AS uuid)"), {"j": jid}).scalar_one()


def body(version: int, days: int | None, **over) -> dict:
    return {"version": version, "days": days, "person_name": "Test Person", "reason": "decided in a test", **over}


ALL = set(TRAIL + STAYS)


def test_nothing_recorded_keeps_everything(c, db, settings, admin_engine):
    old = run(admin_engine, A, "FAILED", 3000)
    k = EK.EventKeeping(db, settings)
    assert k.clear([A, B]) == 0 and kinds(admin_engine, old) == ALL
    v = ok(c.get(URL, headers=H("one")))
    assert (v["version"], v["days"], v["next"], v["history"]) == (0, None, None, []) and v["events"] >= len(ALL)
    assert "without end" in v["last_text"]


def test_only_the_trail_of_old_finished_work_goes(c, db, settings, admin_engine):
    old, held, young = run(admin_engine, A, "FAILED", 200), run(admin_engine, B, "PREPARED", 200), run(admin_engine, A, "FAILED", 50)
    waits, works = run(admin_engine, A, "AWAITING_APPROVAL", 200), run(admin_engine, A, "RUNNING", 200)
    done, busy = job(admin_engine, A, "SUCCEEDED", 200), job(admin_engine, A, "RUNNING", 200)
    with admin_engine.begin() as x:
        x.execute(text("INSERT INTO legal_holds (tenant_id, kind, reason, person_name, recorded_by) VALUES (:t, 'PLACED', 'for the test', 'Test Person', 'x')"), {"t": B})
        audit = x.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id = :t"), {"t": A}).scalar_one()
    rule(admin_engine, 100)
    k = EK.EventKeeping(db, settings)
    assert k.clear([A, B]) == len(TRAIL) + 1
    assert kinds(admin_engine, old) == set(STAYS) and states(admin_engine, done) == 0
    for kept in (held, young, waits, works):  # a legal hold, too young, waits for a person, still at work
        assert kinds(admin_engine, kept) == ALL
    assert states(admin_engine, busy) == 1
    with admin_engine.connect() as x:  # the run and its result stay, and what was removed is in the audit trail
        assert x.execute(text("SELECT result ->> 'kept' FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"), {"e": old}).scalar() == "true"
        assert x.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id = :t"), {"t": A}).scalar_one() == audit + 1
        off = x.execute(text("SELECT count(*) FROM pg_trigger WHERE tgenabled <> 'O' AND NOT tgisinternal AND tgrelid = ANY(ARRAY['brain_execution_events',"
                             " 'media_job_events', 'video_job_events']::regclass[])")).scalar_one()
    assert off == 0  # append-only again
    late = run(admin_engine, A, "CANCELLED", 200)
    assert k.clear([A, B]) == 0 and kinds(admin_engine, late) == ALL  # once a day
    assert k.clear([A, B], datetime.now(timezone.utc) + timedelta(days=1)) == len(TRAIL) and kinds(admin_engine, late) == set(STAYS)
    said = ok(c.get(URL, headers=H("one")))
    assert said["days"] == 100 and "legal hold" in said["last_text"]


def test_a_held_run_that_nobody_decided_is_not_finished(c, db, settings, admin_engine):
    """Its page still says who had a step and why it stopped. A person who ended it, or a decision about it, finishes it; the runs a production
    started stay as long as the production itself waits."""
    runs = {k: run(admin_engine, A, s, 200) for k, s in (("open", "HELD"), ("asked", "HELD"), ("decided", "HELD"), ("stopped", "HELD"), ("production", "RUNNING"),
                                                         ("its_part", "PREPARED"), ("over", "HELD"), ("part_of_over", "FAILED"))}
    approvals = {k: str(uuid.uuid4()) for k in ("asked", "decided", "over")}
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for k, a in approvals.items():
            x.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, asset_sha256, author_id, approver_human, risk_class, level, decision,"
                           " source, synthetic) VALUES (CAST(:a AS uuid), :t, :b, :s, :h, 'agent:A15', false, 'standard', 'L2', :d, 'SANDBOX', true)"),
                      {"a": a, "t": A, "b": f"{A}-one", "s": f"brain:{runs[k]}:x", "h": "c" * 64, "d": "PENDING" if k == "asked" else "REJECTED"})
        put = "UPDATE brain_executions SET {} WHERE execution_id = CAST(:e AS uuid)"
        for k in ("asked", "decided"):
            x.execute(text(put.format("approval_id = CAST(:v AS uuid)")), {"e": runs[k], "v": approvals[k]})
        x.execute(text(put.format("result = CAST(:v AS jsonb)")), {"e": runs["stopped"], "v": '{"stages": [{"reason": "PIECE_STOPPED: a test"}]}'})
        x.execute(text(put.format("result = CAST(:v AS jsonb)")), {"e": runs["over"], "v": '{"state": {"approval_id": "%s"}}' % approvals["over"]})
        for whole, piece in (("production", "its_part"), ("over", "part_of_over")):
            x.execute(text(put.format("objective = CAST(:v AS jsonb)")), {"e": runs[whole], "v": '{"kind": "production_run_b9c"}'})
            x.execute(text(put.format("correlation_id = :v")), {"e": runs[piece], "v": f"prod-{runs[whole][:8]}-research"})
    rule(admin_engine, 100)
    k = EK.EventKeeping(db, settings)
    try:
        k.clear([A, B])
        assert {n for n, e in runs.items() if kinds(admin_engine, e) == ALL} == {"open", "asked", "production", "its_part"}
        assert all(kinds(admin_engine, runs[n]) == set(STAYS) for n in ("decided", "stopped", "over", "part_of_over"))
    finally:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("DELETE FROM approvals WHERE approval_id = ANY(CAST(:a AS uuid[]))"), {"a": list(approvals.values())})


def test_an_incident_that_is_not_closed_keeps_what_may_explain_it(c, db, settings, admin_engine):
    a, b = run(admin_engine, A, "FAILED", 200), run(admin_engine, B, "FAILED", 200)
    k, later = EK.EventKeeping(db, settings), datetime.now(timezone.utc) + timedelta(days=1)

    def opened(level: str, key: str | None, tenant: str | None) -> str:
        return ok(c.post("/sandbox/v1/guardian/incidents", headers=H("one"), json={
            "title": "Posts went out twice", "severity": "critical", "what_happened": "Two posts of one job were seen.", "scope_level": level,
            "scope_key": key, "tenant_id": tenant}), 201)["incident_id"]

    def closed(i: str) -> None:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("DELETE FROM guardian_incidents WHERE incident_id = CAST(:i AS uuid)"), {"i": i})

    everywhere = opened("provider", "heygen", None)
    assert k.clear([A, B]) == 0 and "No duration" in ok(c.get(URL, headers=H("one")))["last_text"]  # nothing is recorded: nothing to hold back
    rule(admin_engine, 100)
    assert k.clear([A, B]) == 0 and kinds(admin_engine, a) == kinds(admin_engine, b) == ALL
    assert "2 client(s) with a legal hold or an open incident" in ok(c.get(URL, headers=H("one")))["last_text"]
    closed(everywhere)
    one = opened("brand", f"{A}-one", A)
    assert k.clear([A, B], later) == len(TRAIL) and kinds(admin_engine, a) == ALL and kinds(admin_engine, b) == set(STAYS)
    closed(one)
    assert k.clear([A, B], later + timedelta(days=1)) == len(TRAIL) and kinds(admin_engine, a) == set(STAYS)


def test_more_than_one_pass_can_take_is_not_forgotten(db, settings, admin_engine, monkeypatch):
    monkeypatch.setattr(EK, "PART", 1)
    monkeypatch.setattr(EK, "ROUNDS", 2)
    runs = [run(admin_engine, A, "DENIED", 200 + n) for n in range(5)]
    rule(admin_engine, 100)
    k, got = EK.EventKeeping(db, settings), []
    for _ in range(4):
        got.append(k.clear([A]))
    assert got == [2 * len(TRAIL), 2 * len(TRAIL), len(TRAIL), 0] and all(kinds(admin_engine, r) == set(STAYS) for r in runs)
    with db.scoped(OP) as conn:
        assert float(EK.ME.latest(conn, OP, [EK.MEASURE], fresh_s=1e9)[0]["value"]) == 5 * len(TRAIL)  # the sum of the day


def test_a_table_in_use_is_tried_again(db, settings, admin_engine):
    old = run(admin_engine, A, "FAILED", 200)
    rule(admin_engine, 100)
    k = EK.EventKeeping(db, settings)
    with admin_engine.begin() as x:
        x.execute(text("LOCK TABLE brain_execution_events IN ROW EXCLUSIVE MODE"))  # somebody writes
        assert k.clear([A]) == 0 and kinds(admin_engine, old) == ALL
    assert k.clear([A]) == len(TRAIL)  # the same day


def test_a_person_records_it_and_a_shorter_one_counts_after_seven_days(c, db, settings, admin_engine):
    old = run(admin_engine, A, "FAILED", 3000)
    first = ok(c.post(URL, headers=H("one"), json=body(0, 400)), 201)
    assert first["days"] is None and first["next"]["days"] == 400 and first["history"][0]["recorded_by"] == "m45g-one"
    wait = datetime.fromisoformat(first["next"]["from_at"]) - datetime.now(timezone.utc)
    assert timedelta(days=6, hours=23) < wait <= timedelta(days=7)
    assert EK.EventKeeping(db, settings).clear([A]) == 0 and kinds(admin_engine, old) == ALL
    no(c.post(URL, headers=H("two"), json=body(0, 500)), 409, "VERSION_CONFLICT")
    no(c.post(URL, headers=H("two"), json=body(first["version"], 400)), 409, "NOTHING_CHANGED")
    back = ok(c.post(URL, headers=H("two"), json=body(first["version"], None)), 201)  # taken back before anything was gone
    assert (back["days"], back["next"]) == (None, None) and [h["days"] for h in back["history"]] == [None, 400]
    rule(admin_engine, 400)
    v = ok(c.get(URL, headers=H("one")))["version"]
    longer = ok(c.post(URL, headers=H("one"), json=body(v, 800)), 201)
    assert (longer["days"], longer["next"]) == (800, None)
    shorter = ok(c.post(URL, headers=H("one"), json=body(longer["version"], 90)), 201)
    assert (shorter["days"], shorter["next"]["days"]) == (800, 90)
    again = ok(c.post(URL, headers=H("one"), json=body(shorter["version"], 200)), 201)  # the 90 days never counted
    assert (again["days"], again["next"]["days"]) == (800, 200)


def test_who_may_and_what_is_refused(c):
    for who, code in ((f"{A}:admin", "PLATFORM_ADMIN_REQUIRED"), (f"{A}:viewer", "FORBIDDEN"), ("bot", "FORBIDDEN")):
        no(c.post(URL, headers=H(who), json=body(0, 400)), 403, code)
        no(c.get(URL, headers=H(who)), 403, code)
    for wrong in ({"days": 89}, {"days": 3651}, {"days": 0}, {"reason": "no"}, {"person_name": ""}):
        assert c.post(URL, headers=H("one"), json={**body(0, 400), **wrong}).status_code == 422
    missing = body(0, 400)
    del missing["days"]
    assert c.post(URL, headers=H("one"), json=missing).status_code == 422  # "without end" is said, never assumed
    assert ok(c.get(URL, headers=H("one")))["version"] == 0


def test_the_database_keeps_the_rule_and_the_events(db, admin_engine):
    old = run(admin_engine, A, "FAILED", 200)
    rule(admin_engine, 100)
    put = ("INSERT INTO event_keeping (tenant_id, days, effective_from, person_name, reason, recorded_by) VALUES (:t, 90, '2020-01-01', 'Test Person',"
           " 'for the test', 'x')")
    for tenant, sql in ((OP, "UPDATE event_keeping SET days = 90"), (OP, "DELETE FROM event_keeping"), (OP, put), (A, put),
                        (A, "DELETE FROM brain_execution_events"), (A, "UPDATE brain_execution_events SET kind = 'step'")):
        with pytest.raises(DBAPIError), db.scoped(tenant) as conn:
            conn.execute(text(sql), {"t": tenant} if ":t" in sql else {})
    with db.scoped(A) as conn:  # a client does not even see the rule, also when it says the word of the function
        conn.execute(text("SELECT set_config('app.event_keeping', 'on', true)"))
        assert conn.execute(text("SELECT count(*) FROM event_keeping")).scalar_one() == 0
    with db.scoped(B) as conn:  # another client's call takes nothing of this one
        assert conn.execute(text("SELECT event_keeping_clear(500)")).scalar_one()["events"] == 0
    assert kinds(admin_engine, old) == ALL
    with db.scoped(OP) as conn:  # the moment is set by the database, whatever the application says
        conn.execute(text("SELECT set_config('app.platform_admin', 'on', true)"))
        conn.execute(text(put), {"t": OP})
        r = conn.execute(text("SELECT before_days, effective_from > now() + interval '6 days' AS later FROM event_keeping ORDER BY seq DESC LIMIT 1")).one()
        assert tuple(r) == (100, True)


def test_the_migration_goes_back_only_without_a_record(settings, admin_engine, monkeypatch):
    monkeypatch.setattr(before, "REV", REV)
    parent = before._parent()
    there = "SELECT to_regclass('event_keeping') IS NOT NULL, EXISTS (SELECT 1 FROM pg_proc WHERE proname LIKE 'event_keeping%'), EXISTS (SELECT 1 FROM privacy_rules WHERE table_name = 'event_keeping')"
    drop_m44_rows(admin_engine)
    try:
        rule(admin_engine, 100)
        with pytest.raises(DBAPIError, match="EVENT_KEEPING_PRESENT"):
            _alembic("downgrade", parent)
        with admin_engine.connect() as x:
            assert x.execute(text(before.WALL.format("event_keeping"))).scalar() and tuple(x.execute(text(there)).one()) == (True, True, True)
        drop_m44_rows(admin_engine)
        _alembic("downgrade", parent)
        with admin_engine.connect() as x:
            assert tuple(x.execute(text(there)).one()) == (False, False, False) and x.execute(text(before.WALL.format("privacy_rules"))).scalar()
        _alembic("upgrade", REV)
        with admin_engine.connect() as x:
            assert tuple(x.execute(text(there)).one()) == (True, True, True)
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
