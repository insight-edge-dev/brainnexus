"""Mission 45: a person stops all work, one client or one brand, and ends the stop (API over a throwaway DB, mock providers).

Every refusal, the other client left alone, a run that is stopped in the middle and goes on without making anything twice,
a queued run that waits, a schedule slot that is skipped, and the row security below it. Migration 0068 down and up."""

from __future__ import annotations

import secrets
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import production_b9c as pb
from brain_nexus.core import work_control as wc
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, claim
from brain_nexus.core.contracts import Scope
from brain_nexus.infra import bootstrap
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.workflows.automation.store import AutomationStore

OP = "platform-operator"
BA, PA, BA2, PA2, BB, PB = "brand-m45w-a", "prop-m45w-a", "brand-m45w-a2", "prop-m45w-a2", "brand-m45w-b", "prop-m45w-b"
SPECS = {
    "padmin": {"actor_id": "m45w-padmin", "roles": ["platform_admin"], "tenant_id": OP},
    "bot": {"actor_id": "m45w-bot", "roles": ["platform_admin"], "tenant_id": OP, "human": False},
    "a_admin": {"actor_id": "m45w-a-admin", "roles": ["tenant_admin"], "tenant_id": T1},
    "a_author": {"actor_id": "m45w-a-author", "roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": BA},
    "a2_author": {"actor_id": "m45w-a2-author", "roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": BA2},
    "a_viewer": {"actor_id": "m45w-a-viewer", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": BA},
    "a_approver": {"actor_id": "m45w-a-approver", "roles": ["sandbox_approver"], "tenant_id": T1},
    "b_author": {"actor_id": "m45w-b-author", "roles": ["publisher", "brand_editor"], "tenant_id": T2, "brand_id": BB},
}
TOK = {k: secrets.token_urlsafe(32) for k in SPECS}
TABLE = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, **v} for k, v in SPECS.items()}
W, WHY = "/sandbox/v1/work/stops", "the synthetic test needs a stop"


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45w-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def c(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m45w-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m45w-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m45w-cfg") / "absent.json"))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    for t, b, p in ((T1, BA, PA), (T1, BA2, PA2), (T2, BB, PB)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=p)
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:600]}"
    return r.json()


def refused(r, status, code):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:400]


def stop(c, level="tenant", tenant=T1, brand=None, who="padmin", **over):
    body = {"level": level, "tenant_id": tenant, "brand_id": brand, "reason": WHY,
            "confirm": {"global": "ALL", "tenant": tenant, "brand": brand}[level], **over}
    return c.post(W, headers=H(who), json=body)


def end(c, pid, who="padmin", reason="the synthetic test goes on"):
    return c.post(f"{W}/{pid}/end", headers=H(who), json={"reason": reason})


@pytest.fixture(autouse=True)
def nothing_stays_stopped(c):
    yield
    for s in c.get(W, headers=H("padmin")).json()["active"]:
        end(c, s["pause_id"])


def start(c, who, brand, prop, days, topic=None):
    return c.post("/sandbox/v1/production/runs", headers=H(who), json={
        "brand_id": brand, "property_id": prop, "pipeline": "whatsapp",
        "planned_date": (date.today() + timedelta(days=days)).isoformat(), **({"topic": topic} if topic else {})})


def test_only_a_human_platform_administrator_stops_and_only_what_they_confirm(c, db):
    for who, code in (("a_admin", "PLATFORM_ADMIN_REQUIRED"), ("a_viewer", "FORBIDDEN"), ("bot", "FORBIDDEN")):
        refused(stop(c, who=who), 403, code)
        assert c.get(f"{W}/preview", headers=H(who), params={"level": "global"}).status_code == 403
    refused(stop(c, confirm="something else"), 409, "CONFIRMATION_REQUIRED")
    refused(stop(c, "global", None, confirm="*"), 409, "CONFIRMATION_REQUIRED")
    assert stop(c, reason="no").status_code == 422
    refused(stop(c, tenant="no-such-client"), 404, "NOT_FOUND")
    refused(stop(c, "brand", T2, BA), 404, "NOT_FOUND")  # a brand of another client
    refused(stop(c, tenant=OP), 422, "VALIDATION_FAILED")
    refused(stop(c, "brand", None, BA), 422, "VALIDATION_FAILED")
    assert ok(c.get(W, headers=H("padmin")))["active"] == []
    with db.scoped(T1) as conn:
        assert wc.stop(conn, T1, BA) is None


def test_one_client_is_stopped_and_the_other_works_on(c, db):
    seen = ok(c.get(f"{W}/preview", headers=H("padmin"), params={"level": "tenant", "tenant_id": T1}))
    assert set(seen["affected"]) == set(wc.KEYS)
    s = ok(stop(c, client_message="We are checking something and will be back soon."), 201)
    assert (s["level"], s["key"], s["paused_by"], s["reason"], s["may_end"]) == ("tenant", T1, "m45w-padmin", WHY, True)
    refused(stop(c), 409, "ALREADY_STOPPED")
    refused(start(c, "a_author", BA, PA, 330), 409, "WORK_PAUSED")
    ok(start(c, "b_author", BB, PB, 331, "Position sizing basics for forex beginners"), 202)
    # the client reads that it is stopped and the message, never the reason or the name; the other client reads nothing
    mine = ok(c.get(W, headers=H("a_viewer")))
    assert [x["client_message"] for x in mine["active"]] == ["We are checking something and will be back soon."]
    assert mine["active"][0]["reason"] is None and mine["active"][0]["paused_by"] is None and not mine["may_stop"]
    assert WHY not in c.get(W, headers=H("a_viewer")).text
    assert ok(c.get(W, headers=H("b_author")))["active"] == []
    refused(end(c, s["pause_id"], who="a_admin"), 403, "PLATFORM_ADMIN_REQUIRED")
    done = ok(end(c, s["pause_id"]))
    assert done["resumed_at"] and set(done["handed_back"]) == {"runs", "decided", "productions"}
    refused(end(c, s["pause_id"]), 409, "PAUSE_ENDED")
    refused(end(c, str(uuid.uuid4())), 404, "NOT_FOUND")
    listed = ok(c.get(W, headers=H("padmin")))
    assert listed["active"] == [] and listed["recent"][0]["resume_reason"] == "the synthetic test goes on"
    for t in (T1, OP):  # in the client's chain and in the operator's
        with db.scoped(t) as conn:
            kinds = conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event::text LIKE '%work.stopped%'"),
                                 {"t": t}).scalar_one()
        assert kinds >= 1, t


def test_one_brand_is_stopped_everywhere_and_the_other_brand_works_on(c, db):
    s = ok(stop(c, "brand", T1, BA), 201)
    refused(start(c, "a_author", BA, PA, 332), 409, "WORK_PAUSED")
    svc = c.app.state.sandbox
    from brain_nexus.publishing.platforms.store import PlatformStore

    for brand, off in ((BA, True), (BA2, False)):
        with db.scoped(T1, brand) as conn:
            assert (wc.stop(conn, T1) is not None) is off  # the brand of the transaction
            assert (svc.brain.gateway._killed(conn, T1, "openai") == f"brand:{brand}") is off
            assert PlatformStore._killed(None, conn, T1, "youtube") is off
    assert ok(c.get(W, headers=H("a2_author")))["active"] == []  # a member of the other brand does not see it
    ok(end(c, s["pause_id"]))


def test_everything_is_stopped_for_all(c, kill_switch):
    s = ok(stop(c, "global", None), 201)
    refused(start(c, "a_author", BA, PA, 333), 409, "WORK_PAUSED")
    refused(start(c, "b_author", BB, PB, 333), 409, "WORK_PAUSED")
    assert [x["level"] for x in ok(c.get(W, headers=H("b_author")))["active"]] == ["global"]
    ok(end(c, s["pause_id"]))
    with kill_switch("global", "*"):  # stopped on the server: the page says so and cannot end it
        refused(stop(c, "global", None), 409, "ALREADY_STOPPED")
        assert ok(c.get(W, headers=H("padmin")))["on_the_server"] == [{"level": "global", "key": "*"}]
        assert ok(c.get(W, headers=H("b_author")))["on_the_server"] == [{"level": "global", "key": ""}]


def test_a_stop_of_an_incident_is_ended_by_the_incident(c, db, settings):
    p = Principal(actor_id="m45w-padmin", roles=frozenset({"platform_admin"}), human=True,
                  scope=Scope(tenant_id=OP, brand_id=None, property_id=None))
    with db.scoped(T1, BA) as conn:
        pid = wc.pause(conn, p, level="platform", key="youtube", reason=WHY, ref="incident:abc", settings=settings)
        assert conn.execute(text("SELECT current_setting('app.tenant_id', true), current_setting('app.brand_id', true),"
                                 " coalesce(current_setting('app.platform_admin', true), '')")).one() == (T1, BA, "")
    refused(end(c, pid), 409, "INCIDENT_HOLDS_THE_STOP")
    shown = next(x for x in ok(c.get(W, headers=H("padmin")))["active"] if x["pause_id"] == pid)
    assert shown["ref"] == "incident:abc" and shown["may_end"] is False
    with db.scoped(OP) as conn:
        out = wc.resume(conn, p, pid, reason="the incident is closed", ref="incident:abc", settings=settings)
    assert wc.after_resume(db, out) == {"runs": 0, "decided": 0, "productions": 0}


@pytest.mark.parametrize("at", ["after a step", "inside a step"])
def test_a_run_in_progress_waits_and_goes_on_without_making_anything_twice(c, db, monkeypatch, at):
    real, held = pb._run_stage, {}

    def stage(ctx, s, st, reuse):
        if s.key == "image_generation" and not held and at == "inside a step":
            held["pid"] = ok(stop(c, "brand", T1, BA2), 201)["pause_id"]
        out = real(ctx, s, st, reuse)
        if s.key == "image_generation" and at == "inside a step" and out[0].status != "PASS":
            st["real_hold"] = out[0].reason  # what a piece made by real providers remembers when an order is refused
        if s.key == "creative_direction" and not held and at == "after a step":
            held["pid"] = ok(stop(c, "brand", T1, BA2), 201)["pause_id"]
        return out

    monkeypatch.setattr(pb, "_run_stage", stage)
    days = 340 if at == "after a step" else 344
    run = ok(start(c, "a2_author", BA2, PA2, days, f"Position sizing {at}"), 202)
    rid = run["run_id"]
    assert run["waiting_for"]["stage"] == "paused" and run["waiting_for"]["code"] == "WORK_PAUSED", run["waiting_for"]
    left = {s["key"]: s["status"] for s in run["stages"]}
    assert "FAILED" not in left.values() and left["video_composition"] == left["approval"] == "PENDING"
    item = ok(c.get(f"/sandbox/v1/content/items/pr-{rid}", headers=H("a2_author")))
    assert item["status"] == "held" and "stopped this work" in item["status_reason"]
    again = ok(c.post(f"/sandbox/v1/production/runs/{rid}/advance", headers=H("a2_author"), json={}))
    assert again["waiting_for"]["stage"] == "paused"  # a stop holds, whoever asks
    ok(end(c, held["pid"]))
    done = ok(c.post(f"/sandbox/v1/production/runs/{rid}/advance", headers=H("a2_author"), json={}))
    assert done["run_status"] == "AWAITING_APPROVAL", [(s["key"], s["status"], s["reason"][:120]) for s in done["stages"]]
    with db.scoped(T1, BA2) as conn:
        n = conn.execute(text("SELECT count(*) FROM brain_executions WHERE tenant_id=:t AND correlation_id LIKE :c AND"
                              " objective->>'workflow_id' = :w"),
                         {"t": T1, "c": f"prod-{rid[:8]}-%", "w": run["workflow_id"]}).scalar_one()
        entries = conn.execute(text("SELECT count(*) FROM content_calendar_entries WHERE tenant_id=:t AND brand_id=:b AND"
                                    " planned_date=:d"), {"t": T1, "b": BA2, "d": date.today() + timedelta(days=days)}).scalar_one()
    assert n <= 1 and entries == 1


def test_a_queued_run_waits_and_a_schedule_skips_its_slot(c, db, settings, admin_engine):
    store = AutomationStore(db, settings)
    aid, rid, sid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    slot = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=1)
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO client_entitlements (tenant_id, updated_by) VALUES (:t, 'm45w') ON CONFLICT DO NOTHING"),
                     {"t": T1})
        conn.execute(text("INSERT INTO automations (automation_id, tenant_id, brand_id, name, template_id, status,"
                          " approved_version, created_by) VALUES (:a, :t, :b, 'M45 stop', 'whatsapp_educational', 'active', 1, 'm45w')"), {"a": aid, "t": T1, "b": BA})
        conn.execute(text("INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, trigger,"
                          " idempotency_key, created_by, detail) VALUES (:r, :t, :b, :a, 1, 'manual', :k, 'm45w',"
                          " '{\"plan\": {}, \"takeover_fence\": 0}')"),
                     {"r": rid, "t": T1, "b": BA, "a": aid, "k": f"m45w-{rid}"})
        conn.execute(text("INSERT INTO automation_schedules (schedule_id, tenant_id, brand_id, automation_id, kind, spec, timezone,"
                          " status, created_by) VALUES (:s, :t, :b, :a, 'daily', CAST(:sp AS jsonb), 'UTC', 'active', 'm45w')"),
                     {"s": sid, "t": T1, "b": BA, "a": aid, "sp": f'{{"times": ["{slot:%H:%M}"]}}'})
    runner = Principal(actor_id=f"automation-runner:{BA}", roles=frozenset({"automation_runner"}), human=False,
                       scope=Scope(tenant_id=T1, brand_id=BA, property_id=None))

    def never(*_):
        raise AssertionError("nothing starts during a stop")

    s = ok(stop(c), 201)
    got = store.execute(runner, T1, str(rid), never)
    assert (got["status"], got["error_code"]) == ("queued", "WORK_PAUSED")
    fired = store.fire(T1, str(sid), slot, source="temporal", now=slot + timedelta(seconds=5))
    assert (fired["outcome"], fired["reason"]) == ("skipped", "WORK_PAUSED"), fired
    ok(end(c, s["pause_id"]))
    # stopped again while it runs: it goes back into the queue with its half-made piece, and ends normally afterwards
    prod = str(uuid.uuid4())
    got = store.execute(runner, T1, str(rid), lambda *_: {"run_id": prod, "run_status": "RUNNING",
                                                          "waiting_for": {"stage": "paused", "code": "WORK_PAUSED"}})
    assert (got["status"], got["error_code"], got["detail"]["result"]["run_id"]) == ("queued", "WORK_PAUSED", prod)
    s = ok(stop(c, "brand", T1, BA), 201)
    assert ok(end(c, s["pause_id"]))["handed_back"]["runs"] >= 1
    got = store.execute(runner, T1, str(rid), lambda *_: {"run_id": prod, "run_status": "COMPLETED"})
    assert (got["status"], got["error_code"]) == ("succeeded", None)


def test_the_database_keeps_the_rules(c, db, admin_engine):
    s = ok(stop(c), 201)
    with pytest.raises(DBAPIError), db.scoped(T1) as conn:  # without the administrator's claim nobody writes one
        conn.execute(text("INSERT INTO work_pauses (tenant_id, level, key, reason, paused_by) VALUES (:t, 'tenant', :t, 'xxxxxx',"
                          " 'x')"), {"t": T1})
    with pytest.raises(DBAPIError), db.scoped(T1) as conn:
        conn.execute(text("UPDATE kill_switches SET enabled = true"))
    with pytest.raises(DBAPIError), db.scoped(T1) as conn:
        claim(conn, T1, platform=True)
        conn.execute(text("UPDATE work_pauses SET reason = 'another reason' WHERE pause_id=:p"), {"p": s["pause_id"]})
    with db.scoped(T2) as conn:
        assert conn.execute(text("SELECT count(*) FROM work_pauses WHERE tenant_id=:t"), {"t": T1}).scalar_one() == 0
    with pytest.raises(DBAPIError), admin_engine.begin() as conn:
        conn.execute(text("DELETE FROM work_pauses WHERE pause_id=:p"), {"p": s["pause_id"]})
    with pytest.raises(ClientError) as e, db.scoped(T1) as conn:
        wc.require_running(conn, T1)
    assert (e.value.status, e.value.code) == (409, "WORK_PAUSED")
    ok(end(c, s["pause_id"]))


def test_migration_down_and_up(c, settings, admin_engine):
    drop_m44_rows(admin_engine)  # rows of another file would make a later migration refuse first
    ok(end(c, ok(stop(c), 201)["pause_id"]))
    with pytest.raises(Exception, match="WORK_CONTROL_RECORDS_PRESENT"):
        _alembic("downgrade", "0068_work_control-1")
    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", "0068_work_control-1")
        with admin_engine.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('work_pauses')")).scalar() is None
            rule = conn.execute(text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname="
                                     "'kill_switches_level_check'")).scalar()
        assert "brand" not in rule
    finally:
        bootstrap.migrate(settings)
