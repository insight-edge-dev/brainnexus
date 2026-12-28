"""Mission 38 §11: three synthetic clients run their automations on their own (sandbox, pre-T00; DB + Temporal).

The acceptance demonstration of Mission 38, on the throwaway Postgres + Temporal of ``./dev.sh test backend``:

* three synthetic client organisations are onboarded **only through management operations** (platform API): each
  with two brands, brand policies, several social accounts, a team roster, approved knowledge and its own automations
  of different formats with its own independent schedule;
* the **real core worker factory** (``worker_main._build_workers("core")``: Temporal-Schedule workflow, scheduler fire
  activity with its own in-process app that accepts no bearer token, media-job workflow) runs in this process, and a
  **separate media worker OS process** (``worker_main run --role media``: no database, no credential) renders;
* ``BN_TEMPORAL_DISPATCH=queue``: every scheduled render goes to the media worker as a durable media job;
* **Temporal Schedules fire on their own** (sandbox 30 s cadence). No ``/trigger``, ``/runs`` or ``/scheduler/tick``
  call is made anywhere in this module; every fire is asserted ``source == "temporal"``;
* every run ends in the human approval queue (``awaiting_approval``); nothing is approved or published here;
* one client is suspended while the others keep running: its next fires are skipped with ``CLIENT_SUSPENDED``;
* usage, runs, media jobs, notifications, analytics and audit stay per client; cross-client reads are refused.

Mock provider only (``ai_mode="mock"``); zero real provider requests and zero publications are asserted from the DB.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from brain_nexus.media.render import engine
from brain_nexus.scenarios import inprocess
from brain_nexus.scenarios.inprocess import DEFAULT_TOPIC, FULLER
from brain_nexus.tests.m41lg_support import authorize_category
from brain_nexus.tests.test_m37_a2_distributed_workers import MediaWorkerProcess
from brain_nexus.workflows import worker_main as wm
from brain_nexus.workflows.automation import temporal_schedules as TS

pytestmark = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")

UTC = timezone.utc
OP = "platform-operator"
CLIENTS = ("m38x", "m38y", "m38z")
SUSPENDED = "m38z"
# each client: (brand, account platform, account format, automation template) -- different automations per client
PLAN = {
    "m38x": [("m38x-one", "whatsapp", "whatsapp_text", "whatsapp_educational"),
             ("m38x-two", "youtube", "youtube_short", "youtube_short")],
    "m38y": [("m38y-one", "whatsapp", "static_graphic", "static_graphic"),
             # lane F: OpenAI (mock) script -> claim checks -> HeyGen (mock) presenter jobs -> polling -> retrieval ->
             # timeline on the media worker -> render -> QC -> approval queue
             ("m38y-two", "youtube", "presenter_video", "youtube_longform_presenter")],
    "m38z": [("m38z-one", "whatsapp", "carousel", "carousel")],
}
SUFFIX = uuid.uuid4().hex[:10]
QUEUES = {"BN_TEMPORAL_CORE_QUEUE": f"proto-core-m38e2e-{SUFFIX}", "BN_TEMPORAL_MEDIA_QUEUE": f"proto-media-m38e2e-{SUFFIX}"}
ROTATION = ["Position sizing basics for forex beginners", "Stop-loss discipline for forex beginners",
            "Why leverage magnifies forex losses", "Keeping a forex trading journal"]

TOK: dict[str, str] = {"padmin": secrets.token_urlsafe(32)}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m38e-padmin", "roles": ["platform_admin"], "tenant_id": OP,
                                          "human": True}}
for _c, _rows in PLAN.items():
    _spec = {"admin": {"roles": ["tenant_admin"], "human": True},
             "viewer": {"roles": ["client_viewer"], "human": True, "brand_id": _rows[0][0]}}
    for _b, *_ in _rows:
        _spec[f"author@{_b}"] = {"roles": ["brand_editor", "publisher"], "human": True, "brand_id": _b}
        _spec[f"approver@{_b}"] = {"roles": ["sandbox_approver"], "human": True, "brand_id": _b}
        _spec[f"editor@{_b}"] = {"roles": ["brand_editor"], "human": True, "brand_id": _b}
        _spec[f"reviewer@{_b}"] = {"roles": ["brand_editor"], "human": True, "brand_id": _b}
        _spec[f"writer@{_b}"] = {"roles": ["viewer"], "human": True, "brand_id": _b}
    for _k, _v in _spec.items():
        _t = secrets.token_urlsafe(32)
        TOK[f"{_c}:{_k}"] = _t
        TABLE[_t] = {"actor_id": f"{_c}-{_k.replace('@', '-')}", "tenant_id": _c, **_v}


def H(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[key]}"}


# ---- workers --------------------------------------------------------------------------------------------------------
class RealCoreWorker:
    """``worker_main._build_workers("core")`` exactly as ``worker_main run --role core`` builds it, on its own loop.
    A larger activity pool than the A2 helper: three clients' fires block while their renders run on the media
    worker, and the media-job finalize activity must still find a free thread."""

    def __init__(self, threads: int = 12):
        self.threads = threads
        self.ready, self.error = threading.Event(), None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop: asyncio.Event | None = None
        self.t = threading.Thread(target=self._main, name="m38e2e-core", daemon=True)

    def _main(self) -> None:
        async def run():
            self._loop, self._stop = asyncio.get_running_loop(), asyncio.Event()
            client = await wm._connect(os.environ)
            with ThreadPoolExecutor(max_workers=self.threads, thread_name_prefix="m38e2e-core") as ex:
                async with wm._all(wm._build_workers("core", client, ex)):
                    self.ready.set()
                    await self._stop.wait()
        try:
            asyncio.run(run())
        except BaseException as e:  # noqa: BLE001
            self.error = e
            self.ready.set()

    def __enter__(self):
        self.t.start()
        assert self.ready.wait(90) and self.error is None, self.error
        return self

    def __exit__(self, *exc):
        if self._loop and self._stop:
            self._loop.call_soon_threadsafe(self._stop.set)
        self.t.join(120)


# ---- fixtures -------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def env(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("m38e2e")
    for k, v in {**QUEUES, "BN_TEMPORAL_DISPATCH": "queue", "BN_AUTOMATION_TEMPORAL_SYNC": "1",
                 "BN_PRODUCTION_RUNS_DIR": str(root / "runs"), "BN_MEDIA_STORE_DIR": str(root / "store"),
                 "BN_MEDIA_SCRATCH_DIR": str(root / "scratch"), "BN_MEDIA_JOB_START_WAIT_S": "60",
                 "BN_PROVIDER_CONFIG": str(root / "absent-provider-config.json")}.items():
        mp.setenv(k, v)
    yield root
    mp.undo()


@pytest.fixture(scope="module")
def c(db, settings, env):
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client


def _ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:600]}"
    return r.json()


def _seed_knowledge(c, cid, b):
    for i, (title, content) in enumerate(FULLER):
        _ok(c.post("/sandbox/v1/knowledge/items", headers=H(f"{cid}:editor@{b}"), json={
            "brand_id": b, "kind": "knowledge", "title": title, "content": content[:4000],
            "source_ref": f"synthetic:m38e2e:{b}:fuller#{i}", "topic": DEFAULT_TOPIC}), 201)
        doc = _ok(c.post("/sandbox/v1/knowledge/documents", headers=H(f"{cid}:writer@{b}"), json={
            "brand_id": b, "title": title, "content": content, "source_ref": f"synthetic:m38e2e:{b}:doc#{i}",
            "domain": "financial", "topic": DEFAULT_TOPIC}), 201)
        for chunk in doc["chunk_ids"]:
            _ok(c.post(f"/sandbox/v1/knowledge/chunks/{chunk}/review", headers=H(f"{cid}:reviewer@{b}"),
                       json={"brand_id": b, "decision": "APPROVED", "note": "independent synthetic review"}))


@pytest.fixture(scope="module")
def world(c):
    """Onboarding through management operations only (no SQL, no code)."""
    out: dict = {"accounts": {}, "automations": {}, "schedules": {}}
    for cid, rows in PLAN.items():
        brands = [{"brand_id": b, "name": f"{cid} {b.split('-')[-1]}",
                   "settings": {"tone": "calm and educational", "language": "en", "timezone": "UTC",
                                "approval_policy": "single_independent"}} for b, *_ in rows]
        brands.append({"brand_id": f"{cid}-spare", "name": f"{cid} spare"})  # second (or third) brand, no automation
        created = _ok(c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"M38 E2E {cid} (synthetic)", "brands": brands}), 201)
        _ok(c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                   json={"status": "active", "reason": "onboarded", "expected_version": created["version"]}))
        # Mission 41 Lane G (finding 11): production runs take the category from the record, so the Super Admin
        # records the forex category this client's content always used (it was a hard-coded default before)
        authorize_category(c, H("padmin"), cid)
        # team roster (lane E) through the client's own admin
        for b, *_ in rows:
            _ok(c.post(f"/sandbox/v1/clients/{cid}/team", headers=H(f"{cid}:admin"), json={
                "actor_id": f"{cid}-approver-{b.split('-')[-1]}", "display_name": f"Approver {b}",
                "roles": ["sandbox_approver"], "brand_id": b}), 201)
        for b, platform, fmt, _tpl in rows:
            ids = []
            for n in (1, 2):  # several accounts per brand; the automation targets the first
                acc = _ok(c.post("/sandbox/v1/accounts", headers=H(f"{cid}:admin"), json={
                    "brand_id": b, "platform": platform, "handle": f"{b}-{platform}-{n}",
                    "display_name": f"{b} {platform} {n}", "timezone": "UTC", "approved_formats": [fmt],
                    "credential_ref": f"vault://bn/{cid}/{b}/{platform}{n}"}), 201)
                ids.append(acc["account_id"])
            out["accounts"][b] = ids
            _seed_knowledge(c, cid, b)
        # a disabled-by-scope platform is onboarded as a disabled account and can never be an automation target
        ig = _ok(c.post("/sandbox/v1/accounts", headers=H(f"{cid}:admin"), json={
            "brand_id": rows[0][0], "platform": "instagram", "handle": f"{cid}-ig", "display_name": f"{cid} ig",
            "timezone": "UTC", "approved_formats": ["static_graphic"], "credential_ref": f"vault://bn/{cid}/ig"}), 201)
        assert ig["status"] == "disabled", ig
        out["instagram"] = {**out.get("instagram", {}), cid: ig["account_id"]}
    return out


def _activate(c, cid, b, tpl, acct, *, author: dict | None = None, approver: dict | None = None,
              rotation: list[str] | None = None, name: str | None = None):
    """Create, validate, independently approve and activate one automation through the API. Mission 41 lane F reuses
    it with its own principals (``author`` / ``approver`` headers) and topic rotation; the defaults are this
    module's."""
    author = author or H(f"{cid}:author@{b}")
    approver = approver or H(f"{cid}:approver@{b}")
    a = _ok(c.post("/sandbox/v1/automations", headers=author, json={
        "brand_id": b, "name": name or f"M38 E2E {tpl}", "template_id": tpl,
        "settings": {"account_ids": [acct], "topic_rotation": rotation or ROTATION}}), 201)
    aid = a["automation_id"]
    v = _ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/validate", headers=author))
    assert v["valid"], v
    ap = _ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/approve", headers=approver,
                    json={"note": "independent synthetic review"}))
    return _ok(c.post(f"/sandbox/v1/automations/{aid}/status", headers=author,
                      json={"status": "active", "expected_version": ap["version"]}))


def _fires(c, cid, b, sid, headers: dict | None = None):
    return _ok(c.get(f"/sandbox/v1/automations/schedules/{sid}/fires",
                     headers=headers or H(f"{cid}:author@{b}")))["items"]


def _wait(pred, what, timeout, dump=None):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = pred()
        if last:
            return last
        time.sleep(3)
    raise AssertionError(f"timed out after {timeout}s waiting for {what}; state: {dump() if dump else None}")


def _run_failure(c, cid, b, run_id, headers: dict | None = None):
    det = c.get(f"/sandbox/v1/automations/runs/{run_id}", headers=headers or H(f"{cid}:author@{b}")).json()
    return {"status": det.get("status") or det.get("run", {}).get("status"),
            "error": {k: det.get(k) for k in ("error_code", "error", "detail") if k in det},
            "run": {k: (det.get("run") or {}).get(k) for k in ("error_code", "status", "detail")},
            "stages": [{k: x.get(k) for k in ("stage", "status", "production_status", "reason", "error_code")}
                       for x in det.get("stages") or [] if x.get("status") not in ("succeeded", "skipped")][:4]}


def _temporal_brain_state(limit=3):
    """Diagnostics only: the latest CentralBrainWorkflow executions, their pending activities and last failures."""
    from brain_nexus.workflows.worker import connect

    async def go():
        cl = await connect()
        out = []
        async for wf in cl.list_workflows("WorkflowType = 'CentralBrainWorkflow'"):
            d = await cl.get_workflow_handle(wf.id).describe()
            raw = d.raw_description
            out.append({"id": wf.id, "status": str(wf.status), "task_queue": wf.task_queue,
                        "pending": [{"activity": a.activity_type.name, "attempt": a.attempt, "state": a.state,
                                     "last_failure": a.last_failure.message[:300] if a.HasField("last_failure") else None}
                                    for a in raw.pending_activities]})
            if len(out) >= limit:
                break
        return out
    try:
        return asyncio.run(go())
    except Exception as e:  # noqa: BLE001
        return f"unavailable: {type(e).__name__}: {e}"


def cleanup_temporal(schedule_ids: list[str], queue: str, reason: str = "e2e teardown") -> dict:
    """Teardown hygiene (Mission 40 recovery): delete the given Temporal Schedules (automation, research or knowledge
    schedule ids) and terminate any workflow still running on the module's unique core queue. Runs after every
    assertion, pass or fail; it never changes what a test asserts. Shared by the Mission 41 lane F journey."""
    from brain_nexus.workflows.worker import connect

    async def go():
        cl = await connect()
        out = {"schedules_deleted": 0, "workflows_terminated": 0}
        for tsid in schedule_ids:
            try:
                await cl.get_schedule_handle(tsid).delete()
                out["schedules_deleted"] += 1
            except Exception:  # noqa: BLE001 - already gone
                pass
        async for wf in cl.list_workflows(f"ExecutionStatus = 'Running' AND TaskQueue = '{queue}'"):
            try:
                await cl.get_workflow_handle(wf.id, run_id=wf.run_id).terminate(reason)
                out["workflows_terminated"] += 1
            except Exception:  # noqa: BLE001 - finished meanwhile
                pass
        return out
    try:
        return asyncio.run(go())
    except Exception as e:  # noqa: BLE001 - teardown never masks the test outcome
        return {"error": f"{type(e).__name__}: {e}"[:200]}


def _cleanup_temporal(world) -> dict:
    """This module's schedules (without it the five 30 s schedules kept firing into the shared throwaway Temporal for
    the rest of the suite and up to seven workflows stayed Running with no worker)."""
    ids = [TS.temporal_schedule_id(cid, world["schedules"][b]["schedule_id"])
           for cid, rows in PLAN.items() for b, *_ in rows if world.get("schedules", {}).get(b)]
    return cleanup_temporal(ids, QUEUES["BN_TEMPORAL_CORE_QUEUE"], "m38 e2e teardown")


def _count(admin_engine, sql, **kw):
    with admin_engine.begin() as conn:
        return conn.execute(text(sql), kw).scalar()


# ---- the demonstration ----------------------------------------------------------------------------------------------
def test_three_clients_run_scheduled_automations_on_temporal_and_media_workers(c, world, env, admin_engine):
    real_before = _count(admin_engine, "SELECT count(*) FROM provider_requests WHERE provider_id <> 'mock'")
    pub_before = _count(admin_engine, "SELECT count(*) FROM publish_records")
    started = datetime.now(UTC)
    media = MediaWorkerProcess(QUEUES, env / "scratch", env / "media.status.json", BN_MEDIA_STORE_DIR=str(env / "store"))
    media.start()
    try:
        with RealCoreWorker():
            # automations of different formats, each with its own schedule, created and synced to Temporal by the API
            for cid, rows in PLAN.items():
                for b, _p, _f, tpl in rows:
                    auto = _activate(c, cid, b, tpl, world["accounts"][b][0])
                    s = _ok(c.post(f"/sandbox/v1/automations/{auto['automation_id']}/schedules",
                                   headers=H(f"{cid}:author@{b}"), json={
                                       "kind": "sandbox_interval", "spec": {"every_seconds": 30}, "timezone": "UTC",
                                       "account_id": world["accounts"][b][0]}), 201)
                    assert s["temporal_state"] == "synced" and s["synthetic"] is True, s
                    world["automations"][b], world["schedules"][b] = auto, s

            for cid in CLIENTS:
                b = PLAN[cid][0][0]
                bad = _ok(c.post("/sandbox/v1/automations", headers=H(f"{cid}:author@{b}"), json={
                    "brand_id": b, "name": "M38 E2E disabled platform", "template_id": "static_graphic",
                    "settings": {"account_ids": [world["instagram"][cid]]}}), 201)
                v = _ok(c.post(f"/sandbox/v1/automations/{bad['automation_id']}/versions/1/validate",
                               headers=H(f"{cid}:author@{b}")))
                assert v["valid"] is False and any(i["code"] == "ACCOUNT_NOT_ELIGIBLE" for i in v["issues"]), v

            def executed(cid, b):
                return [x for x in _fires(c, cid, b, world["schedules"][b]["schedule_id"])
                        if x["source"] == "temporal" and x["outcome"] == "executed"]

            # 1. every schedule of every client fires on its own and reaches the approval queue
            first: dict[str, dict] = {}
            for cid, rows in PLAN.items():
                for b, *_ in rows:
                    sid = world["schedules"][b]["schedule_id"]
                    # Mission 41 central (recovery defect A): the fires API lists the newest slot first, and the 30 s
                    # schedules keep firing while the other brands are awaited, so a later fire of this brand can already
                    # be listed (correctly HELD with TOPIC_ALREADY_PLANNED while the first run's topic awaits approval).
                    # This step is about the first automatic fire: take the earliest executed one.
                    hits = _wait(lambda: executed(cid, b), f"an automatic fire for {b}", 600, dump=lambda: {
                        "fires": [(x["slot"], x["outcome"], x["reason"], x["run_status"]) for x in _fires(c, cid, b, sid)[:5]],
                        "failed_runs": [_run_failure(c, cid, b, x["run_id"]) for x in _fires(c, cid, b, sid)[:5]
                                        if x["outcome"] == "failed" and x["run_id"]][:1],
                        "central_brain_workflows": _temporal_brain_state(),
                        })
                    hit = min(hits, key=lambda x: datetime.fromisoformat(str(x["slot"]).replace("Z", "+00:00")))
                    det = _ok(c.get(f"/sandbox/v1/automations/runs/{hit['run_id']}", headers=H(f"{cid}:author@{b}")))
                    bad = [f"{x['stage']}:{x.get('production_status')}:{(x.get('reason') or '')[:160]}"
                           for x in det["stages"] if x["status"] not in ("succeeded", "skipped")]
                    assert hit["run_status"] == "awaiting_approval", (b, bad[:4])
                    assert hit["workflow_id"].startswith(TS.temporal_schedule_id(cid, world["schedules"][b]["schedule_id"]))
                    first[b] = hit

            # 1b. the presenter chain completed automatically and waits for approval
            pb = "m38y-two"
            det = _ok(c.get(f"/sandbox/v1/automations/runs/{first[pb]['run_id']}", headers=H(f"m38y:author@{pb}")))
            prun = det["production_run_id"]
            pp = _ok(c.get(f"/sandbox/v1/production/runs/{prun}/presenter-pipeline", headers=H(f"m38y:author@{pb}")))
            assert pp["status"] == "READY_FOR_APPROVAL", pp
            assert c.get(f"/sandbox/v1/production/runs/{prun}/presenter-pipeline",
                         headers=H("m38x:admin")).status_code == 404

            # 2. renders ran on the media worker process (durable media jobs), per client, never in this process.
            # Mission 41 central (recovery defect A): the schedules keep firing while step 1 waits, so a later fire's
            # jobs can still be QUEUED/RUNNING here. Freeze the set of jobs created before this point, wait (bounded)
            # until each of them has finished, and require every one of them to have SUCCEEDED on the media worker.
            # Jobs created after the cut-off belong to later fires that this step does not assert on.
            cutoff = datetime.now(UTC)

            def jobs_of(cid, b):
                with admin_engine.begin() as conn:
                    return conn.execute(text(
                        "SELECT tenant_id, brand_id, state, worker_identity, synthetic, publish_status"
                        " FROM media_jobs WHERE tenant_id=:t AND brand_id=:b AND created_at >= :s AND created_at < :e"),
                        {"t": cid, "b": b, "s": started, "e": cutoff}).mappings().all()

            for cid, rows in PLAN.items():
                for b, _p, fmt, _t in rows:
                    if fmt == "whatsapp_text":
                        continue  # a text post has no render stage
                    _wait(lambda: all(j["state"] in ("SUCCEEDED", "FAILED", "CANCELLED") for j in jobs_of(cid, b)),
                          f"the media jobs of {b} created before the cut-off to finish", 600,
                          dump=lambda: [dict(j) for j in jobs_of(cid, b)])
                    jobs = jobs_of(cid, b)
                    assert jobs, f"no media job for {b}"
                    assert all(j["state"] == "SUCCEEDED" for j in jobs), jobs
                    assert all(str(j["worker_identity"]).startswith(f"media:{media.pid}@") for j in jobs), jobs
                    assert media.pid != os.getpid()
                    assert all(j["synthetic"] and j["publish_status"] == "BLOCKED" for j in jobs)

            # 3. suspend one client mid-flight; the others keep firing, its fires are skipped
            cl = _ok(c.get(f"/sandbox/v1/clients/{SUSPENDED}", headers=H(f"{SUSPENDED}:admin")))
            _ok(c.post(f"/sandbox/v1/platform/clients/{SUSPENDED}/status", headers=H("padmin"),
                       json={"status": "suspended", "reason": "m38 e2e suspension drill",
                             "expected_version": cl["version"]}))
            suspended_at = datetime.now(UTC)
            zb = PLAN[SUSPENDED][0][0]

            def after(x):
                return datetime.fromisoformat(str(x["slot"]).replace("Z", "+00:00")) > suspended_at


            # the suspended client's own author is refused now (suspended client = read-only); its admin can read
            sk = None
            end = time.monotonic() + 240
            while time.monotonic() < end and not sk:
                hist = _ok(c.get(f"/sandbox/v1/automations/schedules/{world['schedules'][zb]['schedule_id']}/fires",
                                 headers=H(f"{SUSPENDED}:admin")))["items"]
                sk = [x for x in hist if x["source"] == "temporal" and after(x)]
                time.sleep(3)
            assert sk, "the suspended client's schedule did not fire (to be skipped) within 240 s"
            assert all(x["outcome"] == "skipped" and x["reason"] == "CLIENT_SUSPENDED" and x["run_id"] is None
                       for x in sk), sk
            assert _count(admin_engine, "SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND created_at > :s",
                          t=SUSPENDED, s=suspended_at) == 0
            for cid in ("m38x", "m38y"):
                b = PLAN[cid][0][0]
                again = _wait(lambda: [x for x in executed(cid, b) if after(x)], f"{b} firing after the suspension",
                              600)
                assert again[0]["run_id"] != first[b]["run_id"]
    finally:
        media.stop()
        print("m38 e2e temporal teardown:", _cleanup_temporal(world))

    # 4. no manual trigger anywhere: every fire in the history is Temporal's
    for cid, rows in PLAN.items():
        key = f"{cid}:admin"
        for b, *_ in rows:
            hist = _ok(c.get(f"/sandbox/v1/automations/schedules/{world['schedules'][b]['schedule_id']}/fires",
                             headers=H(key)))["items"]
            assert hist and all(x["source"] == "temporal" for x in hist), hist
        assert _count(admin_engine, "SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND trigger <> 'schedule'",
                      t=cid) == 0

    # 5. the approval queue holds complete packages, per client
    for cid, rows in PLAN.items():
        if cid == SUSPENDED:
            continue
        for b, *_ in rows:
            runs = _ok(c.get(f"/sandbox/v1/automations/runs?automation_id={world['automations'][b]['automation_id']}",
                             headers=H(f"{cid}:viewer" if b == rows[0][0] else f"{cid}:admin")))["items"]
            assert runs and all(r["tenant_id"] == cid and r["synthetic"] for r in runs)
            assert any(r["status"] == "awaiting_approval" for r in runs), [r["status"] for r in runs]

    # 6. isolation: runs, schedules, client data and analytics never cross clients
    xb, yb = PLAN["m38x"][0][0], PLAN["m38y"][0][0]
    assert c.get(f"/sandbox/v1/automations/runs/{first[xb]['run_id']}", headers=H("m38y:admin")).status_code == 404
    assert c.get(f"/sandbox/v1/automations/schedules/{world['schedules'][yb]['schedule_id']}",
                 headers=H("m38x:admin")).status_code == 404
    for path in ("analytics", "team", "notifications", "audit", "media"):
        assert c.get(f"/sandbox/v1/clients/m38y/{path}", headers=H("m38x:admin")).status_code in (403, 404), path
    for cid, rows in PLAN.items():
        an = _ok(c.get(f"/sandbox/v1/clients/{cid}/analytics", headers=H(f"{cid}:admin")))
        assert {x["brand_id"] for x in an["brands"]} <= {b for b, *_ in rows} | {f"{cid}-spare"}
        med = _ok(c.get(f"/sandbox/v1/clients/{cid}/media", headers=H(f"{cid}:admin")))
        assert all(m["brand_id"] in {b for b, *_ in rows} | {f"{cid}-spare"} for m in med["items"])
    with admin_engine.begin() as conn:
        usage = {r["tenant_id"]: r["n"] for r in conn.execute(text(
            "SELECT tenant_id, count(*) AS n FROM provider_requests WHERE tenant_id = ANY(:t) GROUP BY tenant_id"),
            {"t": list(CLIENTS)}).mappings()}
        mixed = conn.execute(text(
            "SELECT count(*) FROM automation_runs r JOIN brands b ON b.brand_id = r.brand_id"
            " WHERE r.tenant_id = ANY(:t) AND b.tenant_id <> r.tenant_id"), {"t": list(CLIENTS)}).scalar()
    assert mixed == 0
    assert usage.get("m38x") and usage.get("m38y"), usage  # each running client has its own (mock) usage records

    # 7. nothing real, nothing published
    # this demonstration adds none (other suite files seed fake-adapter rows, so the delta is what is asserted)
    assert _count(admin_engine, "SELECT count(*) FROM provider_requests WHERE provider_id <> 'mock'") == real_before
    assert _count(admin_engine, "SELECT count(*) FROM provider_requests WHERE provider_id <> 'mock'"
                  " AND tenant_id = ANY(:t)", t=list(CLIENTS)) == 0
    assert _count(admin_engine, "SELECT count(*) FROM publish_records") == pub_before
    assert _count(admin_engine, "SELECT count(*) FROM publish_records WHERE tenant_id = ANY(:t)", t=list(CLIENTS)) == 0
