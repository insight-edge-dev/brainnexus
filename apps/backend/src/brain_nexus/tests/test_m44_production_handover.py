"""Mission 44: accepting a production request answers at once and a worker carries the run out (DB-backed; disposable DB +
throwaway Temporal via ``./dev.sh test backend``).

The run is stored and visible before anything is produced; the core worker (the real factory of ``worker_main``) runs the
stages; asking again never starts a second run; a run accepted while Temporal is down is handed over later; a worker that
dies in the middle of a stage leaves no duplicate behind; the person who asked can still not approve their own content."""

from __future__ import annotations

import json
import os
import secrets
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import production_b9c as PB
from brain_nexus.agents.central_brain import production_b9c_dispatch as PD
from brain_nexus.agents.central_brain import production_b9c_handover as HO
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m38_e2e_three_clients import RealCoreWorker, _wait

B, P = "brand-m44h", "prop-m44h-std"
RUNS = "/sandbox/v1/production/runs"
DAY = iter(range(200, 400, 3))


class Died(BaseException):
    """The process is gone: nothing in the pipeline may catch this."""


@pytest.fixture(scope="module")
def env(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    root, tag = tmp_path_factory.mktemp("m44h"), uuid.uuid4().hex[:8]
    for k, v in {"BN_PRODUCTION_RUNS_DIR": str(root / "runs"), "BN_MEDIA_STORE_DIR": str(root / "media"),
                 "BN_PROVIDER_CONFIG": str(root / "absent.json"), "BN_AUTOMATION_TEMPORAL_SYNC": "1",
                 "BN_TEMPORAL_CORE_QUEUE": f"proto-core-m44h-{tag}",
                 "BN_TEMPORAL_MEDIA_QUEUE": f"proto-media-m44h-{tag}"}.items():
        mp.setenv(k, v)
    mp.setattr(HO, "RELAY_EVERY_S", 3600.0)  # the tests call the relay themselves
    pr = inprocess.principals(T1, B, P, "t44h")
    both = secrets.token_urlsafe(32)  # a person who may edit and approve: only the independence rule stops them
    pr.table[both] = {"actor_id": "m44h-both", "roles": ["publisher", "brand_editor", "sandbox_approver"],
                      "tenant_id": T1, "brand_id": B, "property_id": P, "human": True}
    pr.table[pr.author.token]["human"] = True
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=B, property_id=P)
    with inprocess.build_client(settings, db, pr.table) as c:
        yield {"c": c, "pr": pr, "both": both, "db": db, "svc": c.app.state.sandbox, "app": c.app}
    mp.undo()


def _h(tok, idem=None):
    return {"Authorization": f"Bearer {tok}", **({"Idempotency-Key": idem} if idem else {})}


def _body(pipeline="whatsapp", **kw):
    return {"brand_id": B, "property_id": P, "pipeline": pipeline,
            "planned_date": (date.today() + timedelta(days=next(DAY))).isoformat(), **kw}


def _post(env, tok, idem, body):
    t = time.perf_counter()
    r = env["c"].post(RUNS, headers=_h(tok, idem), json=body)
    return r, time.perf_counter() - t


def _get(env, tok, rid):
    r = env["c"].get(f"{RUNS}/{rid}", headers=_h(tok))
    assert r.status_code == 200, r.text
    return r.json()


def _settled(env, tok, rid, timeout=240):
    def look():
        v = _get(env, tok, rid)
        return v if v["run_status"] not in ("QUEUED", "RUNNING") else None
    return _wait(look, f"run {rid}", timeout, lambda: _get(env, tok, rid)["run_status"])


def _count(env, sql, **a):
    with env["db"].scoped(T1, B) as conn:
        return conn.execute(text(sql), a).scalar()


def _trace(env, rid):
    """What the run left in the product: entries, executions, approvals of the content it made."""
    v = _get(env, env["pr"].author.token, rid)
    topic = v["topic"]
    return {"entries": _count(env, "SELECT count(*) FROM content_calendar_entries WHERE brand_id=:b AND topic=:t",
                              b=B, t=topic),
            "generations": _count(env, "SELECT count(*) FROM brain_executions WHERE brand_id=:b AND"
                                       " coalesce(objective->'standard_pipeline'->>'entry_id',"
                                       " objective->>'calendar_entry_id') IN (SELECT entry_id::text FROM"
                                       " content_calendar_entries WHERE topic=:t)", b=B, t=topic)}


def test_an_accepted_run_answers_at_once_and_a_worker_carries_it_out(env, monkeypatch):
    both, approver = env["both"], env["pr"].approver.token
    monkeypatch.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    inline, before = _post(env, both, "m44h-inline", _body(topic="Risk basics accepted the old way"))
    assert inline.status_code == 202 and inline.json()["run_status"] == "AWAITING_APPROVAL", inline.text
    monkeypatch.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "1")
    with RealCoreWorker():
        body = _body(topic="Risk basics accepted the new way", other_purpose="The same subject, accepted the other way")
        r, after = _post(env, both, "m44h-1", body)
        v = r.json()
        assert r.status_code == 202 and (v["status"], v["run_status"]) == ("PLANNED", "QUEUED"), r.text
        assert len(v["stages"]) == 19 and v["requested_by"] == "m44h-both"
        listed = env["c"].get("/sandbox/v1/executions", headers=_h(both), params={"limit": 50}).json()["items"]
        assert any(v["run_id"] in json.dumps(i) for i in listed)
        again, _ = _post(env, both, "m44h-1", body)
        assert again.status_code == 200 and again.json()["run_id"] == v["run_id"]
        done = _settled(env, both, v["run_id"])
    assert done["run_status"] == "AWAITING_APPROVAL", [(s["key"], s["status"], s["reason"]) for s in done["stages"]]
    old = {s["key"]: s["status"] for s in inline.json()["stages"]}
    assert {s["key"]: s["status"] for s in done["stages"]} == old  # the same work, elsewhere
    out = os.environ.get("M44_OUT")
    facts = {"accept_before_s": round(before, 2), "accept_after_s": round(after, 2),
             "stage_ms": {s["key"]: s["duration_ms"] for s in inline.json()["stages"] if s["duration_ms"]}}
    print("M44 latency", facts)
    if out:
        Path(out).write_text(json.dumps(facts), encoding="utf-8")
    assert after < 5 and after < before / 2
    # the person who asked is its requester, whoever ran the stages
    aid = done["waiting_for"]["approval_id"]
    dec = {"decision": "approve", "asset_hash": done["waiting_for"]["asset_hash"], "note": "checked"}
    own = env["c"].post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(both, "m44h-own"), json=dec)
    assert (own.status_code, own.json()["error_code"]) == (409, "SELF_APPROVAL"), own.text
    go = env["c"].post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(approver, "m44h-go"), json=dec)
    assert go.status_code == 200, go.text
    nxt = env["c"].post(f"{RUNS}/{v['run_id']}/advance", headers=_h(both), json={}).json()
    st = {s["key"]: s["status"] for s in nxt["stages"]}
    assert (nxt["run_status"], st["approval"], st["scheduling"]) == ("AWAITING_EVIDENCE", "PASS", "PASS"), nxt["stages"][16]
    assert nxt["published"] is False


def test_a_run_accepted_while_temporal_is_down_is_handed_over_later(env, monkeypatch):
    tok = env["pr"].author.token
    monkeypatch.setenv("BN_AUTOMATION_TEMPORAL_TIMEOUT_S", "1")
    with monkeypatch.context() as m:
        m.setenv("BN_TEMPORAL_TARGET", "127.0.0.1:9")
        r, took = _post(env, tok, "m44h-down", _body(topic="Accepted while the scheduler was away"))
        v = r.json()
        assert r.status_code == 202 and v["run_status"] == "QUEUED", r.text
        assert took < 10
        monkeypatch.setattr(HO, "RELAY_AFTER_S", 0)
        assert HO.relay_pending(env["db"]) == 0  # still down: it stays queued
    assert _get(env, tok, v["run_id"])["run_status"] == "QUEUED"
    with RealCoreWorker():
        assert HO.relay_pending(env["db"]) >= 1
        assert _settled(env, tok, v["run_id"])["run_status"] == "AWAITING_APPROVAL"
        with env["db"].engine.begin() as conn:  # it waits for a person now, not for a worker (other files leave queued runs)
            waiting = {str(x) for x in conn.execute(text("SELECT execution_id FROM production_runs_to_hand_over(0, :s, 1000)"),
                                                    {"s": HO.RELAY_STALE_S}).scalars()}
        assert v["run_id"] not in waiting
    assert _trace(env, v["run_id"]) == {"entries": 1, "generations": 1}


def _queued(env, monkeypatch, idem, **kw):
    """An accepted run no worker has taken (nothing polls: the hand-over is only recorded)."""
    monkeypatch.setattr(HO, "wanted", lambda *_: True)
    monkeypatch.setattr(HO, "hand_over", lambda row: "recorded")
    r, _ = _post(env, env["pr"].author.token, idem, _body(**kw))
    assert r.status_code == 202 and r.json()["run_status"] == "QUEUED", r.text
    return r.json()["run_id"]


def _work(env, rid):
    return HO.execute(env["svc"], env["app"], T1, B, rid)


@pytest.mark.parametrize("where,topic", [
    ("entry created", "Position sizing basics for forex beginners"), ("generation created", "Keeping a forex trading journal"),
    ("draft requested", "What a forex pip is worth"), ("generation done", "Why leverage magnifies forex losses"), ("image requested", "Reading a forex economic calendar")])
def test_a_worker_that_dies_leaves_no_duplicate(env, monkeypatch, where, topic):
    rid = _queued(env, monkeypatch, f"m44h-die-{where}", topic=topic)
    real, svc = PD.AsgiClient.request, env["svc"]
    died: list[str] = []

    def request(self, method, path, **kw):
        try:
            out = real(self, method, path, **kw)
        except BaseException:
            if died:
                raise Died(path) from None
            raise
        hit = {"entry created": path == "/sandbox/v1/calendar/entries",
               "generation done": path.endswith("/generate") or path == "/sandbox/v1/pipeline/runs",
               "image requested": "/media" in path or "/creative" in path}.get(where, False)
        if method == "POST" and hit and not died:
            died.append(path)
            raise Died(path)
        return out

    with monkeypatch.context() as m:
        m.setattr(PD.AsgiClient, "request", request)
        if where == "generation created":
            go = svc.brain.run

            def run(eid, *a, **kw):
                obj = (svc.brain.store.get(T1, B, eid) or {}).get("objective") or {}
                if obj.get("calendar_entry_id") or obj.get("standard_pipeline"):
                    died.append(eid)
                    raise Died(eid)
                return go(eid, *a, **kw)
            m.setattr(svc.brain, "run", run)
        if where == "draft requested":  # D-44: after the entry became DRAFTING, before the generation existed
            submit = svc.brain.submit

            def before(p, req, *a, **kw):
                if req.calendar_entry_id or req.standard_pipeline:
                    died.append("submit")
                    raise Died("submit")
                return submit(p, req, *a, **kw)
            m.setattr(svc.brain, "submit", before)
        with pytest.raises(Died):
            _work(env, rid)
    assert died
    assert _get(env, env["pr"].author.token, rid)["run_status"] == "RUNNING"
    out = _work(env, rid)
    v = _get(env, env["pr"].author.token, rid)
    assert out["run_status"] == "AWAITING_APPROVAL", [s["reason"] for s in v["stages"] if s["status"] == "HELD"]
    assert _trace(env, rid) == {"entries": 1, "generations": 1}


def test_only_one_worker_carries_out_a_run(env, monkeypatch):
    from brain_nexus.workflows import step_slots

    rid = _queued(env, monkeypatch, "m44h-two", topic="Two workers want the same run")
    with step_slots.exclusive(env["db"].engine.url, rid) as mine:
        assert mine
        with pytest.raises(PB.ProductionError) as e:
            _work(env, rid)
        assert (e.value.status, e.value.code) == (409, "RUN_BUSY")
    assert _work(env, rid)["run_status"] == "AWAITING_APPROVAL"
    assert _work(env, rid)["run_status"] == "AWAITING_APPROVAL"  # a repeated hand-over changes nothing
    assert _trace(env, rid) == {"entries": 1, "generations": 1}


def test_a_client_suspended_in_between_starts_nothing(env, monkeypatch):
    from brain_nexus.sandbox.service import SandboxError

    rid = _queued(env, monkeypatch, "m44h-susp", topic="The client was suspended in between")

    def refuse(_tenant, _brand, **_kw):
        raise SandboxError(409, "CLIENT_SUSPENDED", "suspended")

    with monkeypatch.context() as m:
        m.setattr(env["svc"], "require_client_executable", refuse)
        assert _work(env, rid)["status"] == "HELD"
    v = _get(env, env["pr"].author.token, rid)
    assert v["status"] == "HELD" and all(s["status"] == "PENDING" for s in v["stages"])


def test_the_relay_reads_ids_only_and_real_mode_is_never_handed_over(env, monkeypatch):
    rid = _queued(env, monkeypatch, "m44h-ids", topic="Only the ids travel")
    monkeypatch.undo()
    with env["db"].engine.begin() as conn:  # the application role, no client claimed
        rows = conn.execute(text("SELECT * FROM production_runs_to_hand_over(0, 0, 500)")).mappings().all()
        assert any(str(r["execution_id"]) == rid for r in rows)
        assert set(rows[0]) == {"tenant_id", "brand_id", "execution_id"}
        assert conn.execute(text("SELECT count(*) FROM brain_executions")).scalar() == 0
    p = env["svc"].principal(_h(env["pr"].author.token)["Authorization"])
    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "queue")
    monkeypatch.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "1")
    assert HO.wanted(p, "mock") is True and HO.wanted(p, "real") is False
    monkeypatch.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    assert HO.wanted(p, "mock") is False
    with env["db"].scoped(T1, B) as conn:
        conn.execute(text("UPDATE brain_executions SET status='CANCELLED' WHERE execution_id=:r"), {"r": uuid.UUID(rid)})
