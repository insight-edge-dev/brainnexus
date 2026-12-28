"""Mission 38 lane F: the automatic presenter pipeline inside a production run (DB-backed, disposable test DB).

A ``shorts`` (W09) or ``longform`` (W08) production run drives, with NO operator call:
approved knowledge -> Central Brain -> script (mock) -> structured validation -> financial claim checks -> presenter
gate (hash-checked chunks) -> consent -> cost reservation per segment -> one presenter job per chunk (mock) -> polling
-> asset retrieval -> timeline assembly -> render -> QC -> package -> the approval queue (AWAITING_APPROVAL).

Mock provider only: no socket leaves the host, no key is read, nothing is spent or published. The real path (HeyGen)
is requested by an ``ai_mode=real`` run and must stay refused by the gates (consent, cost/readiness, gateway).
"""

from __future__ import annotations

import json
import socket
import threading
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import production_b9c
from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
from brain_nexus.agents.central_brain import production_b9c_presenter as pp
from brain_nexus.media import video_jobs as vj
from brain_nexus.media.render import engine
from brain_nexus.media.render import presenter_orchestration as po
from brain_nexus.media.render import presenter_video as pv
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.test_home_b_activation import consent

needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")
BP, PP_ = "brand-m38-pres", "prop-m38-pres"
BX, PX = "brand-m38-other", "prop-m38-other"
RUNS = "/sandbox/v1/production/runs"
MEDIA = "/sandbox/v1/creative"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    real = socket.socket.connect

    def only_loopback(self, address, *a, **k):
        if isinstance(address, tuple) and address[0] in ("127.0.0.1", "localhost", "::1"):
            return real(self, address, *a, **k)
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", only_loopback)


@pytest.fixture(scope="module")
def env(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m38-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m38-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m38-cfg") / "absent.json"))
    mp.setenv("BN_PRESENTER_POLL_ATTEMPTS", "1")
    mp.setenv("BN_PRESENTER_POLL_BASE_S", "0")
    pr = inprocess.principals(T1, BP, PP_, "tm38")
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=BP, property_id=PP_)
    ox = inprocess.principals(T2, BX, PX, "tm38x")
    inprocess.seed_brand(settings, db, tenant_id=T2, brand_id=BX, property_id=PX)
    with inprocess.build_client(settings, db, {**pr.table, **ox.table}) as c:
        yield {"c": c, "pr": pr, "ox": ox, "admin": admin_engine, "db": db, "n": [0]}
    mp.undo()


def H(tok: str, key: str | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {tok}"}
    if key:
        h["Idempotency-Key"] = key
    return h


def start(env, pipeline: str, *, tag: str, **extra):
    env["n"][0] += 1
    body = {"brand_id": BP, "property_id": PP_, "pipeline": pipeline,
            "planned_date": (date.today() + timedelta(days=400 + 3 * env["n"][0])).isoformat(), **extra}
    r = env["c"].post(RUNS, json=body, headers=H(env["pr"].author.token, f"m38-{tag}"))
    assert r.status_code in (200, 202), r.text
    return r.json()


def advance(env, rid: str):
    r = env["c"].post(f"{RUNS}/{rid}/advance", json={}, headers=H(env["pr"].author.token))
    return r


def s14(view) -> dict:
    return {s["index"]: s for s in view["stages"]}[14]


def progress(env, rid: str) -> dict:
    r = env["c"].get(f"{RUNS}/{rid}/presenter-pipeline", headers=H(env["pr"].author.token))
    assert r.status_code == 200, r.text
    return r.json()


def q(env, sql: str, **p):
    with env["admin"].connect() as c:
        return c.execute(text(sql), p).scalar_one()


def run_jobs(env, rid: str) -> list[dict]:
    with env["admin"].connect() as c:
        rows = c.execute(text("SELECT job_id, idempotency_key, attempt, state, provider_id FROM video_jobs"
                              " WHERE brand_id=:b AND run_id=:r ORDER BY idempotency_key, attempt"),
                         {"b": BP, "r": f"prod-{rid[:8]}"}).mappings().all()
    return [dict(r) for r in rows]


def requests_for(env, rid: str) -> int:
    """Gateway rows (every attempt) of the billable keys this run uses: its own jobs plus jobs it REUSED (a chunk
    identical to another run's chunk is the same billable render)."""
    keys = {j["idempotency_key"].split(":r")[0] for j in run_jobs(env, rid)}
    r = env["c"].get(f"{RUNS}/{rid}/presenter-pipeline", headers=H(env["pr"].author.token))
    ids = [s["job_id"] for s in (r.json().get("segments") or []) if s.get("job_id")] if r.status_code == 200 else []
    if ids:
        with env["admin"].connect() as c:
            keys |= {k.split(":r")[0] for k in c.execute(text("SELECT idempotency_key FROM video_jobs WHERE"
                                                              " job_id = ANY(CAST(:j AS uuid[]))"),
                                                         {"j": ids}).scalars()}
    keys = sorted(keys)
    total = 0
    for k in keys:
        total += q(env, "SELECT count(*) FROM provider_requests WHERE idempotency_key = :k OR idempotency_key LIKE :p",
                   k=k, p=k + ":r%")
    return total


def non_mock(env) -> int:
    return q(env, "SELECT count(*) FROM provider_requests WHERE brand_id=:b AND (synthetic = false OR provider_id <> 'mock')",
             b=BP)


def gate_ready(view) -> bool:
    return (s14(view)["evidence"].get("presenter_segment") or {}).get("script_gate", {}).get("decision") == "READY"


def require_ready(view):
    if not gate_ready(view):
        pytest.skip(f"seeded script refused by its gate: {s14(view)['evidence']['presenter_segment']['script_gate']}")


# ---- pure units ----------------------------------------------------------------------------------------------------
def test_reservation_is_all_or_nothing_within_the_run_ceiling():
    st = pp.new_state(workflow_id="W08", provider_id="mock", avatar_id="mock-avatar", voice_id="mock-voice")
    w = [{"index": i, "attempt": 1, "bound_seconds": 60, "cost_bound_microcredits": 400, "billable_key": f"k{i}"}
         for i in range(3)]
    with pytest.raises(pp._Hold) as e:
        pp.reserve(st, w, provider_id="mock", ceiling=1000, spent_elsewhere=0)
    assert e.value.code == "PRESENTER_BUDGET_EXCEEDED" and st["reservations"] == []  # nothing reserved
    pp.reserve(st, w, provider_id="mock", ceiling=1200, spent_elsewhere=0)
    assert [r["status"] for r in st["reservations"]] == ["RESERVED"] * 3
    pp.reserve(st, w, provider_id="mock", ceiling=1200, spent_elsewhere=0)  # resume: never reserved twice
    assert len(st["reservations"]) == 3
    real = pp.new_state(workflow_id="W08", provider_id="heygen", avatar_id="a", voice_id="v")
    with pytest.raises(pp._Hold) as e:
        pp.reserve(real, [{**w[0], "cost_bound_microcredits": None}], provider_id="heygen", ceiling=10**9,
                   spent_elsewhere=0)
    assert e.value.code == "PRESENTER_COST_UNKNOWN"
    with pytest.raises(pp._Hold) as e:
        pp.reserve(real, [w[0]], provider_id="heygen", ceiling=None, spent_elsewhere=0)
    assert e.value.code == "PRESENTER_NO_RUN_CEILING"


def test_quality_checks_fail_closed():
    segs = [{"index": 0, "chunk_sha256": "a" * 64, "clip_sha256": "c" * 64, "duration_ms": 5000,
             "clip_duration_ms": 5000}]
    import hashlib

    sh = hashlib.sha256(json.dumps([[0, "a" * 64, "c" * 64]]).encode()).hexdigest()
    tl = {"synthetic": True, "manifest_sha256": "m" * 64, "segments_sha256": sh, "segments": segs,
          "checks": {"duration_ms": 5000, "duration_ok": True, "resolution_ok": True, "codec_ok": True,
                     "subtitles_in_sync": True, "frame": [360, 640], "fps": 10,
                     "loudness": {"within_target": True}}}
    state = {"chunks": [{"sha256": "a" * 64}], "segments": [{"index": 0, "clip_sha256": "c" * 64, "bound_seconds": 60}]}
    ok = pp.quality_checks(tl, state, "W09")
    assert all(v["ok"] for v in ok["checks"].values()), ok
    assert ok["warnings"] and "delivery profile" in ok["warnings"][0]  # mock 360x640 < 1080x1920: recorded
    assert not pp.quality_checks({**tl, "checks": {**tl["checks"], "loudness": {"within_target": None}}}, state,
                                 "W09")["checks"]["loudness"]["ok"]
    assert not pp.quality_checks(tl, {**state, "chunks": [{"sha256": "b" * 64}]}, "W09")["checks"]["provenance"]["ok"]
    assert not pp.quality_checks(tl, state, "W08")["checks"]["resolution"]["ok"]  # 9:16 frame for a 16:9 format
    real = {**tl, "synthetic": False}
    assert not pp.quality_checks(real, state, "W09")["checks"]["resolution"]["ok"]  # a real clip must meet the profile


# ---- end to end ----------------------------------------------------------------------------------------------------
@needs_ffmpeg
def test_shorts_run_reaches_the_approval_queue_with_a_presenter_video_and_resumes_without_requests(env):
    before_real = non_mock(env)
    v = start(env, "shorts", tag="shorts-e2e")
    require_ready(v)
    assert v["run_status"] == "AWAITING_APPROVAL", [(s["index"], s["status"], s["reason"][:200]) for s in v["stages"]]
    st14 = s14(v)
    assert st14["status"] == "PASS", st14["reason"]
    prog = progress(env, v["run_id"])
    assert prog["status"] == "READY_FOR_APPROVAL" and prog["workflow_id"] == "W09" and prog["provider_id"] == "mock"
    assert [s["key"] for s in prog["stages"]] == [k for k, _ in pp.SUBSTAGES]
    assert {s["key"]: s["status"] for s in prog["stages"]} == {
        **{k: "PASS" for k, _ in pp.SUBSTAGES}, "consent": "NOT_APPLICABLE"}
    assert len(prog["segments"]) == 1 and prog["segments"][0]["state"] == "COMPLETED"
    assert [r["status"] for r in prog["reservations"]] == ["CONSUMED"]
    pv_ = prog["provenance"]
    assert pv_["script_sha256"] == st14["evidence"]["presenter_segment"]["script_gate"]["script_sha256"]
    assert pv_["chunk_sha256"] == [c["sha256"] for c in st14["evidence"]["presenter_segment"]["validated_chunks"]]
    assert pv_["clip_sha256"][0] and pv_["timeline_video_sha256"] and pv_["timeline_manifest_sha256"]
    assert pv_["publish"] == "BLOCKED" and pv_["synthetic"] is True
    assert all(c["ok"] for c in prog["qc"]["checks"].values()), prog["qc"]
    items = {i["key"]: i for i in v["package"]["items"]}
    for k in ("presenter_video", "presenter_captions", "presenter_manifest", "presenter_qc"):
        assert items[k]["present"] and items[k]["ok"], items[k]
    assert v["package"]["presenter_provenance"]["timeline_video_sha256"] == pv_["timeline_video_sha256"]
    roles = {a["role"] for a in v["assets"]}
    assert {"presenter_timeline", "presenter_timeline_srt", "presenter_timeline_vtt",
            "presenter_timeline_manifest"} <= roles
    assert v["waiting_for"]["stage"] == "approval" and v["published"] is False
    assert requests_for(env, v["run_id"]) == 1 and non_mock(env) == before_real
    # simulated crash after the submissions but before stages 14-16 were recorded: resume -> 0 extra requests
    rid = v["run_id"]
    with env["admin"].begin() as c:
        res = c.execute(text("SELECT result FROM brain_executions WHERE execution_id=:e"), {"e": rid}).scalar_one()
        for s in res["stages"]:
            if s["index"] >= 14:
                s.update({"status": "PENDING", "reason": "", "finished_at": None})
        res["waiting_for"] = None
        res["run_status"] = "RUNNING"
        c.execute(text("UPDATE brain_executions SET result=CAST(:r AS jsonb) WHERE execution_id=:e"),
                  {"r": json.dumps(res), "e": rid})
    again = advance(env, rid)
    assert again.status_code == 200, again.text
    a = again.json()
    assert a["run_status"] == "AWAITING_APPROVAL" and s14(a)["status"] == "PASS"
    p2 = progress(env, rid)
    assert p2["provenance"]["timeline_video_sha256"] == pv_["timeline_video_sha256"]  # same deterministic timeline
    assert p2["passes"] == prog["passes"] + 1
    assert requests_for(env, rid) == 1  # resumed, never re-submitted
    # the M37 routes keep working as status / manual override (REUSED, no request)
    m = env["c"].post(f"{RUNS}/{rid}/presenter-video", headers=H(env["pr"].author.token), json={})
    assert m.status_code == 200 and [s["action"] for s in m.json()["segments"]] == ["REUSED"], m.text
    assert requests_for(env, rid) == 1
    assert q(env, "SELECT count(*) FROM publish_records WHERE brand_id=:b", b=BP) == 0


def _longform_env(monkeypatch):
    monkeypatch.setenv("BN_PRESENTER_MAX_CLIP_S", "30")
    monkeypatch.setenv("BN_PRESENTER_MAX_SEGMENTS", "8")


def _bad_claim_script(monkeypatch, text_: str):
    real = production_b9c.presenter_pipeline_b

    def wrapped(ctx, ev):
        ctx._payload = lambda: text_  # the presenter gate sees exactly this script
        return real(ctx, ev)

    monkeypatch.setattr(production_b9c, "presenter_pipeline_b", wrapped)


def good(tag: str) -> str:
    """A validated multi-chunk script; ``tag`` in every sentence makes every chunk a distinct billable render (the
    billable key is per chunk text, not per run, so an identical chunk in another run would be REUSED)."""
    return (f"Saving a little every month builds a habit ({tag}). A written plan helps you stay consistent over time. "
            f"Track your spending each week and write down what you learn ({tag}). Small steps repeated often are "
            f"easier to keep than big changes ({tag}). Review your plan at the end of each month and adjust it calmly "
            f"({tag}). "
            + FINANCE_DISCLAIMER)


@needs_ffmpeg
def test_longform_run_orders_multiple_segments_into_one_timeline(env, monkeypatch):
    _longform_env(monkeypatch)
    _bad_claim_script(monkeypatch, good("e2e"))  # a validated multi-chunk script (the gate still runs on it)
    v = start(env, "longform", tag="longform-e2e", topic="Monthly savings habits for beginners")
    assert gate_ready(v), s14(v)["evidence"]["presenter_segment"]["script_gate"]
    assert v["run_status"] == "AWAITING_APPROVAL" and s14(v)["status"] == "PASS", s14(v)["reason"]
    prog = progress(env, v["run_id"])
    n = len(prog["segments"])
    assert n >= 2 and prog["status"] == "READY_FOR_APPROVAL", prog
    assert [s["index"] for s in prog["segments"]] == list(range(n))
    assert prog["timeline"]["frame"] == [640, 360]
    assert requests_for(env, v["run_id"]) == n and non_mock(env) == 0


@needs_ffmpeg
def test_partial_failure_is_retried_with_a_new_attempt_key_then_recovers(env, monkeypatch):
    _longform_env(monkeypatch)
    _bad_claim_script(monkeypatch, good("partial"))
    real = pv._execute

    def fail_seg1_once(ctx, prep):
        res = real(ctx, prep)
        if prep.task_id.endswith("-presenter-1") and not prep.request.idempotency_key.endswith(":r2"):
            return {**res, "decision": "DENY", "reason": "PROVIDER_ERROR", "error_kind": "provider_error",
                    "charge": "NONE", "asset": None}  # a definite provider failure (documented: not charged)
        return res

    monkeypatch.setattr(pv, "_execute", fail_seg1_once)
    v = start(env, "longform", tag="longform-partial", topic="Weekly budgeting habits for beginners")
    assert v["run_status"] == "AWAITING_APPROVAL" and s14(v)["status"] == "PASS", s14(v)["reason"]
    prog = progress(env, v["run_id"])
    seg = {s["index"]: s for s in prog["segments"]}
    assert seg[1]["attempt"] == 2 and all(seg[i]["attempt"] == 1 for i in seg if i != 1)
    res1 = [r for r in prog["reservations"] if r["index"] == 1]
    assert [(r["attempt"], r["status"]) for r in res1] == [(1, "RELEASED"), (2, "CONSUMED")]
    assert requests_for(env, v["run_id"]) == len(seg) + 1  # only the failed segment got a second request


@needs_ffmpeg
def test_retry_exhaustion_holds_the_run_without_publication(env, monkeypatch):
    real = pv._execute

    def always_fail(ctx, prep):
        res = real(ctx, prep)
        return {**res, "decision": "DENY", "reason": "PROVIDER_ERROR", "error_kind": "provider_error",
                "charge": "NONE", "asset": None}

    monkeypatch.setattr(pv, "_execute", always_fail)
    v = start(env, "shorts", tag="shorts-exhaust", topic="Emergency fund basics for beginners")
    require_ready(v)
    st = s14(v)
    assert st["status"] == "HELD" and st["reason"].startswith("PRESENTER_RETRY_EXHAUSTED"), st["reason"]
    prog = progress(env, v["run_id"])
    assert prog["status"] == "HELD" and prog["segments"][0]["attempt"] == pp.MAX_ATTEMPTS
    assert requests_for(env, v["run_id"]) == pp.MAX_ATTEMPTS
    assert v["package"]["complete"] is False and "presenter_video" in v["package"]["missing"]
    assert {h["stage_key"] for h in v["activity"]["holds"]} >= {"video_composition"}
    assert q(env, "SELECT count(*) FROM publish_records WHERE brand_id=:b", b=BP) == 0


@needs_ffmpeg
def test_uncertain_segment_is_never_resubmitted_and_holds(env, monkeypatch):
    monkeypatch.setattr(pv, "mock_assets", lambda ctx, task, d: {"_uncertain": "RENDERER_UNAVAILABLE: test"})
    v = start(env, "shorts", tag="shorts-uncertain", topic="Debt payoff basics for beginners")
    require_ready(v)
    st = s14(v)
    assert st["status"] == "HELD" and st["reason"].startswith("PRESENTER_SEGMENT_UNCERTAIN"), st["reason"]
    assert requests_for(env, v["run_id"]) == 1
    assert progress(env, v["run_id"])["segments"][0]["state"] == "UNCERTAIN"


@needs_ffmpeg
def test_in_flight_segment_waits_is_reconciled_by_id_and_a_definite_failure_gets_a_new_attempt(env, monkeypatch):
    real = pv._execute

    def submitted_only(ctx, prep):
        res = real(ctx, prep)
        if prep.request.idempotency_key.endswith(":r2"):
            return res
        return {**res, "decision": "HOLD", "reason": "UNCERTAIN", "error_kind": "read_timeout", "asset": None,
                "video_id": "vid-m38-test"}  # accepted, not finished within the bounded wait

    monkeypatch.setattr(pv, "_execute", submitted_only)
    v = start(env, "shorts", tag="shorts-inflight", topic="Credit score basics for beginners")
    require_ready(v)
    rid = v["run_id"]
    assert s14(v)["status"] == "WAITING" and v["run_status"] == "RUNNING", s14(v)["reason"]
    assert s14(v)["reason"].startswith("PRESENTER_SEGMENTS_IN_FLIGHT")
    assert v["activity"]["phase"] == "running" and v["activity"]["required_action"] is None
    jobs = run_jobs(env, rid)
    assert [j["state"] for j in jobs] == ["SUBMITTED"]
    with env["admin"].begin() as c:  # the provider video id the (mock) provider reported
        c.execute(text("UPDATE video_jobs SET provider_video_id='vid-m38-test' WHERE job_id=:j"),
                  {"j": jobs[0]["job_id"]})
    reads: list[str] = []

    def reader(job):
        reads.append(job["provider_video_id"])
        return vj.Observation(status="processing" if len(reads) == 1 else "failed", error="provider_failed")

    monkeypatch.setitem(po.STATUS_READERS, "mock", reader)
    w = advance(env, rid).json()
    assert s14(w)["status"] == "WAITING" and reads == ["vid-m38-test"]  # read by id, still rendering
    assert requests_for(env, rid) == 1
    done = advance(env, rid).json()
    assert done["run_status"] == "AWAITING_APPROVAL" and s14(done)["status"] == "PASS", s14(done)["reason"]
    assert reads == ["vid-m38-test", "vid-m38-test"]
    assert [(j["attempt"], j["state"]) for j in run_jobs(env, rid)] == [(1, "FAILED"), (2, "COMPLETED")]
    assert requests_for(env, rid) == 2  # the in-flight attempt was never re-sent; one new attempt after the failure


@needs_ffmpeg
def test_crash_between_submission_and_record_is_reconciled_not_resubmitted(env, monkeypatch):
    real_transition = vj.VideoJobStore.transition
    crashed = []

    def crash_once(conn, job, to_state, **kw):
        if to_state == "COMPLETED" and not crashed:
            crashed.append(1)
            raise RuntimeError("simulated crash between the gateway call and the job record")
        return real_transition(conn, job, to_state, **kw)

    monkeypatch.setattr(vj.VideoJobStore, "transition", staticmethod(crash_once))
    v = start(env, "shorts", tag="shorts-crash", topic="Insurance basics for beginners")
    require_ready(v)
    rid = v["run_id"]
    assert crashed and s14(v)["status"] == "WAITING", s14(v)["reason"]
    jobs = run_jobs(env, rid)
    assert [j["state"] for j in jobs] == ["PREPARED"] and requests_for(env, rid) == 1
    # still inside the claim lease: never touched
    assert s14(advance(env, rid).json())["status"] == "WAITING" and requests_for(env, rid) == 1
    with env["admin"].begin() as c:
        c.execute(text("UPDATE video_jobs SET updated_at = now() - interval '2 hours' WHERE job_id=:j"),
                  {"j": jobs[0]["job_id"]})
    done = advance(env, rid).json()
    assert done["run_status"] == "AWAITING_APPROVAL" and s14(done)["status"] == "PASS", s14(done)["reason"]
    prog = progress(env, rid)
    assert prog["segments"][0]["state"] == "COMPLETED"
    assert requests_for(env, rid) == 1  # completed from the gateway ledger (replay by key), never re-submitted


@needs_ffmpeg
def test_concurrent_double_advance_submits_once(env, monkeypatch):
    calls = {"n": 0}
    real_submit = pp.ApiOps.submit

    def unavailable_first(self, body):
        calls["n"] += 1
        if calls["n"] == 1:
            return 503, {"error_code": "UNAVAILABLE", "message": "simulated outage before any send"}
        return real_submit(self, body)

    monkeypatch.setattr(pp.ApiOps, "submit", unavailable_first)
    v = start(env, "shorts", tag="shorts-concurrent", topic="Retirement saving basics for beginners")
    require_ready(v)
    rid = v["run_id"]
    assert s14(v)["status"] == "WAITING" and run_jobs(env, rid) == []
    # bypass the in-process run lock so both advances really race at the database claim
    monkeypatch.setattr(production_b9c.ProductionCoordinator, "_execute",
                        lambda self, p, row, req, adv: self._execute_locked(p, row, req, adv))
    out: list = []
    barrier = threading.Barrier(2)

    def go():
        barrier.wait()
        out.append(advance(env, rid))

    ts = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(timeout=600) for t in ts]
    assert len(out) == 2 and all(r.status_code == 200 for r in out), [r.text[:300] for r in out]
    assert len(run_jobs(env, rid)) == 1 and requests_for(env, rid) == 1  # exactly one submission
    final = advance(env, rid).json() if s14(env["c"].get(f"{RUNS}/{rid}", headers=H(env["pr"].author.token)).json()
                                           )["status"] == "WAITING" else None
    if final is not None:
        assert s14(final)["status"] in ("PASS", "WAITING")
    assert requests_for(env, rid) == 1


# ---- gates ---------------------------------------------------------------------------------------------------------
@needs_ffmpeg
def test_unsupported_financial_claim_holds_before_any_presenter_submission(env, monkeypatch):
    _bad_claim_script(monkeypatch, "This fund has guaranteed returns of 20% every year. Buy now and double your money.")
    v = start(env, "shorts", tag="shorts-claim", topic="Index fund basics for beginners")
    st = s14(v)
    assert st["status"] == "HELD" and st["reason"].startswith("PRESENTER_SCRIPT_REFUSED"), st["reason"]
    assert any(r.startswith("SCRIPT_BLOCKED") for r in st["evidence"]["presenter_segment"]["script_gate"]["reasons"])
    prog = progress(env, v["run_id"])
    assert prog["status"] == "HELD" and prog["code"] == "PRESENTER_SCRIPT_REFUSED"
    assert {s["key"]: s["status"] for s in prog["stages"]}["submission"] == "PENDING"
    assert run_jobs(env, v["run_id"]) == []  # nothing was submitted
    assert v["run_status"] == "AWAITING_APPROVAL" and v["package"]["complete"] is False


@pytest.fixture
def written(monkeypatch):
    """Mission 44: a real run stops at its script when no model may write it (test_b9c_production_runs). These tests are
    about the presenter's own gates behind it, so the run takes the seeded words here; nothing else is changed."""
    monkeypatch.setattr(production_b9c._Ctx, "_is_real", lambda self: False)


@needs_ffmpeg
def test_real_provider_without_consent_holds_before_any_submission(env, monkeypatch, written):
    monkeypatch.setattr(pv, "_consents", lambda: {})
    before = non_mock(env)
    v = start(env, "shorts", tag="shorts-real-noconsent", topic="Tax basics for beginners", ai_mode="real",
              max_microcredits=5000)
    require_ready(v)
    st = s14(v)
    assert st["status"] == "HELD" and st["reason"].startswith("PRESENTER_CONSENT_NOT_IN_FORCE"), st["reason"]
    prog = progress(env, v["run_id"])
    assert prog["provider_id"] == "heygen" and {s["key"]: s["status"] for s in prog["stages"]}["consent"] == "HELD"
    assert run_jobs(env, v["run_id"]) == [] and non_mock(env) == before


@needs_ffmpeg
def test_real_provider_with_consent_stays_refused_by_the_gates(env, monkeypatch, written):
    ok = consent(brands=(BP,), allowed_uses=("short_presenter",))
    monkeypatch.setattr(pv, "_consents", lambda: {ok.avatar_id: ok})
    before = non_mock(env)
    v = start(env, "shorts", tag="shorts-real-cost", topic="Mortgage basics for beginners", ai_mode="real",
              max_microcredits=5000)
    require_ready(v)
    st = s14(v)
    assert st["status"] == "HELD" and st["reason"].startswith("PRESENTER_COST_UNKNOWN"), st["reason"]
    assert run_jobs(env, v["run_id"]) == []
    # even with a (test) cost bound, the gateway refuses: paid execution OFF, no approvals, no GO
    monkeypatch.setattr(pv, "cost_bound", lambda *a, **k: {"cost_bound_microcredits": 100, "rate_source": "test",
                                                           "cost_note": "test bound"})
    v2 = start(env, "shorts", tag="shorts-real-gw", topic="Car loan basics for beginners", ai_mode="real",
               max_microcredits=5000)
    require_ready(v2)
    st2 = s14(v2)
    assert st2["status"] == "HELD" and st2["reason"].startswith(("PRESENTER_SUBMISSION_REFUSED",
                                                                 "PRESENTER_SUBMISSION_HELD")), st2["reason"]
    assert [j["state"] for j in run_jobs(env, v2["run_id"])] in (["REFUSED"], ["HELD"])
    assert non_mock(env) == before  # 0 non-mock provider_requests rows; the socket guard saw no network call
    with env["admin"].connect() as c:
        sent = c.execute(text("SELECT count(*) FROM provider_requests WHERE provider_id='heygen' AND brand_id=:b"),
                         {"b": BP}).scalar_one()
    assert sent == 0


# ---- isolation -----------------------------------------------------------------------------------------------------
@needs_ffmpeg
def test_run_and_segments_are_tenant_isolated(env):
    v = start(env, "shorts", tag="shorts-iso", topic="Savings goals basics for beginners")
    rid = v["run_id"]
    other = H(env["ox"].author.token)
    assert env["c"].get(f"{RUNS}/{rid}", headers=other).status_code == 404
    assert env["c"].get(f"{RUNS}/{rid}/presenter-pipeline", headers=other).status_code == 404
    assert env["c"].post(f"{RUNS}/{rid}/advance", headers=other, json={}).status_code == 404
    for j in run_jobs(env, rid):
        r = env["c"].get(f"{MEDIA}/video/presenter/jobs/{j['job_id']}?brand_id={BX}", headers=other)
        assert r.status_code == 200 and r.json()["job"] is None or r.status_code in (403, 404), r.text
        r = env["c"].get(f"{MEDIA}/video/presenter/jobs/{j['job_id']}?brand_id={BP}", headers=other)
        assert r.status_code in (403, 404), r.text
    assert progress(env, rid)["applicable"] is True


# ---- integration hooks (lanes C and I) -------------------------------------------------------------------------------
def test_a_held_model_task_holds_its_stage_instead_of_failing_it(env, monkeypatch):
    """Lane C hook: ``ModelTaskHeld`` (on_invalid="hold") raised by a stage task HOLDs the stage with its reason and
    attempt record; ``ModelTaskCancelled`` is recorded as cancelled. The run is never FAILED by it."""
    from brain_nexus.agents.central_brain import model_tasks as mt
    from brain_nexus.agents.central_brain.production_b9c_ai import StageAI

    real = StageAI.run

    def held(self, key, inp):
        if key == "evaluation":
            raise mt.ModelTaskHeld("INVALID_STRUCTURED_OUTPUT after 3 attempts", (), mt.UsageTotal(),
                                   task_kind="brain_evaluation")
        if key == "content_strategy":
            raise mt.ModelTaskCancelled("RUN_CANCELLED between attempts", (), mt.UsageTotal(),
                                        task_kind="brain_content_strategy")
        return real(self, key, inp)

    monkeypatch.setattr(StageAI, "run", held)
    v = start(env, "whatsapp", tag="wa-modelheld", topic="Budget tracking basics for beginners")
    st = {s["index"]: s for s in v["stages"]}
    assert st[15]["status"] == "HELD" and st[15]["reason"].startswith("MODEL_TASK_HELD: INVALID_STRUCTURED_OUTPUT")
    assert st[15]["evidence"]["model_task"]["task_kind"] == "brain_evaluation"
    assert st[4]["status"] == "HELD" and st[4]["reason"].startswith("MODEL_TASK_CANCELLED")
    assert st[4]["evidence"]["model_task"]["cancelled"] is True
    assert not [s for s in v["stages"] if s["status"] == "FAILED"], [(s["index"], s["reason"]) for s in v["stages"]]


@needs_ffmpeg
def test_revoked_presenter_consent_holds_the_presenter_before_any_submission(env, settings):
    """Lane I hook: a recorded presenter-consent revocation (active tombstone) for the avatar holds the pipeline
    before preparation and before every submission. Runs last in this module (the mock avatar stays revoked)."""
    from brain_nexus.memory import revocation
    from brain_nexus.tests.conftest import principal

    ed = principal(actor="m38-human-editor", roles=("brand_editor",), tenant=T1, brand=BP, prop=PP_, human=True)
    revocation.revoke_presenter_consent(env["db"], settings, ed, BP, "mock-avatar", "consent withdrawn (test)")
    v = start(env, "shorts", tag="shorts-revoked", topic="Investing glossary basics for beginners")
    require_ready(v)
    st = s14(v)
    assert st["status"] == "HELD" and st["reason"].startswith("PRESENTER_CONSENT_REVOKED"), st["reason"]
    assert run_jobs(env, v["run_id"]) == []
