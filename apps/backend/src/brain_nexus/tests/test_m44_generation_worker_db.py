"""Mission 44 (operator OP-11; PROPOSED ADR-0073): real orders on the generation worker, from a person's request to the
finished piece. Throwaway database and Temporal, fake adapters in this process: no key, no provider, no spend."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import production_b9c_handover as HO
from brain_nexus.connectors import development_mode as dev
from brain_nexus.connectors.provider_types import ChargeStatus, ErrorKind, ProviderError
from brain_nexus.media import video_tasks as vt
from brain_nexus.media import voice_tasks as vo
from brain_nexus.media.creative import render as R
from brain_nexus.media.render import engine
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m38_e2e_three_clients import _wait
from brain_nexus.tests.test_m41_lc_0044_migration import drop_creative_rows
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    AVATAR, NVOICE, PVOICE, _no_network, calls, fakes, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_real_benchmark_db import owner_allows, playable
from brain_nexus.workflows import generation as G
from brain_nexus.workflows import worker_main as wm

RUNS = "/sandbox/v1/production/runs"
DAY = iter(range(40, 200, 3))
needs_renderer = pytest.mark.skipif(not R.available() or engine.ffmpeg_path() is None,
                                    reason="Chromium or FFmpeg is not installed")
KEYS = {"OPENAI_API_KEY": "x", "ELEVENLABS_API_KEY": "x", "HEYGEN_API_KEY": "x"}
GOOD = {"BN_ENV": "dev", "BN_GENERATION_WORKER_ENABLED": "1", "BN_PROVIDER_REAL_ENABLED": "1", **KEYS}


# ---- who may hold what -----------------------------------------------------------------------------------------------
def test_only_the_generation_worker_may_hold_provider_keys():
    assert wm.guard("generation", GOOD) == []
    for role in ("core", "media", "publisher"):
        said = " ".join(wm.guard(role, GOOD))
        assert "BN_PROVIDER_REAL_ENABLED must be 0" in said and "OPENAI_API_KEY" in said
    for change, word in (({"BN_GENERATION_WORKER_ENABLED": ""}, "off by default"), ({"BN_ENV": ""}, "BN_ENV=dev"),
                         ({"BN_ENV": "staging"}, "BN_ENV=dev"), ({"BN_ENV": "production"}, "BN_ENV=dev"),
                         ({"BN_ENV": "test"}, "BN_ENV=dev"), ({"BN_PROVIDER_REAL_ENABLED": "0"}, "BN_PROVIDER_REAL_ENABLED=1"),
                         (dict.fromkeys(KEYS, ""), "at least one of"), ({"BN_LIVE_PUBLISHING": "1"}, "BN_LIVE_PUBLISHING"),
                         ({"BN_YOUTUBE_TOKEN_KEY": "x"}, "BN_YOUTUBE_TOKEN_KEY"),
                         ({"META_APP_SECRET": "x"}, "META_APP_SECRET"),
                         ({"POSTGRES_PASSWORD": "x"}, "POSTGRES_PASSWORD"), ({"CLOUDINARY_API_SECRET": "x"}, "CLOUDINARY")):
        assert word in " ".join(wm.guard("generation", {**GOOD, **change})), change
    assert wm.guard("generation", {**GOOD, "BN_MEDIA_STORE_BACKEND": "cloudinary", "CLOUDINARY_API_SECRET": "x"}) == []
    assert wm.role_queue("generation", {}) == "proto-generation"
    assert "must differ" in " ".join(wm.guard("core", {"BN_TEMPORAL_GENERATION_QUEUE": "proto-core"}))
    assert wm.check_registration("core", [G.WORKFLOW_NAME], [G.ACTIVITY_NAME])
    assert wm.check_registration("generation", ["AutomationRunWorkflow"], ["production_execute_run"])
    assert wm.check_registration("generation", [G.WORKFLOW_NAME], [G.ACTIVITY_NAME]) == []


def test_it_takes_only_the_named_settings_from_the_env_file(tmp_path):
    (tmp_path / ".env").write_text("OPENAI_API_KEY=file\nHEYGEN_API_KEY=file\nELEVENLABS_VOICE_ID_EN=v1\n"
                                   "BN_YOUTUBE_TOKEN_KEY=vault\nGOOGLE_CLIENT_SECRET=g\nCLOUDINARY_API_SECRET=c\n",
                                   encoding="utf-8")
    env = {"BN_ENV": "dev", "BN_GENERATION_WORKER_ENABLED": "1", "OPENAI_API_KEY": "shell"}
    assert wm.load_generation_settings(env, tmp_path) == ["HEYGEN_API_KEY", "ELEVENLABS_VOICE_ID_EN"]
    assert env["OPENAI_API_KEY"] == "shell"
    assert not {"BN_YOUTUBE_TOKEN_KEY", "GOOGLE_CLIENT_SECRET", "CLOUDINARY_API_SECRET"} & set(env)
    for off in ({"BN_ENV": "dev"}, {"BN_ENV": "staging", "BN_GENERATION_WORKER_ENABLED": "1"}):
        assert wm.load_generation_settings(off, tmp_path) == [] and "HEYGEN_API_KEY" not in off
    env = {"BN_ENV": "dev", "BN_GENERATION_WORKER_ENABLED": "1", "BN_MEDIA_STORE_BACKEND": "cloudinary"}
    assert "CLOUDINARY_API_SECRET" in wm.load_generation_settings(env, tmp_path)


# ---- a run -----------------------------------------------------------------------------------------------------------
class GenerationWorker:
    """``worker_main._build_workers("generation")`` as ``worker_main run --role generation`` builds it, on its own loop."""

    def __init__(self):
        self.ready, self.error, self.loop, self.stop = threading.Event(), None, None, None
        self.t = threading.Thread(target=self._main, name="m44-generation", daemon=True)

    def _main(self) -> None:
        async def run():
            self.loop, self.stop = asyncio.get_running_loop(), asyncio.Event()
            client = await wm._connect(os.environ)
            with ThreadPoolExecutor(max_workers=4) as ex:
                async with wm._all(wm._build_workers("generation", client, ex)):
                    self.ready.set()
                    await self.stop.wait()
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
        if self.loop and self.stop:
            self.loop.call_soon_threadsafe(self.stop.set)
        self.t.join(120)


@pytest.fixture
def client(db, settings, admin_engine, scope, monkeypatch, tmp_path):  # noqa: F811
    """A brand with approved knowledge, consents and (unless ``allowed=False``) the owner's development authorization."""
    from brain_nexus.config import settings as cfg
    from brain_nexus.connectors import provider_setup
    from brain_nexus.media.render import presenter_video as pv

    monkeypatch.setattr(cfg, "load_settings", lambda *_a, **_k: settings)  # the worker's own service: the test database

    made: list[str] = []

    def make(tag: str, *, allowed=True, human=True, **scripts):
        tn, b = scope(tag)
        made.append(tn)
        tagq = secrets.token_hex(3)
        for k, v in {"BN_ENV": "dev", "BN_PRODUCTION_DESIGN": "engine", "BN_GENERATION_WORKER_ENABLED": "1",
                     "BN_AUTOMATION_TEMPORAL_SYNC": "1", "BN_TEMPORAL_GENERATION_QUEUE": f"proto-gen-{tagq}",
                     "BN_TEMPORAL_CORE_QUEUE": f"proto-core-{tagq}", "BN_MEDIA_STORE_DIR": str(tmp_path / "store"),
                     "BN_MEDIA_SCRATCH_DIR": str(tmp_path / "s"), "BN_PRODUCTION_RUNS_DIR": str(tmp_path / "runs"),
                     "BN_PROVIDER_PIPELINES": str(tmp_path / "pipelines.json")}.items():
            monkeypatch.setenv(k, v)
        (tmp_path / "pipelines.json").write_text(json.dumps({"brands": {b: {
            "text": "openai", "narration": "elevenlabs", "presenter": "heygen",
            "voices": {"en": NVOICE, "hi": NVOICE}}}}), encoding="utf-8")
        drop_m44_rows(admin_engine)
        if allowed:
            owner_allows(db, settings, admin_engine, tn)
        ad = fakes(**scripts)
        playable(ad, tmp_path)
        gw = live_gw(db, settings, ad)
        monkeypatch.setattr(provider_setup, "configure_gateway", lambda _g, **_k: gw)
        exp = date.today() + timedelta(days=30)
        monkeypatch.setattr(vo, "load_consents_safe", lambda *_a: {NVOICE: vo.VoiceConsent(
            voice_id=NVOICE, consent_ref="consent:m44-voice", subject="provider_library", recorded_by="Olga Owner",
            brands=(b,), languages=("en", "hi"), expires_on=exp,
            allowed_uses=("narration", "short_narration", "presenter_audio"))})
        monkeypatch.setattr(pv, "load_consents_safe", lambda *_a: {AVATAR: vt.AvatarConsent(
            avatar_id=AVATAR, consent_ref="consent:m44-avatar", subject="stock", recorded_by="Olga Owner", brands=(b,),
            voice_ids=(PVOICE,), expires_on=exp, allowed_uses=("short_presenter", "presenter_segment"))})
        prop, tok = f"prop-{tagq}", secrets.token_urlsafe(32)
        inprocess.seed_brand(settings, db, tenant_id=tn, brand_id=b, property_id=prop)
        c = inprocess.build_client(settings, db, {tok: {
            "actor_id": people(tn)["op_id"], "roles": ["publisher", "brand_editor"], "tenant_id": tn, "brand_id": b,
            "property_id": prop, "human": human}})
        head = {"Authorization": f"Bearer {tok}"}

        def start(pipeline="static", **kw):
            r = c.post(RUNS, headers={**head, "Idempotency-Key": uuid.uuid4().hex}, json={
                "brand_id": b, "property_id": prop, "pipeline": pipeline, "ai_mode": "real", "max_microcredits": 3_000_000,
                "topic": "Risk management basics for forex beginners",
                "planned_date": (date.today() + timedelta(days=next(DAY))).isoformat(), **kw})
            assert r.status_code == 202, r.text
            return r.json()

        def get(rid):
            r = c.get(f"{RUNS}/{rid}", headers=head)
            assert r.status_code == 200, r.text
            return r.json()

        return SimpleNamespace(tn=tn, b=b, ad=ad, start=start, get=get, app=c.app, svc=c.app.state.sandbox,
                               work=lambda rid, generation=True: HO.execute(c.app.state.sandbox, c.app, tn, b, rid,
                                                                            generation=generation))
    yield make
    drop_m44_rows(admin_engine)
    drop_creative_rows(admin_engine, made)


def stage(v, n):
    return next(s for s in v["stages"] if s["index"] == n)


def real_media(v):
    s = stage(v, 14)
    assert (s["evidence"].get("design") or {}).get("real_media"), (s["status"], s["reason"], s["evidence"])
    return s["evidence"]["design"]["real_media"]


def allow(db, settings, admin_engine, tn):
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM internal_test_clients WHERE tenant_id=:t"), {"t": tn})
    owner_allows(db, settings, admin_engine, tn)


@needs_renderer
def test_a_persons_request_becomes_a_finished_piece_on_the_worker(client, admin_engine, monkeypatch):
    x = client("dur")
    v = x.start("shorts")
    assert (v["status"], v["run_status"]) == ("PLANNED", "QUEUED") and not any(calls(x.ad).values())
    with GenerationWorker():
        done = _wait(lambda: (y := x.get(v["run_id"]))["run_status"] not in ("QUEUED", "RUNNING") and y, "real run", 500,
                     lambda: x.get(v["run_id"])["run_status"])
    s14 = stage(done, 14)
    real = real_media(done)
    assert real["status"] == "COMPLETE", (s14["reason"], real)
    n = calls(x.ad)
    assert n["elevenlabs"] >= 1 and sum(n.values()) == sum(1 for i in real["items"] if i["status"] == "READY")
    # nothing was ordered a second time by the older stages
    assert {stage(done, i)["status"] for i in (12, 13)} == {"NOT_APPLICABLE"}, [stage(done, i) for i in (12, 13)]
    # every order names this run, and the finished files are in the media library
    linked = rows(admin_engine, "SELECT DISTINCT execution_id::text FROM provider_request_links WHERE tenant_id=:t", t=x.tn)
    assert linked == [(v["run_id"],)]
    files = s14["evidence"]["bundles"][0]["files"]
    assert any(f["role"] == "video" for f in files) and all(f["sha256_verified"] for f in files)
    assert rows(admin_engine, "SELECT count(*) FROM media_assets WHERE tenant_id=:t AND sha256 = ANY(:s)", t=x.tn,
                s=[f["sha256"] for f in files])[0][0] == len(files)
    assert done["run_status"] == "AWAITING_APPROVAL" and done["published"] is False, done["stages"][13:17]
    assert done["requested_by"] == people(x.tn)["op_id"]


@needs_renderer
def test_a_worker_that_dies_after_an_order_buys_nothing_twice(client, admin_engine, monkeypatch):
    x = client("die")
    monkeypatch.setattr(HO, "hand_over", lambda _row: "recorded")
    rid = x.start("carousel")["run_id"]

    class Died(BaseException):
        pass

    run, seen = x.ad["openai"].execute, []

    def execute(request, *, timeout_s, cancel):
        if len(seen) == 1:
            raise Died
        seen.append(request.idempotency_key)
        return run(request, timeout_s=timeout_s, cancel=cancel)

    x.ad["openai"].execute = execute
    with pytest.raises(Died):
        x.work(rid)
    assert x.get(rid)["run_status"] == "RUNNING" and calls(x.ad)["openai"] == 1
    x.ad["openai"].execute = run
    out = x.work(rid)
    real = real_media(x.get(rid))
    keys = x.ad["openai"].calls
    assert len(keys) == len(set(keys)), "a finished order was sent again"
    # the order that was cut off has no answer: its charge is unclear, so it is not sent again and the run waits for a person
    assert real["status"] in ("REFUSED", "INCOMPLETE") and out["run_status"] != "RUNNING", real
    assert len(keys) == 1


@needs_renderer
def test_a_restart_between_two_orders_replays_the_first(client, monkeypatch):
    from brain_nexus.media import generation as gen

    x = client("mid")
    monkeypatch.setattr(HO, "hand_over", lambda _row: "recorded")
    rid = x.start("carousel")["run_id"]
    link, n = gen.link, []

    def dies(*a, **kw):  # the first order is answered, stored and linked; then the process ends
        out = link(*a, **kw)
        n.extend([1] if a[3].asset_sha256 else [])
        if len(n) == 1 and a[3].asset_sha256:
            raise KeyboardInterrupt
        return out

    with monkeypatch.context() as m:
        m.setattr(gen, "link", dies)
        with pytest.raises(KeyboardInterrupt):
            x.work(rid)
    first = list(x.ad["openai"].calls)
    x.work(rid)
    v = x.get(rid)
    real = real_media(v)
    assert real["status"] == "COMPLETE", real
    keys = x.ad["openai"].calls
    assert first and keys[:len(first)] == first and len(keys) == len(set(keys)) == len(real["items"])
    assert v["run_status"] == "AWAITING_APPROVAL", stage(v, 14)["reason"]


@needs_renderer
def test_an_unclear_charge_stops_the_run_and_is_never_repeated(client, monkeypatch):
    x = client("unc", openai=[ProviderError(ErrorKind.READ_TIMEOUT, "no answer", charge=ChargeStatus.UNKNOWN)])
    monkeypatch.setattr(HO, "hand_over", lambda _row: "recorded")
    rid = x.start()["run_id"]
    x.work(rid)
    v = x.get(rid)
    assert real_media(v)["status"] == "INCOMPLETE" and stage(v, 14)["status"] == "HELD"  # a person sees why
    assert "REAL_MEDIA_INCOMPLETE" in stage(v, 14)["reason"]
    assert calls(x.ad)["openai"] == 1
    x.work(rid)
    x.work(x.start()["run_id"])  # another run of the client: the authorization has stopped itself
    assert calls(x.ad)["openai"] == 1


def test_what_the_generation_worker_refuses(client, db, settings, admin_engine, monkeypatch):
    x = client("no", allowed=False)
    monkeypatch.setattr(HO, "hand_over", lambda _row: "recorded")
    rid = x.start()["run_id"]
    # a worker without keys never takes a real run
    assert x.work(rid, generation=False)["error_code"] == "OTHER_WORKER_REQUIRED" and x.get(rid)["run_status"] == "QUEUED"
    out = x.work(rid)
    assert (out["status"], out["error_code"]) == ("HELD", "DEVELOPMENT_AUTHORIZATION_REQUIRED")
    assert "not allowed paid development tests" in json.dumps(rows(
        admin_engine, "SELECT row_to_json(e)::text FROM brain_execution_events e WHERE execution_id=:r", r=uuid.UUID(rid)))
    # the authorization ends between the request and the worker
    allow(db, settings, admin_engine, x.tn)
    assert set(dev.live_providers(db, settings, x.tn)) >= {"openai", "elevenlabs", "heygen"}
    rid = x.start()["run_id"]
    dev.stop_now(db, settings, people(x.tn)["owner"], "STOPPED_BY_PERSON", detail="test")
    assert dev.live_providers(db, settings, x.tn) == [] and x.work(rid)["error_code"] == "DEVELOPMENT_AUTHORIZATION_REQUIRED"
    # a record that says that no person started it
    allow(db, settings, admin_engine, x.tn)
    rid = x.start()["run_id"]
    with admin_engine.begin() as c:
        c.execute(text("UPDATE brain_executions SET result = jsonb_set(result, '{state,delegation,human}', 'false')"
                       " WHERE execution_id=:r"), {"r": uuid.UUID(rid)})
    assert x.work(rid)["error_code"] == "HUMAN_OPERATOR_REQUIRED"
    # and it does no other work
    monkeypatch.setattr(HO, "wanted", lambda *_a: True)
    rid = x.start(ai_mode="mock")["run_id"]
    assert x.work(rid)["error_code"] == "OTHER_WORKER_REQUIRED"
    assert calls(x.ad) == {"openai": 0, "elevenlabs": 0, "heygen": 0}


def test_who_is_handed_over_and_where_to(client, db, monkeypatch):
    x = client("hand")
    monkeypatch.setattr(HO, "hand_over", lambda _row: "recorded")
    rid = x.start()["run_id"]
    monkeypatch.undo()
    monkeypatch.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "1")
    monkeypatch.setattr(HO, "RELAY_AFTER_S", 0)
    sent = []
    monkeypatch.setattr(G, "start", lambda *a: sent.append(a) or "wf")
    HO.relay_pending(db)  # the core worker, which holds no key, only passes the id on
    assert (x.tn, x.b, rid) in sent
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope

    p = Principal(actor_id="a", roles=frozenset({"publisher"}), human=True,
                  scope=Scope(tenant_id=x.tn, brand_id=x.b, property_id=None))
    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "queue")
    monkeypatch.setattr(HO, "_workers_polling", _nobody)
    assert HO.wanted(p, "real") is False and HO.wanted(p, "mock") is True  # off: the request makes it, as before
    monkeypatch.setenv("BN_GENERATION_WORKER_ENABLED", "1")
    assert HO.wanted(p, "real") is True and HO.wanted(replace(p, human=False), "real") is False


async def _nobody(_real=False):
    return False
