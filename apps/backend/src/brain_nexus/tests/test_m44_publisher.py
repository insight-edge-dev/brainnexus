"""Mission 44: the publishing worker. A process may die or be doubled at any point and a job still makes at most one
video; everything that allows a publication is read again right before it is sent; no transaction is open while sending;
the worker is off by default, alone holds the vault key, and real publishing does not exist (mock transport only)."""

from __future__ import annotations

import asyncio
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import timedelta

import pytest
from sqlalchemy import text

from brain_nexus.config.settings import SettingsError, WorkerConfig, load_worker_config
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.core.owner_toggle_service import OwnerToggles
from brain_nexus.publishing.engine import dispatch, factory, receipts
from brain_nexus.publishing.engine.contracts import SendRefused
from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.youtube.config import CHUNK_QUANTUM, load_youtube_config
from brain_nexus.publishing.youtube.mock_transport import MockGoogleTransport
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m39_yt_api import CFG, H, P_STD, B, _account, _connect, _content, _submit, env  # noqa: F401
from brain_nexus.workflows import publication as pub
from brain_nexus.workflows import worker_main as wm

HUMAN = Principal("actor-yt-publisher", frozenset({"publisher"}), Scope(tenant_id=T1, brand_id=B, property_id=None),
                  human=True)
CHUNKS = 3
UPLOADS = "upload/youtube/v3/videos"


class Killed(BaseException):
    """Stands for the death of the process: no handler of the application catches it."""


def _worker(env, db, settings, transport=None):  # noqa: F811
    """The publishing services of another worker process (same database, same platform)."""
    return build_services(db, settings, config=load_youtube_config(CFG.get), transport=transport or env["mock"],
                          assets=env["assets"])


def _job(env, admin_engine, *, approval: bool = False, **kw):  # noqa: F811
    aid = _account(admin_engine, f"m44pub-{uuid.uuid4().hex[:10]}", approval=approval)
    assert _connect(env["client"], env["mock"], aid)[1].status_code == 200
    sha = env["assets"].add(os.urandom(CHUNK_QUANTUM * (CHUNKS - 1) + 77))
    if approval:
        kw["approval_id"] = _go(admin_engine, sha)
    r = _submit(env["client"], aid, sha=sha, **kw)
    assert r.status_code == 201, r.text
    return aid, sha, r.json()["job_id"], kw.get("approval_id")


def _go(admin_engine, sha: str) -> str:
    i = uuid.uuid4()
    with admin_engine.begin() as a:
        a.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id,"
            " approver_id, approver_role, approver_human, risk_class, level, decision, source, synthetic, expires_at)"
            " VALUES (:i, :t, :b, :p, 'asset', :h, 'author-x', 'human-approver-2', 'brand_approver', true, 'standard',"
            " 'L2_human', 'GO', 'SYNTHETIC', true, now() + interval '1 hour')"),
            {"i": i, "t": T1, "b": B, "p": P_STD, "h": sha})
    return str(i)


def _sql(admin_engine, q: str, **a):
    with admin_engine.begin() as c:
        r = c.execute(text(q), a)
        return r.all() if r.returns_rows else None


def _age(admin_engine, job_id: str) -> None:
    _sql(admin_engine, "UPDATE publication_jobs SET updated_at = now() - interval '16 minutes' WHERE job_id=:j", j=job_id)


def _events(admin_engine, job_id: str) -> list[str]:
    return [e for e, in _sql(admin_engine, "SELECT event FROM publication_job_events WHERE job_id=:j ORDER BY seq",
                             j=job_id)]


def _on_request(monkeypatch, mock, hook):
    """``hook(n, before)`` runs before (True) and after (False) the n-th chunk is handled by the platform."""
    real, n = mock.request, [0]

    def request(method, url, **kw):
        rng = (kw.get("headers") or {}).get("Content-Range", "")
        chunk = method == "PUT" and "/session/" in url and "*" not in rng
        n[0] += chunk
        if chunk:
            hook(n[0], True)
        out = real(method, url, **kw)
        if chunk:
            hook(n[0], False)
        return out

    monkeypatch.setattr(mock, "request", request)
    return real


def _kill_at(monkeypatch, env, s, step: str) -> None:  # noqa: F811
    e, gate, ad, mock = s.engine, s.engine.gate, s.youtube_adapter, env["mock"]

    def die(*_a, **_k):
        raise Killed(step)

    if step == "claimed":
        monkeypatch.setattr(gate, "publish", die)
    elif step == "reserved":
        monkeypatch.setattr(gate, "_send", die)
    elif step in ("session opened", "session stored", "video recorded"):
        save = ad._save_session

        def wrapped(ctx, **kw):
            hit = kw.get("state") == "COMPLETE" if step == "video recorded" else kw.get("uri") is not None
            if hit and step == "session opened":
                die()
            save(ctx, **kw)
            if hit:
                die()
        monkeypatch.setattr(ad, "_save_session", wrapped)
    elif step in ("first chunk lost", "first chunk stored", "last chunk not sent", "last chunk stored"):
        n = CHUNKS if step.startswith("last") else 1
        before = step in ("first chunk lost", "last chunk not sent")
        _on_request(monkeypatch, mock, lambda i, b: die() if (i, b) == (n, before) else None)
    elif step == "sent, gate result not recorded":
        send = gate._send
        monkeypatch.setattr(gate, "_send", lambda *a: (send(*a), die()))
    elif step == "job result not recorded":
        monkeypatch.setattr(e, "_settle", die)
    else:  # pragma: no cover
        raise AssertionError(step)


# step -> (what the lookup finds, uploads opened in total)
STEPS = {"claimed": ("FAILED_RETRYABLE", 1), "reserved": ("FAILED_RETRYABLE", 1),
         "session opened": ("FAILED_RETRYABLE", 2),  # the lost session never got a byte: it cannot become a video
         "session stored": ("FAILED_RETRYABLE", 1), "first chunk lost": ("FAILED_RETRYABLE", 1),
         "first chunk stored": ("FAILED_RETRYABLE", 1), "last chunk not sent": ("FAILED_RETRYABLE", 1),
         "last chunk stored": ("PUBLISHED", 1), "video recorded": ("PUBLISHED", 1),
         "sent, gate result not recorded": ("PUBLISHED", 1), "job result not recorded": ("PUBLISHED", 1)}


@pytest.mark.parametrize("step", list(STEPS))
def test_a_worker_killed_at_any_step_never_makes_a_second_video(env, db, settings, admin_engine, monkeypatch,  # noqa: F811
                                                                step):
    mock, found = env["mock"], STEPS[step][0]
    _, sha, job_id, _ = _job(env, admin_engine)
    videos, sessions = mock.inserted, len(mock.sessions)
    first = _worker(env, db, settings)
    with monkeypatch.context() as m:
        _kill_at(m, env, first, step)
        with pytest.raises(Killed):
            first.engine.execute(HUMAN, job_id)
    second = _worker(env, db, settings)
    assert second.engine.get(HUMAN, job_id)["state"] == "DELIVERING"
    for call in (second.engine.execute, second.engine.reconcile):  # not declared dead yet: nobody touches it
        with pytest.raises(EngineError) as e:
            call(HUMAN, job_id)
        assert e.value.code in ("DELIVERY_IN_PROGRESS", "NOT_RECONCILABLE")
    _age(admin_engine, job_id)
    assert receipts.look_up(second, limit=500).get(found, 0) >= 1
    job = second.engine.get(HUMAN, job_id)
    assert job["state"] == found, job
    if found == "FAILED_RETRYABLE":
        assert mock.inserted == videos  # the platform holds nothing yet
        job = second.engine.execute(HUMAN, job_id)
    assert job["state"] == "PUBLISHED" and mock.videos[job["platform_ref"]]["_sha256"] == sha
    assert (mock.inserted - videos, len(mock.sessions) - sessions) == (1, STEPS[step][1])
    assert second.engine.execute(HUMAN, job_id)["state"] == "PUBLISHED" and mock.inserted == videos + 1


def test_two_workers_at_once_send_once(env, db, settings, admin_engine, monkeypatch):  # noqa: F811
    mock = env["mock"]
    _, _, job_id, _ = _job(env, admin_engine)
    videos, sessions = mock.inserted, len(mock.sessions)
    _on_request(monkeypatch, mock, lambda n, before: time.sleep(0.15) if before else None)
    workers, out = [_worker(env, db, settings) for _ in range(2)], []
    barrier = threading.Barrier(4)

    def run(s, fn):
        barrier.wait()
        try:
            out.append(getattr(s.engine, fn)(HUMAN, job_id)["state"])
        except EngineError as e:
            out.append(e.code)

    ts = [threading.Thread(target=run, args=(s, fn)) for s in workers for fn in ("execute", "execute")]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    assert out.count("PUBLISHED") >= 1 and set(out) <= {"PUBLISHED", "DELIVERY_IN_PROGRESS"}, out
    assert (mock.inserted - videos, len(mock.sessions) - sessions) == (1, 1)
    assert _events(admin_engine, job_id).count("attempt_started") == 1


def test_a_worker_that_only_looked_dead_stops_and_changes_nothing(env, db, settings, admin_engine, monkeypatch):  # noqa: F811
    """The first worker lost its lock (cut off from the database for a while). A second one finishes the job."""
    mock = env["mock"]
    _, _, job_id, _ = _job(env, admin_engine)
    videos, sessions = mock.inserted, len(mock.sessions)
    first, second, done = _worker(env, db, settings), _worker(env, db, settings), []
    monkeypatch.setattr(second.engine, "_alone", lambda _j: nullcontext(True))

    def takeover(n, before):
        if n == 1 and not before and not done:
            done.append(1)
            _age(admin_engine, job_id)
            assert second.engine.reconcile(HUMAN, job_id)["state"] == "FAILED_RETRYABLE"
            done.append(second.engine.execute(HUMAN, job_id))

    _on_request(monkeypatch, mock, takeover)
    late = first.engine.execute(HUMAN, job_id)
    assert done[1]["state"] == late["state"] == "PUBLISHED" and late["platform_ref"] == done[1]["platform_ref"]
    assert (mock.inserted - videos, len(mock.sessions) - sessions) == (1, 1)
    assert "late_result" in _events(admin_engine, job_id)


# ---- everything is read again right before the send ---------------------------------------------------------------
@pytest.mark.parametrize("change, code", [
    ("approval expired", "APPROVAL_EXPIRED"), ("approval of another file", "ASSET_HASH_MISMATCH"),
    ("job changed", "JOB_CHANGED"), ("kill switch", "KILL_SWITCH"), ("owner toggle", "OWNER_TOGGLE_OFF"),
    ("account suspended", "ACCOUNT_SUSPENDED"), ("channel changed", "DESTINATION_CHANGED"),
    ("channel disconnected", "ACCOUNT_NEEDS_REAUTH"), ("platform closed", "PLATFORM_CLOSED"), ("platform closed for this client", "PLATFORM_CLOSED")])
def test_a_change_during_the_upload_stops_it_before_the_last_chunk(env, db, settings, admin_engine, monkeypatch,  # noqa: F811
                                                                   kill_switch, change, code):
    mock, s = env["mock"], _worker(env, db, settings)
    account, sha, job_id, approval = _job(env, admin_engine, approval=True)
    videos, sessions = mock.inserted, len(mock.sessions)
    undo = []

    def apply():
        if change == "approval expired":
            _sql(admin_engine, "UPDATE approvals SET expires_at = now() - interval '1 second' WHERE approval_id=:a",
                 a=approval)
            undo.append(("UPDATE approvals SET expires_at = now() + interval '1 hour' WHERE approval_id=:a",
                         {"a": approval}))
        elif change == "approval of another file":
            _sql(admin_engine, "UPDATE approvals SET asset_sha256=:h WHERE approval_id=:a", a=approval, h="f" * 64)
            undo.append(("UPDATE approvals SET asset_sha256=:h WHERE approval_id=:a", {"a": approval, "h": sha}))
        elif change == "job changed":
            _sql(admin_engine, "UPDATE publication_jobs SET asset_sha256=:h WHERE job_id=:j", j=job_id, h="e" * 64)
            undo.append(("UPDATE publication_jobs SET asset_sha256=:h WHERE job_id=:j", {"j": job_id, "h": sha}))
        elif change == "kill switch":
            cm = kill_switch("platform", "youtube")
            cm.__enter__()
            undo.append(cm)
        elif change == "owner toggle":
            _toggle(db, settings, "OFF")
            undo.append(lambda: _toggle(db, settings, "ON"))
        elif change.startswith("platform closed"):
            whose = T1 if "client" in change else None
            _switch(db, settings, whose, False)
            undo.append(lambda: _switch(db, settings, whose, True))
        elif change == "account suspended":
            _sql(admin_engine, "UPDATE social_accounts SET status='suspended' WHERE account_id=:a", a=account)
            undo.append(("UPDATE social_accounts SET status='draft' WHERE account_id=:a", {"a": account}))
        elif change == "channel changed":
            old = _sql(admin_engine, "SELECT youtube_channel_id FROM youtube_connections WHERE account_id=:a", a=account)
            _sql(admin_engine, "UPDATE youtube_connections SET youtube_channel_id=:c WHERE account_id=:a", a=account,
                 c="UC" + uuid.uuid4().hex[:22])
            undo.append(("UPDATE youtube_connections SET youtube_channel_id=:c WHERE account_id=:a",
                         {"a": account, "c": old[0][0]}))
        else:
            _sql(admin_engine, "UPDATE youtube_connections SET status='needs_reauth' WHERE account_id=:a", a=account)
            undo.append(("UPDATE youtube_connections SET status='connected' WHERE account_id=:a", {"a": account}))

    try:
        with monkeypatch.context() as m:
            _on_request(m, mock, lambda n, before: apply() if n == CHUNKS - 1 and not before else None)
            out = s.engine.execute(HUMAN, job_id)
        assert (out["state"], out["last_code"]) == ("HELD", code), out
        assert mock.inserted == videos and out["platform_ref"] is None
        rec = _sql(admin_engine, "SELECT decision, reason, delivery_ref FROM publish_records WHERE idempotency_key=:k",
                   k=f"pub:{job_id}:1")[0]
        assert rec[0] in ("HOLD", "DENY") and rec[1:] == (code, None)
    finally:
        for u in undo:
            if isinstance(u, tuple):
                _sql(admin_engine, u[0], **u[1])
            elif hasattr(u, "__exit__"):
                u.__exit__(None, None, None)
            else:
                u()
    done = s.engine.execute(HUMAN, job_id)  # the cause is gone: the same upload goes on, not a new one
    assert done["state"] == "PUBLISHED" and (mock.inserted - videos, len(mock.sessions) - sessions) == (1, 1)


def _toggle(db, settings, requested: str) -> None:
    admin = Principal("m44pub-owner", frozenset({"tenant_admin"}), Scope(tenant_id=T1, brand_id=None, property_id=None),
                      human=True)
    OwnerToggles(db, settings).set(admin, {"scope_kind": "platform", "scope_key": "youtube", "brand_id": B,
                                           "requested": requested, "reason": "owner decision (test)"},
                                   f"m44pub-{uuid.uuid4()}")


def _switch(db, settings, tenant: str | None, open_: bool) -> None:
    from brain_nexus.core.clients import operator_tenant
    from brain_nexus.publishing.platforms.switches import PlatformSwitches

    boss = Principal("m44pub-super-admin", frozenset({"platform_admin"}), Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None),
                     human=True)
    sw = PlatformSwitches(db, settings)
    now = next(x for x in sw.read(boss, tenant)["items"] if x["platform"] == "youtube")["client" if tenant else "installation"]
    sw.set(boss, "youtube", tenant_id=tenant, open_=open_, reason="a decision in a test", expected_version=now["version"])


def test_no_transaction_is_open_while_sending(env, db, settings, admin_engine, monkeypatch):  # noqa: F811
    s, seen = _worker(env, db, settings), []
    _, _, job_id, _ = _job(env, admin_engine)

    def look(_n, before):
        if before:
            seen.append(_sql(admin_engine, "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                                           " AND pid <> pg_backend_pid() AND xact_start IS NOT NULL"
                                           " AND backend_type = 'client backend'")[0][0])
    _on_request(monkeypatch, env["mock"], look)
    assert s.engine.execute(HUMAN, job_id)["state"] == "PUBLISHED"
    assert seen == [0] * CHUNKS


def test_a_token_of_another_channel_is_never_used_to_upload(env, db, settings, admin_engine, monkeypatch):  # noqa: F811
    mock, s = env["mock"], _worker(env, db, settings)
    _, _, job_id, _ = _job(env, admin_engine)
    sessions = len(mock.sessions)
    monkeypatch.setattr(s.youtube.api().__class__, "my_channels", lambda self, t: [{"id": "UC-someone-else"}])
    out = s.engine.execute(HUMAN, job_id)
    assert (out["state"], out["last_code"]) == ("HELD", "ACCOUNT_CHANNEL_MISMATCH") and len(mock.sessions) == sessions


def test_an_unknown_outcome_is_never_uploaded_again(env, db, settings, admin_engine, monkeypatch):  # noqa: F811
    """The last chunk left, the answer was lost and the platform no longer knows the session: only a person decides."""
    mock, s = env["mock"], _worker(env, db, settings)
    _, _, job_id, _ = _job(env, admin_engine)
    videos = mock.inserted
    monkeypatch.setattr(mock, "fail_final_response", 1)
    monkeypatch.setattr(mock, "fail_status_queries", 1)
    assert s.engine.execute(HUMAN, job_id)["state"] == "RECONCILE_REQUIRED"
    monkeypatch.setattr(mock, "expire_sessions", True)
    out = s.engine.reconcile(HUMAN, job_id)
    assert out["state"] == "RECONCILE_REQUIRED" and "SESSION_EXPIRED" in out["last_code"]
    with pytest.raises(EngineError) as e:
        s.engine.execute(HUMAN, job_id)
    assert e.value.code == "RECONCILIATION_REQUIRED" and mock.inserted == videos + 1
    # not asked again at once, and not forever
    assert job_id not in _due(db) and job_id in _due(db, retry=0) and job_id not in _due(db, retry=0, tries=1)


def _due(db, *, retry: int = 900, tries: int = 24) -> set[str]:
    with db.engine.begin() as c:
        rows = c.execute(text("SELECT * FROM publication_jobs_to_look_up(900, :r, :t, 500)"), {"r": retry, "t": tries}
                         ).mappings().all()
        assert c.execute(text("SELECT count(*) FROM publication_jobs")).scalar() == 0  # no client set: RLS as before
    assert all(set(r) == {"tenant_id", "brand_id", "job_id"} for r in rows)
    return {str(r["job_id"]) for r in rows}


# ---- the worker ------------------------------------------------------------------------------------------------------
ON = {"BN_ENV": "dev", "BN_PUBLISHER_WORKER_ENABLED": "1", "BN_YOUTUBE_TOKEN_KEY": "0" * 64,
      "GOOGLE_CLIENT_SECRET": "x", "BN_PROTO_APP_PASSWORD": "x", "BN_PROTO_AUDIT_HMAC_KEY": "x"}


def test_the_worker_is_off_by_default_and_alone_holds_the_vault_key():
    assert wm.guard("publisher", ON) == []
    assert any("off by default" in v for v in wm.guard("publisher", {**ON, "BN_PUBLISHER_WORKER_ENABLED": ""}))
    assert any("needs BN_YOUTUBE_TOKEN_KEY" in v for v in wm.guard("publisher", {**ON, "BN_YOUTUBE_TOKEN_KEY": ""}))
    for role in ("core", "media"):
        v = wm.guard(role, {"BN_ENV": "dev", "BN_YOUTUBE_TOKEN_KEY": "0" * 64})
        assert any("not allowed in a worker: BN_YOUTUBE_TOKEN_KEY" in x for x in v), v
    for k in ("OPENAI_API_KEY", "WHATSAPP_ACCESS_TOKEN", "POSTGRES_PASSWORD", "ELEVENLABS_API_KEY"):
        assert any(k in v for v in wm.guard("publisher", {**ON, k: "x"})), k
    assert not load_worker_config({}.get).publisher_enabled
    with pytest.raises(SettingsError):
        load_worker_config({"BN_TEMPORAL_PUBLISHER_QUEUE": "proto-core"}.get)


@pytest.mark.parametrize("flag", ["BN_LIVE_PUBLISHING", "BN_PROVIDER_REAL_ENABLED", "BN_YOUTUBE_REAL_TRANSPORT"])
def test_the_worker_refuses_every_real_publishing_setting(flag):
    assert any(flag in v for v in wm.guard("publisher", {**ON, flag: "1"}))


def test_publications_are_registered_on_the_publisher_only():
    acts = wm.ROLE_ACTIVITIES
    assert acts["publisher"] == {"publication_attempt", "publication_reconcile"}
    assert not acts["publisher"] & (acts["core"] | acts["media"])
    v = wm.check_registration("core", ["PublicationWorkflow"], ["publication_attempt"])
    assert any("must not register publisher activities: publication_attempt" in x for x in v)
    assert any("must not register publisher workflows: PublicationWorkflow" in x for x in v)
    assert wm.check_registration("publisher", [], ["cb_execute_step"]) != []


def test_real_publishing_is_impossible_with_every_switch_on(env, db, settings, admin_engine, monkeypatch):  # noqa: F811
    """Negative proof: all flags on, a transport that is not a mock, and still not one request."""
    for k in ("BN_LIVE_PUBLISHING", "BN_PROVIDER_REAL_ENABLED", "BN_YOUTUBE_REAL_TRANSPORT", "BN_PUBLISHER_WORKER_ENABLED", "BN_YOUTUBE_PUBLISH_ENABLED",
              "BN_YOUTUBE_CONNECT_ENABLED", "BN_MANUAL_RELEASE_ENABLED"):  # Mission 47: with the switches for uploads by the application
        monkeypatch.setenv(k, "1")
    calls: list[str] = []

    class Real:
        name, synthetic = "google", False

        def request(self, method, url, **kw):
            calls.append(url)
            raise AssertionError("a real request")

    _, _, job_id, _ = _job(env, admin_engine)
    s = _worker(env, db, settings, transport=Real())
    out = s.engine.execute(HUMAN, job_id)
    assert out["state"] in ("FAILED_TERMINAL", "DENIED", "HELD") and out["platform_ref"] is None and calls == []
    # the check before every request refuses it as well, whatever an adapter does
    job = {**out, "tenant_id": T1, "destination_ref": None}
    with pytest.raises(SendRefused) as e:
        s.engine._guard(HUMAN, HUMAN, job, s.youtube_adapter, None, 1)()
    assert (e.value.decision, e.value.code) == ("DENY", "REAL_SEND_REQUIRES_LIVE_GATE") and calls == []
    live = _sql(admin_engine, "SELECT count(*) FROM publication_jobs WHERE live_enabled")[0][0]
    assert live == 0


def test_a_start_in_queue_mode_needs_the_worker_switched_on(env, admin_engine):  # noqa: F811
    _, _, job_id, _ = _job(env, admin_engine, approval=True)
    with pytest.raises(EngineError) as e:
        dispatch.start_publication(env["services"], HUMAN, job_id, worker_config=WorkerConfig(dispatch="queue"))
    assert e.value.code == "PUBLISHER_WORKER_DISABLED"
    assert env["services"].engine.get(HUMAN, job_id)["state"] == "PENDING"


def test_a_publication_runs_on_the_publisher_queue_in_another_process(env, db, settings, admin_engine, monkeypatch):  # noqa: F811
    """The real worker factory, with a platform mock of its own as in a separate process."""
    own = MockGoogleTransport()
    monkeypatch.setattr(factory, "build_services", lambda *_a, **_k: _worker(env, db, settings, transport=own))
    queue = f"proto-pub-{uuid.uuid4().hex[:10]}"
    wenv = {**os.environ, "BN_TEMPORAL_PUBLISHER_QUEUE": queue}
    _, sha, job_id, _ = _job(env, admin_engine, approval=True)
    cfg = WorkerConfig(dispatch="queue", publisher_queue=queue, publisher_enabled=True)

    async def run():
        client = await wm._connect(os.environ)
        with ThreadPoolExecutor(max_workers=2) as ex:
            async with wm._all(wm._build_workers("publisher", client, ex, wenv)):
                out = await asyncio.to_thread(dispatch.start_publication, env["services"], HUMAN, job_id,
                                              worker_config=cfg)
                res = await asyncio.wait_for(client.get_workflow_handle(out["workflow_id"]).result(), 60)
        return out, res

    out, res = asyncio.run(run())
    assert (out["status"], out["task_queue"]) == ("STARTED", queue) and res["state"] == "PUBLISHED", res
    assert [v["_sha256"] for v in own.videos.values()] == [sha]


def test_a_lost_worker_is_followed_by_a_lookup_not_by_a_second_upload():
    from temporalio import activity
    from temporalio.worker import Worker

    calls: list[str] = []

    @activity.defn(name="publication_attempt")
    def attempt(step: pub.PublicationStep) -> pub.PublicationStepResult:
        calls.append("attempt")
        raise RuntimeError("the process went away")

    @activity.defn(name="publication_reconcile")
    def reconcile(step: pub.PublicationStep) -> pub.PublicationStepResult:
        calls.append("reconcile")
        return pub.PublicationStepResult("PUBLISHED", None, None, "vid")

    async def run():
        client, q = await wm._connect(os.environ), f"proto-pub-{uuid.uuid4().hex[:10]}"
        with ThreadPoolExecutor(max_workers=2) as ex:
            async with Worker(client, task_queue=q, workflows=[pub.PublicationWorkflow],
                              activities=[attempt, reconcile], activity_executor=ex):
                return await client.execute_workflow(
                    pub.PublicationWorkflow.run, pub.PublicationInput(T1, B, str(uuid.uuid4()), stale_wait_s=1),
                    id=q, task_queue=q, execution_timeout=timedelta(seconds=60))

    out = asyncio.run(run())
    assert calls == ["attempt", "reconcile"] and out["state"] == "PUBLISHED"
    assert out["history"][0] == {"step": "attempt", "state": "DELIVERING", "code": "WORKER_LOST"}
