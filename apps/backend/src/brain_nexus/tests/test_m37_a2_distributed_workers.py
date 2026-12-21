"""Mission 37 lane A2: distributed worker execution (I-2 API dispatch, I-3 media queue increment). Sandbox, pre-T00.

Pure tests (settings, ids, registration guard, health) need nothing. The Temporal tests use the throwaway Temporal and
Postgres of ``./dev.sh test backend``. The topology / crash / shutdown tests start the media worker as a REAL separate
OS process (``python -m brain_nexus.workflows.worker_main run --role media``) with a clean environment (no database
setting, no credential), and a core worker in this process; every test uses its own unique queue names, so nothing
crosses into other tests or into the developer's Temporal. No provider, no publication; renders are synthetic.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import text

from brain_nexus.config.environment import ConfigError
from brain_nexus.config.settings import load_worker_config
from brain_nexus.workflows import dispatch as dsp
from brain_nexus.workflows import worker_main as wm

BACKEND = Path(__file__).resolve().parents[3]


# ---- settings layer ---------------------------------------------------------------------------------------------
def test_worker_config_defaults_keep_existing_queue_names():
    wc = load_worker_config({}.get, "test")
    assert (wc.core_queue, wc.media_queue, wc.dispatch) == ("proto-core", "proto-media", "inprocess")
    assert wc.max_concurrent_activities == 4 and wc.graceful_shutdown_s == 30.0
    assert load_worker_config({}.get, "staging").dispatch == "queue"  # deployed default: real workers


@pytest.mark.parametrize("env,needle", [
    ({"BN_TEMPORAL_CORE_QUEUE": "core"}, "BN_TEMPORAL_CORE_QUEUE"),
    ({"BN_TEMPORAL_MEDIA_QUEUE": "proto-core"}, "must differ"),
    ({"BN_TEMPORAL_DISPATCH": "celery"}, "BN_TEMPORAL_DISPATCH"),
    ({"BN_WORKER_MAX_ACTIVITIES": "0"}, "BN_WORKER_MAX_ACTIVITIES"),
    ({"BN_WORKER_MAX_ACTIVITIES": "many"}, "BN_WORKER_MAX_ACTIVITIES"),
    ({"BN_WORKER_HEARTBEAT_TIMEOUT_S": "0"}, "BN_WORKER_HEARTBEAT_TIMEOUT_S"),
])
def test_worker_config_fails_closed(env, needle):
    with pytest.raises(ConfigError) as e:
        load_worker_config(env.get, "test")
    assert needle in str(e.value)


def test_deployed_api_refuses_inprocess_dispatch_but_workers_ignore_it():
    env = {"BN_TEMPORAL_DISPATCH": "inprocess"}
    with pytest.raises(ConfigError):
        load_worker_config(env.get, "production")
    assert load_worker_config(env.get, "production", for_api=False).core_queue == "proto-core"


def test_guard_reports_queue_misconfiguration_names_only():
    v = wm.guard("media", {"BN_ENV": "test", "BN_TEMPORAL_MEDIA_QUEUE": "proto-core"})
    assert any("must differ" in x for x in v)
    assert wm.role_queue("media", {"BN_TEMPORAL_MEDIA_QUEUE": "proto-media-x"}) == "proto-media-x"


# ---- deterministic workflow ids ---------------------------------------------------------------------------------
def test_workflow_id_is_deterministic_tenant_scoped_and_hides_the_key():
    a = dsp.workflow_id_for("sandbox-content", "tenant-a", "key/with spaces")
    assert a == dsp.workflow_id_for("sandbox-content", "tenant-a", "key/with spaces")
    assert a != dsp.workflow_id_for("sandbox-content", "tenant-b", "key/with spaces")
    assert a != dsp.workflow_id_for("media-render", "tenant-a", "key/with spaces")
    assert a.startswith("sandbox-content-") and "key" not in a and " " not in a
    assert dsp.inprocess_queue_for(a).startswith("proto-") and dsp.inprocess_queue_for(a) == dsp.inprocess_queue_for(a)
    with pytest.raises(ValueError):
        dsp.workflow_id_for("bad kind", "t", "k")
    with pytest.raises(ValueError):
        dsp.workflow_id_for("k", "", "k")


# ---- registration guard -----------------------------------------------------------------------------------------
def _defs():
    from brain_nexus.workflows.content_task import ContentTaskWorkflow
    from brain_nexus.workflows.distributed import DistributedRenderWorkflow, core_accept_render, core_plan_render
    from brain_nexus.workflows.media_activities import media_render_clip
    from brain_nexus.workflows.media_worker import MediaProbeWorkflow, media_worker_capabilities

    return locals()


def test_core_worker_refuses_media_activities_and_workflows():
    d = _defs()
    v = wm.check_registration("core", *wm._names([d["DistributedRenderWorkflow"], d["MediaProbeWorkflow"]],
                                                 [d["core_plan_render"], d["media_render_clip"]]))
    assert any("must not register media activities: media_render_clip" in x for x in v)
    assert any("must not register media workflows: MediaProbeWorkflow" in x for x in v)
    with pytest.raises(wm.WorkerRefused):  # refused before any Temporal object is built
        wm._make_worker("core", None, None, [d["DistributedRenderWorkflow"]], [d["media_render_clip"]], {})


def test_media_worker_refuses_core_activities_and_workflows():
    d = _defs()
    v = wm.check_registration("media", *wm._names([d["ContentTaskWorkflow"], d["DistributedRenderWorkflow"]],
                                                  [d["core_plan_render"], d["media_render_clip"]]))
    assert any("must not register core activities: core_plan_render" in x for x in v)
    assert any("must not register core workflows: ContentTaskWorkflow, DistributedRenderWorkflow" in x for x in v)
    with pytest.raises(wm.WorkerRefused):
        wm._make_worker("media", None, None, [d["MediaProbeWorkflow"]], [d["core_accept_render"]], {})


def test_registration_guard_refuses_unlisted_names_and_accepts_the_real_sets():
    assert "not allowlisted" in wm.check_registration("media", [], ["delete_everything"])[0]
    d = _defs()
    assert wm.check_registration("media", *wm._names([d["MediaProbeWorkflow"]],
                                                     [d["media_worker_capabilities"], d["media_render_clip"]])) == []
    assert wm.check_registration("core", *wm._names([d["ContentTaskWorkflow"], d["DistributedRenderWorkflow"]],
                                                    [d["core_plan_render"], d["core_accept_render"]])) == []
    assert not (wm.ROLE_ACTIVITIES["core"] & wm.ROLE_ACTIVITIES["media"])


# ---- health / status ---------------------------------------------------------------------------------------------
def test_status_endpoint_and_file_track_the_worker_state(tmp_path):
    sf = tmp_path / "media.status.json"
    h = wm._Health("media", "proto-media", status_file=str(sf), limits={"max_concurrent_activities": 2})
    srv = wm._serve_health(h, "127.0.0.1", 0)
    try:
        port = srv.server_address[1]
        snap = json.loads(sf.read_text(encoding="utf-8"))
        assert snap["state"] == "starting" and snap["health_port"] == port and snap["pid"] == os.getpid()
        h.set_state("polling")
        r = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/status", timeout=3).read())
        assert r["state"] == "polling" and r["identity"].startswith(f"media:{os.getpid()}@")
        assert r["limits"] == {"max_concurrent_activities": 2} and r["publish"] == "BLOCKED"
        assert urllib.request.urlopen(f"http://127.0.0.1:{port}/readyz", timeout=3).status == 200
        h.set_state("draining")
        assert json.loads(sf.read_text(encoding="utf-8"))["state"] == "draining"
        with pytest.raises(urllib.error.HTTPError):  # no longer ready while draining
            urllib.request.urlopen(f"http://127.0.0.1:{port}/readyz", timeout=3)
    finally:
        srv.shutdown()


# ---- helpers: Temporal history, workers ----------------------------------------------------------------------------
async def _activity_runs(client, workflow_id: str) -> list[dict]:
    """[{activity, task_queue, identity, attempt}] from the workflow history (what actually ran, where)."""
    hist = await client.get_workflow_handle(workflow_id).fetch_history()
    sched: dict[int, dict] = {}
    out: list[dict] = []
    for ev in hist.events:
        if ev.HasField("activity_task_scheduled_event_attributes"):
            a = ev.activity_task_scheduled_event_attributes
            sched[ev.event_id] = {"activity": a.activity_type.name, "task_queue": a.task_queue.name}
        elif ev.HasField("activity_task_started_event_attributes"):
            a = ev.activity_task_started_event_attributes
            out.append({**sched[a.scheduled_event_id], "identity": a.identity, "attempt": a.attempt})
    return out


async def _executions(client, workflow_id: str) -> int:
    hist = await client.get_workflow_handle(workflow_id).fetch_history()
    return sum(1 for ev in hist.events if ev.HasField("workflow_execution_started_event_attributes"))


class CoreWorkerThread:
    """The real core worker factory (worker_main._build_workers('core')) on its own loop in a background thread."""

    def __init__(self):
        self.ready = threading.Event()
        self.error: BaseException | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop: asyncio.Event | None = None
        self.t = threading.Thread(target=self._main, name="core-worker", daemon=True)

    def _main(self) -> None:
        async def run():
            self._loop, self._stop = asyncio.get_running_loop(), asyncio.Event()
            client = await wm._connect(os.environ)
            with ThreadPoolExecutor(max_workers=4) as ex:
                workers = wm._build_workers("core", client, ex)
                async with wm._all(workers):
                    self.ready.set()
                    await self._stop.wait()
        try:
            asyncio.run(run())
        except BaseException as e:  # noqa: BLE001
            self.error = e
            self.ready.set()

    def __enter__(self):
        self.t.start()
        assert self.ready.wait(60) and self.error is None, self.error
        return self

    def __exit__(self, *exc):
        if self._loop and self._stop:
            self._loop.call_soon_threadsafe(self._stop.set)
        self.t.join(60)


def _media_env(queues: dict[str, str], scratch: Path, **extra: str) -> dict[str, str]:
    """A clean media-worker environment: no database, no audit key, no credential (the role guard would refuse)."""
    keep = ("PATH", "SYSTEMROOT", "SystemRoot", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "LOCALAPPDATA",
            "APPDATA", "COMPUTERNAME", "WINDIR")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update({"PYTHONPATH": str(BACKEND / "src"), "BN_ENV": "test", "BN_CONFIG_FILES": "0",
                "BN_PROVIDER_REAL_ENABLED": "0", "PYTHONUNBUFFERED": "1",
                "BN_TEMPORAL_TARGET": os.environ.get("BN_TEMPORAL_TARGET", "127.0.0.1:7233"),
                "BN_TEMPORAL_NAMESPACE": os.environ.get("BN_TEMPORAL_NAMESPACE", "brain-nexus-dev"),
                "BN_MEDIA_SCRATCH_DIR": str(scratch), **queues, **extra})
    return env


class MediaWorkerProcess:
    def __init__(self, queues: dict[str, str], scratch: Path, status: Path, **extra: str):
        self.status = status
        self.env = _media_env(queues, scratch, **extra)
        self.proc: subprocess.Popen | None = None
        self.log = status.with_suffix(".log")

    def start(self) -> MediaWorkerProcess:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        self.status.unlink(missing_ok=True)
        with self.log.open("ab") as log:  # a file, not a pipe: a chatty worker can never block on a full pipe
            self.proc = subprocess.Popen(  # noqa: S603 - fixed argv, our own module
                [sys.executable, "-m", "brain_nexus.workflows.worker_main", "run", "--role", "media",
                 "--health-port", "0", "--status-file", str(self.status)],
                cwd=str(BACKEND), env=self.env, stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise AssertionError(f"media worker exited {self.proc.returncode}: {self.output()}")
            st = self.state()
            if st and st["state"] == "polling":
                self._pid = st["pid"]
                return self
            time.sleep(0.2)
        raise AssertionError("media worker did not reach polling")

    def state(self) -> dict | None:
        try:
            return json.loads(self.status.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    @property
    def pid(self) -> int:
        """The worker's own pid (from its status file). On Windows a venv ``python.exe`` is a launcher that spawns the
        real interpreter, so ``Popen.pid`` is not the worker process."""
        return int(self._pid)

    def kill(self) -> None:  # hard crash: no graceful shutdown, no completion report
        os.kill(self.pid, signal.SIGKILL if hasattr(signal, "SIGKILL") else signal.SIGTERM)  # Windows: TerminateProcess
        self.proc.kill()
        self.proc.wait(30)

    def terminate_gracefully(self) -> bool:
        """SIGTERM (POSIX) / CTRL_BREAK_EVENT -> SIGBREAK (Windows). False if the host cannot deliver it."""
        try:
            if sys.platform == "win32":
                os.kill(self.proc.pid, signal.CTRL_BREAK_EVENT)
            else:
                self.proc.send_signal(signal.SIGTERM)
        except OSError:  # e.g. Windows test process without a console
            return False
        return True

    def output(self) -> str:
        try:
            return self.log.read_text(encoding="utf-8", errors="replace")[-2000:]
        except OSError:
            return ""

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            if getattr(self, "_pid", None):
                try:
                    os.kill(self._pid, signal.SIGKILL if hasattr(signal, "SIGKILL") else signal.SIGTERM)
                except OSError:
                    pass
            self.proc.kill()
            self.proc.wait(30)


@pytest.fixture
def queues(monkeypatch):
    q = {"BN_TEMPORAL_CORE_QUEUE": f"proto-core-a2-{uuid.uuid4().hex[:12]}",
         "BN_TEMPORAL_MEDIA_QUEUE": f"proto-media-a2-{uuid.uuid4().hex[:12]}"}
    for k, v in q.items():
        monkeypatch.setenv(k, v)
    return q


def _start_render_in_thread(**kw):
    from brain_nexus.workflows.distributed import start_distributed_render

    box: dict = {}

    def go():
        try:
            box["result"] = start_distributed_render(**kw)
        except BaseException as e:  # noqa: BLE001
            box["error"] = e

    t = threading.Thread(target=go, daemon=True)
    t.start()
    return t, box


def _wait_for(path: Path, timeout_s: float = 60) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            time.sleep(0.1)
    raise AssertionError(f"{path.name} did not appear")


def _ledger(scratch: Path, key: str) -> list[dict]:
    p = scratch / "renders.log"
    if not p.is_file():
        return []
    return [r for r in (json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x) if r["render_key"] == key]


# ---- I-2: API dispatch dedup policies (in-process worker) ------------------------------------------------------------
def test_duplicate_dispatches_attach_to_one_execution(db, settings, admin_engine):
    from brain_nexus.connectors.provider_gateway import ProviderGateway
    from brain_nexus.tests.conftest import B1, P_STD, T1
    from brain_nexus.workflows.activities import ContentActivities
    from brain_nexus.workflows.content_task import ContentTaskWorkflow
    from brain_nexus.workflows.types import ContentTaskInput, ContentTaskResult
    from brain_nexus.workflows.worker import build_worker, connect

    key = f"idem-{uuid.uuid4()}"
    wid = dsp.workflow_id_for("a2-test", T1, key)
    inp = ContentTaskInput(task_id=wid, tenant_id=T1, brand_id=B1, property_id=P_STD, actor_id="agent-A",
                           brief="Weekly explainer on index funds for beginners", idempotency_key=key)

    async def main():
        client = await connect()
        queue = f"proto-a2-{uuid.uuid4().hex[:12]}"
        acts = ContentActivities(ProviderGateway(db, settings))
        with ThreadPoolExecutor(max_workers=4) as ex:
            async with build_worker(client, queue, acts, ex):
                kw = dict(workflow_id=wid, task_queue=queue, result_type=ContentTaskResult, request_sha256="sha-1")
                r1, r2 = await asyncio.gather(dsp.dispatch(client, ContentTaskWorkflow.run, inp, **kw),
                                              dsp.dispatch(client, ContentTaskWorkflow.run, inp, **kw))
                run_id = (await client.get_workflow_handle(wid).describe()).run_id
                r3 = await dsp.dispatch(client, ContentTaskWorkflow.run, inp, **kw)  # after close: attach
                run_id_after = (await client.get_workflow_handle(wid).describe()).run_id
                with pytest.raises(dsp.DispatchConflict):  # same id, different request fingerprint
                    await dsp.dispatch(client, ContentTaskWorkflow.run, inp, **{**kw, "request_sha256": "sha-2"})
                return r1, r2, r3, run_id, run_id_after, await _executions(client, wid), await _activity_runs(client, wid)

    r1, r2, r3, run_id, run_id_after, n_exec, runs = asyncio.run(main())
    assert r1 == r2 == r3 and r1.status == "APPROVAL_PENDING"
    assert run_id == run_id_after and n_exec == 1
    assert [r["activity"] for r in runs] == ["reserve_spend", "generate_draft", "request_approval"]
    with admin_engine.connect() as c:  # exactly one spend reservation for the run
        n = c.execute(text("SELECT count(*) FROM spend_reservations WHERE idempotency_key = :k"),
                      {"k": f"{wid}:reserve_spend"}).scalar_one()
    assert n == 1


# ---- I-2: the API dispatches to the real core worker (queue mode) ------------------------------------------------------
def test_api_queue_mode_runs_on_core_worker_and_worker_outage_is_retryable(db, settings, admin_engine, monkeypatch,
                                                                          queues):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator
    from brain_nexus.tests.conftest import B1, P_STD, TOKEN_TABLE, TOKENS
    from brain_nexus.workflows.worker import connect

    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "queue")
    monkeypatch.setenv("BN_TEMPORAL_DISPATCH_TIMEOUT_S", "2")
    client = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TOKEN_TABLE)))
    h = {"Authorization": f"Bearer {TOKENS['publisher']}", "Idempotency-Key": f"idem-{uuid.uuid4()}"}
    body = {"brand_id": B1, "property_id": P_STD, "platform": "whatsapp", "channel_id": f"{B1}-whatsapp-1",
            "brief": "Weekly explainer on index funds for beginners", "format": "text"}

    # 1) no core worker polling: the API gives a retryable 503; the workflow stays open on the core queue
    r = client.post("/sandbox/v1/content-requests", headers=h, json=body)
    assert r.status_code == 503 and r.json()["error_code"] == "WORKFLOW_UNAVAILABLE" and r.json()["retryable"] is True

    # 2) core worker up; the retry with the same key attaches to the same run (no second execution/reservation)
    with CoreWorkerThread():
        r = client.post("/sandbox/v1/content-requests", headers=h, json=body)
        assert r.status_code == 202, r.text
        wid = r.json()["workflow_id"]
        # 3) replay is served by the idempotency store; a different body with the same key is a conflict
        assert client.post("/sandbox/v1/content-requests", headers=h, json=body).json()["workflow_id"] == wid
        r409 = client.post("/sandbox/v1/content-requests", headers=h, json={**body, "brief": "different brief"})
        assert r409.status_code == 409 and r409.json()["error_code"] == "IDEMPOTENCY_CONFLICT"

    async def inspect():
        c = await connect()
        return await _executions(c, wid), await _activity_runs(c, wid)

    n_exec, runs = asyncio.run(inspect())
    assert n_exec == 1
    assert {r["task_queue"] for r in runs} == {queues["BN_TEMPORAL_CORE_QUEUE"]}
    assert all(r["identity"].startswith(f"core:{os.getpid()}@") for r in runs)  # the core worker, not a throwaway
    with admin_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM spend_reservations WHERE idempotency_key = :k"),
                      {"k": f"{wid}:reserve_spend"}).scalar_one()
    assert n == 1


# ---- I-3 increment: local distributed topology (core worker here, media worker in its own OS process) ------------------
def test_workflow_crosses_core_and_media_queues_and_each_activity_runs_on_its_role(db, queues, tmp_path):
    from brain_nexus.tests.conftest import B1, T1
    from brain_nexus.workflows.distributed import render_key_for, start_distributed_render
    from brain_nexus.workflows.worker import connect

    scratch = tmp_path / "scratch"
    media = MediaWorkerProcess(queues, scratch, tmp_path / "media.status.json")
    key = f"idem-{uuid.uuid4()}"
    try:
        media.start()
        assert media.state()["queue"] == queues["BN_TEMPORAL_MEDIA_QUEUE"] and media.state()["pid"] == media.pid
        with CoreWorkerThread():
            res = start_distributed_render(T1, B1, key, "Index funds explained", "corr-a2-topology", timeout_s=120)
            again = start_distributed_render(T1, B1, key, "Index funds explained", "corr-a2-topology", timeout_s=60)
    finally:
        media.stop()
    assert res.ran_on == {"core_plan_render": "core", "media_render_clip": "media", "core_accept_render": "core"}
    assert res.plan_pid == res.accept_pid == os.getpid() and res.media.worker_pid == media.pid != os.getpid()
    assert res.synthetic is True and res.publish == "BLOCKED" and res.media.publish == "BLOCKED"
    assert again == res  # duplicate request attaches to the closed run: no second render
    if res.media.status == "RENDERER_UNAVAILABLE":
        pytest.skip("FFmpeg renderer unavailable on this host; queue routing above is still verified")
    assert res.status == "RENDERED_PENDING_REVIEW" and len(res.media.sha256) == 64 and res.media.bytes > 0
    assert res.media.width == 320 and res.media.height == 180 and res.media.video_codec == "h264"
    assert len(_ledger(scratch, render_key_for(T1, B1, key))) == 1

    async def inspect():
        c = await connect()
        return await _activity_runs(c, dsp.workflow_id_for("media-render", T1, f"{B1}:{key}"))

    runs = {r["activity"]: r for r in asyncio.run(inspect())}
    assert runs["media_render_clip"]["task_queue"] == queues["BN_TEMPORAL_MEDIA_QUEUE"]
    assert runs["media_render_clip"]["identity"].startswith(f"media:{media.pid}@")
    for a in ("core_plan_render", "core_accept_render"):
        assert runs[a]["task_queue"] == queues["BN_TEMPORAL_CORE_QUEUE"]
        assert runs[a]["identity"].startswith(f"core:{os.getpid()}@")


def test_media_worker_killed_mid_activity_resumes_on_restarted_worker_without_duplicate_render(db, queues, tmp_path,
                                                                                               monkeypatch):
    from brain_nexus.tests.conftest import B1, T1
    from brain_nexus.workflows.distributed import render_key_for
    from brain_nexus.workflows.worker import connect

    monkeypatch.setenv("BN_WORKER_HEARTBEAT_S", "0.5")
    monkeypatch.setenv("BN_WORKER_HEARTBEAT_TIMEOUT_S", "3")
    scratch = tmp_path / "scratch"
    key = f"idem-{uuid.uuid4()}"
    rkey = render_key_for(T1, B1, key)
    a = MediaWorkerProcess(queues, scratch, tmp_path / "a.status.json")
    b = MediaWorkerProcess(queues, scratch, tmp_path / "b.status.json")
    try:
        a.start()
        with CoreWorkerThread():
            # attempt 1 renders (durable output + ledger line), then keeps heartbeating "after the side effect"
            t, box = _start_render_in_thread(tenant_id=T1, brand_id=B1, idempotency_key=key, headline="Crash test",
                                             correlation_id="corr-a2-crash", inject={"hold_after_render_s": 120},
                                             timeout_s=180)
            holding = _wait_for(scratch / f"{rkey}.holding", 90)
            assert holding == {"pid": a.pid, "attempt": 1}
            a.kill()  # hard crash mid-activity: no completion is ever reported for attempt 1
            b.start()
            t.join(120)
    finally:
        a.stop()
        b.stop()
    assert "error" not in box, box.get("error")
    res = box["result"]
    if res.media.status == "RENDERER_UNAVAILABLE":
        pytest.skip("FFmpeg renderer unavailable on this host")
    assert res.media.attempt >= 2 and res.media.worker_pid == b.pid  # resumed via heartbeat timeout + retry
    assert res.media.reused is True  # the durable output of the killed attempt was reused...
    assert [r["pid"] for r in _ledger(scratch, rkey)] == [a.pid]  # ...so exactly one real render happened
    assert res.status == "RENDERED_PENDING_REVIEW"

    async def inspect():
        c = await connect()
        wid = dsp.workflow_id_for("media-render", T1, f"{B1}:{key}")
        return await _executions(c, wid), await _activity_runs(c, wid)

    n_exec, runs = asyncio.run(inspect())
    media_runs = [r for r in runs if r["activity"] == "media_render_clip"]
    assert n_exec == 1 and len(media_runs) == 1
    assert media_runs[0]["attempt"] >= 2 and media_runs[0]["identity"].startswith(f"media:{b.pid}@")


def test_graceful_shutdown_lets_the_in_flight_media_activity_finish(db, queues, tmp_path, monkeypatch):
    from brain_nexus.tests.conftest import B1, T1
    from brain_nexus.workflows.distributed import render_key_for

    monkeypatch.setenv("BN_WORKER_HEARTBEAT_S", "0.5")
    scratch = tmp_path / "scratch"
    key = f"idem-{uuid.uuid4()}"
    rkey = render_key_for(T1, B1, key)
    w = MediaWorkerProcess(queues, scratch, tmp_path / "w.status.json", BN_WORKER_GRACEFUL_SHUTDOWN_S="60")
    try:
        w.start()
        with CoreWorkerThread():
            t, box = _start_render_in_thread(tenant_id=T1, brand_id=B1, idempotency_key=key, headline="Drain test",
                                             correlation_id="corr-a2-drain", inject={"hold_after_render_s": 3},
                                             timeout_s=120)
            _wait_for(scratch / f"{rkey}.holding", 90)
            if not w.terminate_gracefully():
                pytest.skip("this host cannot deliver a console control event to the worker")
            seen_draining = False
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and w.proc.poll() is None:
                seen_draining |= (w.state() or {}).get("state") == "draining"
                time.sleep(0.1)
            rc = w.proc.wait(60)
            t.join(60)
    finally:
        w.stop()
    assert rc == 0, w.output()
    assert w.state()["state"] == "stopped" and seen_draining
    assert "error" not in box, box.get("error")
    res = box["result"]
    assert res.media.worker_pid == w.pid and res.media.attempt == 1  # finished during the drain, not retried
