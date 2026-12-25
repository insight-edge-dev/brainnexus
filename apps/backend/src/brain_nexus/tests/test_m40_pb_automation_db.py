"""Mission 40 lane PB: Automation Studio end-to-end gaps (DB + throwaway Temporal of ``./dev.sh test backend``).

1. The Studio shows the brand's publication approval policy; version approval stays one independent human.
2. Brand monthly budget: refused before execution (``BRAND_BUDGET_EXCEEDED``), explained by the budget preflight.
3. Cascade-paused schedules resume when the client is reactivated; a schedule a human paused never does.
4. The manual-takeover fence stays authoritative after a cascade auto-resume.
5. Fire timing: queueing delay vs the nominal slot, run start delay and duration; deferral never causes MISSED_SLOT.
6. Scheduler fairness: one running fire per client (advisory lock), retry then ``DEFERRED_TENANT_BUSY``, recorded.
7. Real Temporal worker: a second fire of the same client frees its scheduler slot (retryable ``TENANT_BUSY``),
   another client's fire proceeds meanwhile, and the deferred fire executes once the first finishes.

Everything is created through the API; executions use a fake executor (no production pipeline, mock only); nothing
is published or spent.
"""

from __future__ import annotations

import asyncio
import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.workflows.automation import temporal_schedules as TS
from brain_nexus.workflows.automation.store import AutomationStore

UTC = timezone.utc
OP = "platform-operator"
CLIENTS = ("m40pba", "m40pbb", "m40pbc")
QUEUE = f"proto-core-m40pb-{uuid.uuid4().hex[:10]}"
TOK: dict[str, str] = {"padmin": secrets.token_urlsafe(32)}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m40pb-padmin", "roles": ["platform_admin"], "tenant_id": OP,
                                          "human": True}}
for _c in CLIENTS:
    for _k, _spec in {
        "admin": {"roles": ["tenant_admin"], "human": True},
        "author": {"roles": ["brand_editor", "publisher"], "human": True, "brand_id": f"{_c}-one"},
        "author2": {"roles": ["brand_editor", "publisher"], "human": True, "brand_id": f"{_c}-two"},
        "approver": {"roles": ["sandbox_approver"], "human": True, "brand_id": f"{_c}-one"},
        "approver2a": {"roles": ["sandbox_approver"], "human": True, "brand_id": f"{_c}-two"},
        "runner": {"roles": ["automation_runner", "sandbox_approver"], "brand_id": f"{_c}-two"},
        "viewer": {"roles": ["client_viewer"], "human": True, "brand_id": f"{_c}-one"},
    }.items():
        _t = secrets.token_urlsafe(32)
        TOK[f"{_c}:{_k}"] = _t
        TABLE[_t] = {"actor_id": f"{_c}-{_k}", "tenant_id": _c, **_spec}

A = "/sandbox/v1/automations"


def H(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[key]}"}


def _ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:600]}"
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m40pb-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m40pb-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m40pb-cfg") / "absent.json"))
    mp.setenv("BN_TEMPORAL_CORE_QUEUE", QUEUE)
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")  # schedules stay DB-only; the Temporal test starts fires itself
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def world(c):
    out: dict = {"acct": {}, "acct2": {}}
    for cid in CLIENTS:
        r = _ok(c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"M40 PB {cid} (synthetic)",
            "brands": [{"brand_id": f"{cid}-one", "name": "One"}, {"brand_id": f"{cid}-two", "name": "Two"}]}), 201)
        _ok(c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                   json={"status": "active", "reason": "onboarded", "expected_version": r["version"]}))
        for key, brand in (("acct", f"{cid}-one"), ("acct2", f"{cid}-two")):
            acc = _ok(c.post("/sandbox/v1/accounts", headers=H(f"{cid}:admin"), json={
                "brand_id": brand, "platform": "whatsapp", "handle": f"{brand}-wa", "display_name": f"{brand}-wa",
                "timezone": "UTC", "approved_formats": ["whatsapp_text"],
                "credential_ref": f"vault://bn/{brand}/wa"}), 201)
            out[key][cid] = acc["account_id"]
    return out


def _store(c) -> AutomationStore:
    svc = c.app.state.sandbox
    return AutomationStore(svc.db, svc.settings)


def _automation(c, cid, acct, *, brand="one", author="author", approver="approver", name="M40 PB"):
    a = _ok(c.post(A, headers=H(f"{cid}:{author}"), json={
        "brand_id": f"{cid}-{brand}", "name": name, "template_id": "whatsapp_educational",
        "settings": {"account_ids": [acct]}}), 201)
    aid = a["automation_id"]
    assert _ok(c.post(f"{A}/{aid}/versions/1/validate", headers=H(f"{cid}:{author}")))["valid"]
    if approver is None:
        return a
    ap = _ok(c.post(f"{A}/{aid}/versions/1/approve", headers=H(f"{cid}:{approver}"), json={"note": "review"}))
    return _ok(c.post(f"{A}/{aid}/status", headers=H(f"{cid}:{author}"),
                      json={"status": "active", "expected_version": ap["version"]}))


def _schedule(c, cid, aid, acct, times, *, author="author", missed="skip"):
    return _ok(c.post(f"{A}/{aid}/schedules", headers=H(f"{cid}:{author}"), json={
        "kind": "daily", "spec": {"times": times}, "timezone": "UTC", "account_id": acct,
        "missed_policy": missed}), 201)


def _sched(admin_engine, sid):
    with admin_engine.connect() as a:
        return tuple(a.execute(text("SELECT status, status_reason FROM automation_schedules WHERE schedule_id=:s"),
                               {"s": sid}).one())


def _audits(admin_engine, tid, event, ref=None) -> int:
    with admin_engine.connect() as a:
        return a.execute(text(
            "SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type'=:e"
            " AND (CAST(:r AS text) IS NULL OR event->'envelope'->>'task_id'=:r)"),
            {"t": tid, "e": event, "r": ref}).scalar()


@contextmanager
def _fake_executor(_p):
    yield lambda p, plan, run: {"run_status": "AWAITING_APPROVAL", "run_id": None}


def _brand(c, cid, brand, body):
    cur = _ok(c.get(f"/sandbox/v1/clients/{cid}/brands/{brand}", headers=H(f"{cid}:admin")))
    return _ok(c.patch(f"/sandbox/v1/clients/{cid}/brands/{brand}", headers=H(f"{cid}:admin"),
                       json={"expected_version": cur["version"], **body}))


def _slot_minute(delta_min: int = 0) -> datetime:
    return (datetime.now(UTC) + timedelta(minutes=delta_min)).replace(second=0, microsecond=0)


# ---- 1. approval policy shown in the Studio; version approval keeps one independent human ---------------------------
def test_studio_shows_the_publication_approval_policy_and_version_approval_stays_independent(c, world, admin_engine):
    cid = "m40pba"
    _brand(c, cid, f"{cid}-two", {"settings": {"approval_policy": "dual_independent"}})
    a = _automation(c, cid, world["acct2"][cid], brand="two", author="author2", approver=None, name="M40 PB dual")
    aid = a["automation_id"]
    got = _ok(c.get(f"{A}/{aid}", headers=H(f"{cid}:author2")))
    assert got["approval_policy"] == {"policy": "dual_independent", "source": "brand", "required_signers": 2}
    # negative paths of the version approval: the author, a workload identity
    own = c.post(f"{A}/{aid}/versions/1/approve", headers=H(f"{cid}:author2"), json={"note": "mine"})
    assert own.status_code == 403 and own.json()["error_code"] in ("APPROVER_REQUIRED", "SELF_APPROVAL"), own.text
    bot = c.post(f"{A}/{aid}/versions/1/approve", headers=H(f"{cid}:runner"), json={"note": "workload"})
    assert bot.status_code == 403, bot.text
    assert _ok(c.get(f"{A}/{aid}", headers=H(f"{cid}:author2")))["approved_version"] is None
    # one independent human approves the version (Mission 39 contract: dual_independent binds the content approvals
    # of the runs, test_m39_approvals::test_scheduled_fire_cannot_reach_publication_without_the_second_approver)
    ok = _ok(c.post(f"{A}/{aid}/versions/1/approve", headers=H(f"{cid}:approver2a"), json={"note": "review"}))
    assert ok["approved_version"] == 1 and ok["approval_policy"]["policy"] == "dual_independent"
    assert _audits(admin_engine, cid, "automation.version_approved", aid) == 1
    # brand one has no policy: the default
    single = _automation(c, cid, world["acct"][cid], name="M40 PB single")
    assert single["status"] == "active"
    one = _ok(c.get(f"{A}/{single['automation_id']}", headers=H(f"{cid}:author")))
    assert one["approval_policy"] == {"policy": "single_independent", "source": "default", "required_signers": 1}
    _brand(c, cid, f"{cid}-two", {"settings": {"approval_policy": ""}})


# ---- 2. brand budget -------------------------------------------------------------------------------------------------
def test_brand_budget_refuses_before_execution_and_the_preflight_explains_it(c, world, admin_engine):
    cid = "m40pba"
    a = _automation(c, cid, world["acct"][cid], name="M40 PB budget")
    aid = a["automation_id"]
    pre = _ok(c.get(f"{A}/{aid}/budget", headers=H(f"{cid}:author")))
    ceiling = pre["ceiling_microcredits"]
    assert ceiling and ceiling > 0 and pre["basis"] == "approved" and pre["synthetic"] is True
    assert all(ch["scope"] != "brand" for ch in pre["checks"])  # no brand budget yet: no brand check at all
    for bad in (-1, True, 1.5, "12a", 10**16):
        r = c.patch(f"/sandbox/v1/clients/{cid}/brands/{cid}-one", headers=H(f"{cid}:admin"), json={
            "expected_version": _ok(c.get(f"/sandbox/v1/clients/{cid}/brands/{cid}-one",
                                          headers=H(f"{cid}:admin")))["version"],
            "settings": {"monthly_budget_microcredits": bad}})
        assert r.status_code == 422 and r.json()["error_code"] == "VALIDATION_FAILED", (bad, r.text)
    with admin_engine.connect() as conn:
        used = conn.execute(text(
            "SELECT coalesce(sum(estimated_cost_microcredits), 0) FROM automation_runs WHERE tenant_id=:t AND"
            " brand_id=:b AND status NOT IN ('cancelled','skipped') AND created_at >= date_trunc('month', now())"),
            {"t": cid, "b": f"{cid}-one"}).scalar()
    _brand(c, cid, f"{cid}-one", {"settings": {"monthly_budget_microcredits": str(int(used) + ceiling - 1)}})
    pre = _ok(c.get(f"{A}/{aid}/budget", headers=H(f"{cid}:viewer")))
    brand = next(ch for ch in pre["checks"] if ch["scope"] == "brand")
    assert pre["fits"] is False and pre["refusal_code"] == "BRAND_BUDGET_EXCEEDED"
    assert brand["fits"] is False and brand["remaining"] == ceiling - 1 and brand["reserved"] == int(used)
    # the guard refuses deterministically before anything executes (manual run and scheduler fire)
    run = c.post(f"{A}/{aid}/runs", headers={**H(f"{cid}:author"), "Idempotency-Key": f"m40pb-{uuid.uuid4()}"},
                 json={"trigger": "manual", "account_id": world["acct"][cid]})
    assert run.status_code == 402 and run.json()["error_code"] == "BRAND_BUDGET_EXCEEDED", run.text
    slot = _slot_minute()
    s = _schedule(c, cid, aid, world["acct"][cid], [slot.strftime("%H:%M")])
    out = _store(c).fire(cid, s["schedule_id"], slot, executor_factory=_fake_executor)
    assert out["outcome"] == "skipped" and out["reason"] == "BRAND_BUDGET_EXCEEDED" and out["run_id"] is None, out
    fires = _ok(c.get(f"{A}/schedules/{s['schedule_id']}/fires", headers=H(f"{cid}:author")))
    assert fires["items"][0]["explanation"] == "the brand's monthly budget would be exceeded"
    # enough budget: the run reserves its ceiling before execution, and the preflight sees the reservation
    _brand(c, cid, f"{cid}-one", {"settings": {"monthly_budget_microcredits": int(used) + 10 * ceiling}})
    assert _ok(c.get(f"{A}/{aid}/budget", headers=H(f"{cid}:author")))["fits"] is True
    out = _store(c).fire(cid, s["schedule_id"], slot, executor_factory=_fake_executor)
    assert out["outcome"] == "executed" and out["run_status"] == "awaiting_approval", out
    pre = _ok(c.get(f"{A}/{aid}/budget", headers=H(f"{cid}:author")))
    assert next(ch for ch in pre["checks"] if ch["scope"] == "brand")["reserved"] == int(used) + ceiling
    _brand(c, cid, f"{cid}-one", {"settings": {"monthly_budget_microcredits": ""}})  # "" clears the budget
    assert c.get(f"{A}/{uuid.uuid4()}/budget", headers=H(f"{cid}:author")).json()["error_code"] == "NOT_FOUND"
    assert c.get(f"{A}/{aid}/budget", headers=H("m40pbb:admin")).status_code == 404  # other client: not found


def test_a_run_started_by_hand_is_for_the_automations_own_account(c, world, admin_engine):
    """Mission 44, D-38: such a run named no account, so its page showed a planning slot and the account's budget was skipped."""
    cid = "m40pba"
    acct = world["acct"][cid]
    aid = _automation(c, cid, acct, name="M44 own account")["automation_id"]

    def budget(v):
        with admin_engine.begin() as conn:
            conn.execute(text("UPDATE social_accounts SET budget_microcredits=:v WHERE account_id=:a"), {"v": v, "a": acct})

    budget(0)
    try:
        r = c.post(f"{A}/{aid}/runs", headers={**H(f"{cid}:author"), "Idempotency-Key": f"m44-{uuid.uuid4()}"},
                   json={"trigger": "manual"})
    finally:
        budget(None)
    assert (r.status_code, r.json()["error_code"]) == (402, "ACCOUNT_BUDGET_EXCEEDED"), r.text


# ---- 3. cascade resume on client reactivation ----------------------------------------------------------------------
def test_client_reactivation_resumes_cascade_paused_schedules_never_a_human_pause(c, world, admin_engine):
    cid = "m40pbc"
    a = _automation(c, cid, world["acct"][cid], name="M40 PB cascade")
    s1 = _schedule(c, cid, a["automation_id"], world["acct"][cid], ["06:00"])["schedule_id"]
    s2 = _schedule(c, cid, a["automation_id"], world["acct"][cid], ["07:00"])["schedule_id"]
    _brand(c, cid, f"{cid}-one", {"status": "paused"})
    assert _sched(admin_engine, s1) == _sched(admin_engine, s2) == ("paused", "CASCADE:BRAND_PAUSED")
    # a human pauses s2 individually: it becomes a human pause and is never auto-resumed
    cur = _ok(c.get(f"{A}/schedules/{s2}", headers=H(f"{cid}:author")))["schedule"]
    _ok(c.post(f"{A}/schedules/{s2}/status", headers=H(f"{cid}:author"),
               json={"status": "paused", "expected_version": cur["version"]}))
    assert _sched(admin_engine, s2) == ("paused", None)
    cl = _ok(c.get(f"/sandbox/v1/clients/{cid}", headers=H(f"{cid}:admin")))
    sus = _ok(c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                     json={"status": "suspended", "reason": "m40 pb drill", "expected_version": cl["version"]}))
    # the brand cause clears while the client is suspended: nothing may resume yet (the client blocks it)
    _brand(c, cid, f"{cid}-one", {"status": "active"})
    assert _sched(admin_engine, s1) == ("paused", "CASCADE:BRAND_PAUSED")
    react = _ok(c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                       json={"status": "active", "reason": "reinstated", "expected_version": sus["version"]}))
    assert _sched(admin_engine, s1) == ("active", None)  # every cause cleared -> resumed on reactivation
    assert _sched(admin_engine, s2) == ("paused", None)  # the human pause stays
    assert react["reconciliation"].get("auto_resumed_schedules") == 1
    assert _audits(admin_engine, cid, "automation.schedule_auto_resumed") == 1


# ---- 4. takeover stays authoritative after an auto-resume ------------------------------------------------------------
def test_takeover_fence_stays_authoritative_after_a_cascade_auto_resume(c, world, admin_engine):
    cid = "m40pbb"
    a = _automation(c, cid, world["acct"][cid], name="M40 PB takeover")
    slot = _slot_minute()
    sid = _schedule(c, cid, a["automation_id"], world["acct"][cid], [slot.strftime("%H:%M")])["schedule_id"]
    _ok(c.post(f"{A}/takeovers/{cid}-one/take", headers=H(f"{cid}:admin"), json={"reason": "human handles it"}))
    try:
        _brand(c, cid, f"{cid}-one", {"status": "paused"})
        assert _sched(admin_engine, sid) == ("paused", "CASCADE:BRAND_PAUSED")
        _brand(c, cid, f"{cid}-one", {"status": "active"})
        assert _sched(admin_engine, sid) == ("active", None)  # the cascade lifted ...
        out = _store(c).fire(cid, sid, slot, executor_factory=_fake_executor)
        assert out["outcome"] == "skipped" and out["reason"] == "TAKEOVER_ACTIVE" and out["run_id"] is None, out
    finally:
        st = _ok(c.get(f"{A}/takeovers/{cid}-one", headers=H(f"{cid}:admin")))
        _ok(c.post(f"{A}/takeovers/{cid}-one/release", headers=H(f"{cid}:admin"),
                   json={"expected_fence": st["fence"]}))
    out = _store(c).fire(cid, sid, slot, executor_factory=_fake_executor)  # ... the hand-back lets it run
    assert out["outcome"] == "executed", out


# ---- 5. fire timing -------------------------------------------------------------------------------------------------
def test_fire_records_queue_delay_run_timing_and_deferral_never_misses_the_slot(c, world, admin_engine):
    cid = "m40pba"
    a = _automation(c, cid, world["acct"][cid], name="M40 PB timing")
    aid = a["automation_id"]
    slot = _slot_minute(-1)
    sid = _schedule(c, cid, aid, world["acct"][cid], [slot.strftime("%H:%M")])["schedule_id"]
    timing = {"activity_scheduled_at": slot + timedelta(seconds=5), "activity_started_at": slot + timedelta(seconds=95),
              "attempt": 3}
    out = _store(c).fire(cid, sid, slot, executor_factory=_fake_executor, timing=timing)
    assert out["outcome"] == "executed" and out["timing"]["queue_delay_s"] == 95.0, out
    assert out["timing"]["attempt"] == 3 and out["timing"]["run_duration_s"] is not None
    fire = _ok(c.get(f"{A}/schedules/{sid}/fires", headers=H(f"{cid}:author")))["items"][0]
    assert fire["detail"]["timing"]["queue_delay_s"] == 95.0 and fire["detail"]["timing"]["run_duration_s"] >= 0
    det = _ok(c.get(f"{A}/runs/{out['run_id']}", headers=H(f"{cid}:author")))
    assert det["timing"]["start_delay_s"] is not None and det["timing"]["start_delay_s"] >= 0, det["timing"]
    assert det["fire"]["timing"]["queue_delay_s"] == 95.0
    runs = _ok(c.get(f"{A}/runs", params={"automation_id": aid}, headers=H(f"{cid}:viewer")))["items"]
    assert runs[0]["timing"]["start_delay_s"] == det["timing"]["start_delay_s"]
    # a slot 20 min old misses under 'skip' ... unless the lateness reference is the first attempt (fairness deferral)
    late = _slot_minute(-20)
    s2 = _schedule(c, cid, aid, world["acct"][cid], [late.strftime("%H:%M")])["schedule_id"]
    missed = _store(c).fire(cid, s2, late, executor_factory=None)
    assert missed["reason"] == "MISSED_SLOT", missed
    s3 = _schedule(c, cid, aid, world["acct"][cid], [late.strftime("%H:%M")])["schedule_id"]
    kept = _store(c).fire(cid, s3, late, executor_factory=_fake_executor, lateness_ref=late + timedelta(minutes=1))
    assert kept["outcome"] == "executed", kept


# ---- 6. one running fire per client: lock + recorded deferral ----------------------------------------------------------
def test_tenant_fire_lock_is_per_client_and_busy_fires_are_recorded(c, world, admin_engine):
    st = _store(c)
    with st.tenant_fire_lock("m40pba") as a1:
        with st.tenant_fire_lock("m40pba") as a2, st.tenant_fire_lock("m40pbb") as b1:
            assert (a1, a2, b1) == (True, False, True)
    with st.tenant_fire_lock("m40pba") as again:
        assert again is True  # released on exit
    cid = "m40pba"
    a = _automation(c, cid, world["acct"][cid], name="M40 PB busy")
    slot = _slot_minute()
    sid = _schedule(c, cid, a["automation_id"], world["acct"][cid], [slot.strftime("%H:%M")])["schedule_id"]
    before = _ok(c.get(f"{A}/schedules/{sid}", headers=H(f"{cid}:author")))["schedule"]["next_run_at"]
    r1 = st.record_tenant_busy(cid, sid, slot, workflow_id="wf-m40pb", attempt=1, max_attempts=2, retry_in_s=30,
                               final=False, timing={"activity_started_at": slot + timedelta(seconds=2)})
    assert r1["outcome"] == "queued" and r1["reason"] == "TENANT_BUSY_RETRY"
    item = _ok(c.get(f"{A}/schedules/{sid}/fires", headers=H(f"{cid}:author")))["items"][0]
    assert item["outcome"] == "queued" and item["detail"]["tenant_busy"]["retry_in_s"] == 30 and item["explanation"]
    r2 = st.record_tenant_busy(cid, sid, slot, workflow_id="wf-m40pb", attempt=2, max_attempts=2, retry_in_s=60,
                               final=True)
    assert r2["outcome"] == "skipped" and r2["reason"] == "DEFERRED_TENANT_BUSY"
    item = _ok(c.get(f"{A}/schedules/{sid}/fires", headers=H(f"{cid}:author")))["items"][0]
    assert item["outcome"] == "skipped" and item["reason"] == "DEFERRED_TENANT_BUSY" and item["attempts"] == 2
    assert [h["reason"] for h in item["detail"]["history"]] == ["TENANT_BUSY_RETRY"]
    assert "never dropped silently" in item["explanation"]
    assert _audits(admin_engine, cid, "automation.schedule_fire_deferred", sid) == 1
    after = _ok(c.get(f"{A}/schedules/{sid}", headers=H(f"{cid}:author")))["schedule"]
    assert after["next_run_at"] >= before and after["status"] == "active"
    with admin_engine.connect() as conn:  # nothing ran for the deferred slot
        assert conn.execute(text("SELECT count(*) FROM automation_runs WHERE schedule_id=:s"), {"s": sid}).scalar() == 0
    assert st.record_tenant_busy("m40pbb", sid, slot, workflow_id=None, attempt=1, max_attempts=2, retry_in_s=1,
                                 final=False)["outcome"] == "refused"  # another client's schedule id: nothing


# ---- 7. real Temporal: the busy fire frees its slot ------------------------------------------------------------------
@contextmanager
def _scheduler_worker(c, *, slots=2):
    from temporalio.worker import Worker

    from brain_nexus.workflows.worker import connect

    host = TS.SchedulerHost(svc=c.app.state.sandbox, app=c.app)
    stop, ready, err = threading.Event(), threading.Event(), []

    def run():
        async def main():
            client = await connect()
            with ThreadPoolExecutor(max_workers=slots + 2, thread_name_prefix="m40pb-sched") as ex:
                w = Worker(client, task_queue=QUEUE, workflows=[TS.AutomationScheduleWorkflow])
                f = Worker(client, task_queue=TS.scheduler_queue_for(QUEUE), max_concurrent_activities=slots,
                           activities=[TS.AutomationSchedulerActivities(lambda: host).fire], activity_executor=ex)
                async with w, f:
                    ready.set()
                    while not stop.is_set():
                        await asyncio.sleep(0.2)
        try:
            asyncio.run(main())
        except Exception as e:  # noqa: BLE001
            err.append(e)
            ready.set()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    assert ready.wait(60) and not err, err
    try:
        yield
    finally:
        stop.set()
        t.join(60)


def _start(tid: str, sid: str, slot: datetime):
    from brain_nexus.workflows.worker import connect

    async def go():
        client = await connect()
        wid = f"{TS.temporal_schedule_id(tid, sid)}-{slot.strftime('%Y-%m-%dT%H:%M:%SZ')}"
        return await client.start_workflow(TS.WORKFLOW_NAME, TS.ScheduleFireInput(tenant_id=tid, schedule_id=sid),
                                           id=wid, task_queue=QUEUE)
    return asyncio.run(go()).id


def _result(wid: str, timeout: float = 90):
    from brain_nexus.workflows.worker import connect

    async def go():
        client = await connect()
        return await asyncio.wait_for(client.get_workflow_handle(wid, result_type=TS.ScheduleFireResult).result(),
                                      timeout)
    return asyncio.run(go())


def _wait(pred, timeout=60, what=""):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.5)
    raise AssertionError(f"timed out waiting for {what}")


def test_temporal_one_running_fire_per_client_frees_the_scheduler_slot(c, world, admin_engine, monkeypatch):
    from brain_nexus.workflows.automation import execution

    gate, blocked = threading.Event(), set()

    @contextmanager
    def runner(_svc, _app, _p, _label):
        def ex(p, plan, run):
            if str(run.get("schedule_id")) in blocked:
                assert gate.wait(90), "gate never opened"
            return {"run_status": "AWAITING_APPROVAL", "run_id": None}
        yield ex

    monkeypatch.setattr(execution, "runner_executor", runner)
    monkeypatch.setenv("BN_SCHEDULER_TENANT_BUSY_ATTEMPTS", "6")
    monkeypatch.setenv("BN_SCHEDULER_TENANT_BUSY_DELAY_S", "2")
    slot = _slot_minute()
    hh = slot.strftime("%H:%M")
    a_auto = _automation(c, "m40pba", world["acct"]["m40pba"], name="M40 PB fair A")["automation_id"]
    b_auto = _automation(c, "m40pbb", world["acct"]["m40pbb"], name="M40 PB fair B")["automation_id"]
    a1 = _schedule(c, "m40pba", a_auto, world["acct"]["m40pba"], [hh])["schedule_id"]
    a2 = _schedule(c, "m40pba", a_auto, world["acct"]["m40pba"], [hh])["schedule_id"]
    a3 = _schedule(c, "m40pba", a_auto, world["acct"]["m40pba"], [hh])["schedule_id"]
    b1 = _schedule(c, "m40pbb", b_auto, world["acct"]["m40pbb"], [hh])["schedule_id"]
    blocked.add(a1)

    def fire_row(sid):
        with admin_engine.connect() as conn:
            r = conn.execute(text("SELECT outcome, reason, attempts, detail FROM automation_schedule_fires WHERE"
                                  " schedule_id=:s AND source='temporal'"), {"s": sid}).mappings().first()
            return dict(r) if r else None

    def run_status(sid):
        with admin_engine.connect() as conn:
            return conn.execute(text("SELECT status FROM automation_runs WHERE schedule_id=:s"), {"s": sid}).scalar()

    with _scheduler_worker(c, slots=2):
        w1 = _start("m40pba", a1, slot)
        _wait(lambda: run_status(a1) == "running", what="fire A1 running")
        w2 = _start("m40pba", a2, slot)
        busy = _wait(lambda: (fire_row(a2) or {}).get("reason") == "TENANT_BUSY_RETRY" and fire_row(a2),
                     what="A2 deferred as TENANT_BUSY")
        assert busy["outcome"] == "queued" and run_status(a2) is None  # nothing ran for A2 yet
        # another client's fire is not held back: A2 released its scheduler slot instead of waiting in it
        rb = _result(_start("m40pbb", b1, slot), timeout=45)
        assert rb.outcome == "executed" and rb.run_status == "awaiting_approval", rb
        gate.set()  # A1 finishes; A2's next attempt takes the client's slot and executes
        r1, r2 = _result(w1), _result(w2)
        assert r1.outcome == "executed" and r2.outcome == "executed", (r1, r2)
        row2 = fire_row(a2)
        assert row2["attempts"] >= 2 and "TENANT_BUSY_RETRY" in [h["reason"] for h in row2["detail"]["history"]]
        assert row2["detail"]["timing"]["attempt"] >= 2 and row2["detail"]["timing"]["queue_delay_s"] >= 0
        assert r2.detail["timing"]["run_duration_s"] is not None
        # give-up: the client's slot stays taken through every bounded attempt -> recorded deferral, nothing ran
        monkeypatch.setenv("BN_SCHEDULER_TENANT_BUSY_ATTEMPTS", "2")
        monkeypatch.setenv("BN_SCHEDULER_TENANT_BUSY_DELAY_S", "1")
        with _store(c).tenant_fire_lock("m40pba") as held:
            assert held
            r3 = _result(_start("m40pba", a3, slot), timeout=45)
        assert r3.outcome == "skipped" and r3.reason == "DEFERRED_TENANT_BUSY", r3
        row3 = fire_row(a3)
        assert row3["reason"] == "DEFERRED_TENANT_BUSY" and row3["attempts"] == 2 and run_status(a3) is None
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM provider_requests WHERE tenant_id = ANY(:t) AND"
                                 " provider_id <> 'mock'"), {"t": list(CLIENTS)}).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM publish_records WHERE tenant_id = ANY(:t)"),
                            {"t": list(CLIENTS)}).scalar() == 0
