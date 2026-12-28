"""Mission 47 (PROPOSED ADR-0084): the managed media store of a server. Throwaway database, stand-in providers and the stand-in Cloudinary,
which checks signatures: no key, no provider, no upload.

One switch and one record of a person open it. Every file lies on the server's own disk first and stays there, so switching on, stopping
and switching off lose nothing, and the deletion of a client reaches both places."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import threading
import time
import uuid
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text

from brain_nexus.core.clients import ClientError, operator_tenant
from brain_nexus.media import cloudinary_ops as ops
from brain_nexus.media import cloudinary_store as cs
from brain_nexus.media import deliverables, media_jobs
from brain_nexus.media import store_activation as sa
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.tests.cloudinary_fake import CLOUD, ENV, KEY, SECRET, FakeCloudinary
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, calls, fakes, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client, needs_renderer, real_media  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_client_spending_db import paid  # noqa: F401 - fixture
from brain_nexus.tests.test_m46_deletion_leftovers import ONE, refused, two_clients  # noqa: F401 - fixture

ON = {"BN_CLOUDINARY_ENABLED": "1", "BN_MEDIA_STORE_BACKEND": "cloudinary", "BN_MEDIA_ARTIFACT_STORE_SCOPE": "media-artifacts"}
TAG = hashlib.sha256(b"bn.cloudinary.account|" + CLOUD.encode()).hexdigest()[:32]
LIMITS = {"uploads": 50, "total_gb": 1.0, "file_mb": 60, "days": 365}
MADE = Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True, recorded_by="m47")


def forget(admin_engine) -> None:
    with admin_engine.begin() as c:  # append-only for every program; a test starts without a decision
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM media_store_activations"))
        c.execute(text("INSERT INTO tenants (tenant_id, name) SELECT :t, 'operator' WHERE NOT EXISTS (SELECT 1 FROM tenants WHERE tenant_id=:t)"),
                  {"t": operator_tenant()})


@pytest.fixture
def server(admin_engine, monkeypatch, tmp_path):
    """The settings that compose.cloudinary.yml gives to the API of a staging server."""
    forget(admin_engine)
    cloud = FakeCloudinary(now=time.time)
    transport = cloud.transport()
    monkeypatch.setattr(cs, "_shared_transport", lambda: transport)
    monkeypatch.setenv("BN_MEDIA_STORE_DIR", str(tmp_path / "media"))

    def switch(on: bool = True, keys: bool = True) -> FakeCloudinary:
        monkeypatch.setenv("BN_ENV", "staging")
        for k in (*ON, *ENV):
            monkeypatch.delenv(k, raising=False)
        for k, v in {**(ON if on else {}), **(ENV if on and keys else {})}.items():
            monkeypatch.setenv(k, v)
        return cloud

    yield switch
    forget(admin_engine)


def opened(db, settings, **kw):
    return sa.activate(db, settings, account=TAG, no_extra_cost=True, person_name="Example Owner", reason="keep approved media", actor_id="owner-1",
                       attestation="TTY_TYPED_PHRASE", **{**LIMITS, **kw})


def brand(admin_engine) -> tuple[str, str]:
    t = f"m47cl{uuid.uuid4().hex[:8]}"
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :t)"), {"t": t})
        c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, 'One')"), {"b": f"{t}-one", "t": t})
    return t, f"{t}-one"


def keep(db, t: str, b: str, *data: bytes):
    """Files as a worker stores them, registered, then the uploads that an approval or a person asks for."""
    st = media_jobs.job_store(db=db)
    shas = [st.put(t, b, d, MADE, label="m47").sha256 for d in data]
    media_jobs.register_outputs(db, st, t, b, shas, actor_id="m47", actor_human=True)
    deliverables.enqueue(db, t, b, [(s, "video") for s in shas], reason="FINAL_DELIVERABLE", source_ref="m47", actor_id="m47", actor_human=True)
    return st, shas, deliverables.run(db, st, t, b, actor_id="m47", actor_human=True)


# ---- the switch ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("env,on", [({"BN_ENV": "staging"}, True), ({"BN_ENV": "production"}, True), ({"BN_ENV": "dev"}, False), ({"BN_ENV": "test"}, False),
                                    ({}, False), ({"BN_ENV": "nowhere"}, False), ({"BN_ENV": "staging", "BN_CLOUDINARY_ENABLED": "0"}, False)])
def test_only_a_server_with_the_switch_works_without_a_settings_file(env, on, monkeypatch):
    env = {**ON, **env}
    assert cs.on_server(env) is on
    if not on:
        with pytest.raises(cs.CloudinaryNotConfigured):
            cs.settings_from({**env, cs.CONFIG_ENV: "nowhere.json"})
    else:
        s = cs.settings_from(env)
        assert (s.delivery_type, s.direct_download_urls, cs.settings_problems(s)) == ("authenticated", False, []) and s.allows("any-client")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("BN_PROVIDER_REAL_ENABLED", raising=False)
    if on:
        cs.require_real_execution(httpx.HTTPTransport())
    elif env.get("BN_ENV"):
        with pytest.raises(cs.CloudinaryNotAuthorized):
            cs.require_real_execution(httpx.HTTPTransport())


def test_a_settings_file_cannot_claim_to_be_a_server(tmp_path):
    p = tmp_path / "s.json"
    for bad in ({"cost_basis": "SERVER_RECORD", "allowed_tenants": ["a-client"]}, {"cost_basis": "OWNER_ATTESTED_FREE_PLAN", "allowed_tenants": ["*"]}):
        p.write_text(json.dumps({"environment": "staging", **bad}), encoding="utf-8")
        with pytest.raises(cs.CloudinaryNotConfigured):
            cs.StoreSettings.load(p)


# ---- one person opens it, with limits ---------------------------------------------------------------------------------------------
def test_nothing_is_sent_before_the_record_and_nothing_beyond_its_limits(server, db, settings, admin_engine):
    cloud, (t, b) = server(), brand(admin_engine)
    st, (one,), out = keep(db, t, b, b"first file of m47\n")
    assert out["stopped_by"] == "STORE_NOT_ACTIVATED" and not cloud.calls and st.get(t, b, one) == b"first file of m47\n"  # the disk works
    for bad in ({"days": 367}, {"uploads": 0}, {"file_mb": 68}, {"total_gb": 0}):
        with pytest.raises(ClientError):
            opened(db, settings, **bad)
    with pytest.raises(ClientError) as e:
        sa.activate(db, settings, account=TAG, no_extra_cost=False, person_name="Example Owner", reason="because", actor_id="o", attestation="SIGNED_IN", **LIMITS)
    assert e.value.code == "PLAN_MAY_CHARGE"

    v = opened(db, settings, uploads=2)
    assert v["open"] and v["uploads_used"] == 0 and v["limits"]["person_name"] == "Example Owner"
    assert deliverables.run(db, st, t, b, actor_id="m47", actor_human=True)["stored"] == 1
    assert {k[1] for k in cloud.resources} == {"authenticated"}
    keep(db, t, b, b"second file of m47\n")
    _st, _s, out = keep(db, t, b, b"third file of m47\n")
    assert (out["stored"], out["stopped_by"], cloud.uploads_committed) == (0, "STORE_UPLOADS_USED", 2)
    assert sa.status(db, TAG)["uploads_used"] == 2 and [p["code"] for p in sa.status(db, TAG)["problems"]] == ["STORE_UPLOADS_USED"]
    assert [p["code"] for p in sa.status(db, "0" * 32)["problems"]][0] == "STORE_OTHER_ACCOUNT"
    opened(db, settings, uploads=2)  # a new record: its uploads are counted from now on, the space from the beginning
    assert deliverables.run(db, st, t, b, actor_id="m47", actor_human=True)["stored"] == 1

    sa.stop(db, settings, person_name="Example Owner", reason="enough for now", actor_id="owner-1", attestation="TTY_TYPED_PHRASE")
    _st, _s, out = keep(db, t, b, b"fourth file of m47\n")
    assert (out["stored"], out["stopped_by"], cloud.uploads_committed) == (0, "STORE_STOPPED", 3)
    kinds = rows(admin_engine, "SELECT event->'envelope'->>'event_type' FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type' LIKE 'media_store.%'"
                               " ORDER BY chain_index", t=operator_tenant())
    assert [k for k, in kinds][-3:] == ["media_store.activated", "media_store.activated", "media_store.stopped"]


def test_an_ended_record_and_a_large_file_are_refused(server, db, settings, admin_engine):
    server()
    t, b = brand(admin_engine)
    opened(db, settings, total_gb=0.001)
    with db.scoped(t, b) as conn:
        assert sa.problems(conn, TAG, nbytes=1_000_001, write=True) == ["STORE_SPACE_USED"]
        assert sa.problems(conn, TAG, nbytes=60_000_001, write=True) == ["STORE_FILE_TOO_LARGE", "STORE_SPACE_USED"]
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE media_store_activations SET created_at = now() - interval '9 days', expires_at = now() - interval '1 day'"))
    with db.scoped(t, b) as conn:
        assert sa.problems(conn, TAG, nbytes=1, write=True) == ["STORE_ACTIVATION_ENDED"] and sa.problems(conn, TAG, write=False) == []


def test_two_uploads_at_once_never_share_the_last_place(server, db, settings, admin_engine):
    cloud, places = server(), [brand(admin_engine) for _ in range(2)]
    opened(db, settings, uploads=1)
    gate, got = threading.Barrier(2), []

    def go(t, b, data):
        gate.wait()
        got.append(keep(db, t, b, data)[2])

    ts = [threading.Thread(target=go, args=(*p, f"file {i} of two\n".encode())) for i, p in enumerate(places)]
    [x.start() for x in ts]
    [x.join(60) for x in ts]
    assert sorted(o["stored"] for o in got) == [0, 1] and cloud.uploads_committed == 1, got


def test_the_owner_switches_and_the_kill_switch_still_count(server, db, settings, admin_engine):
    cloud, (t, b) = server(), brand(admin_engine)
    opened(db, settings)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO kill_switches (level, key, enabled) VALUES ('provider', 'cloudinary', false)"))
    try:
        assert keep(db, t, b, b"a stopped provider\n")[2]["stopped_by"] == "KILL_SWITCH" and not cloud.uploads_committed
    finally:
        with admin_engine.begin() as c:
            c.execute(text("DELETE FROM kill_switches WHERE level='provider' AND key='cloudinary'"))


# ---- on, off, and the workers without a key -----------------------------------------------------------------------------------------
def test_switching_on_and_off_loses_no_file(server, db, settings, admin_engine, tmp_path):
    cloud, (t, b) = server(on=False), brand(admin_engine)
    before = media_jobs.job_store(db=db).put(t, b, b"made before the switch\n", MADE).sha256
    server()
    opened(db, settings)
    st, (after,), out = keep(db, t, b, b"made with the switch on\n")
    assert out["stored"] == 1 and st.get(t, b, before) == b"made before the switch\n"
    assert not list((tmp_path / "media" / "_cloudinary").rglob("cache/*/*"))  # one copy on this disk, not two
    n = len(cloud.calls)
    assert st.get(t, b, after) == b"made with the switch on\n" and len(cloud.calls) == n  # read from the disk

    disk = LocalAssetStore(tmp_path / "media")
    disk.delete(t, b, after)  # the server lost it: the private copy is read, and lies on the disk again
    assert st.get(t, b, after) == b"made with the switch on\n" and disk.get(t, b, after) == b"made with the switch on\n"

    server(keys=False)  # the core and the media worker: the same files, no key, nothing sent
    n, worker = len(cloud.calls), media_jobs.job_store(db=db)
    assert worker.get(t, b, after) == b"made with the switch on\n"
    made = worker.put(t, b, b"made by a worker\n", MADE).sha256
    with pytest.raises(cs.CloudinaryError):
        worker.promote(t, b, made)
    assert media_jobs.job_store().get(t, b, made) == b"made by a worker\n" and len(cloud.calls) == n  # the media worker has no database either

    server(on=False)
    off = media_jobs.job_store(db=db)
    assert off.backend == "local" and [off.get(t, b, s) for s in (before, after, made)] == [
        b"made before the switch\n", b"made with the switch on\n", b"made by a worker\n"] and len(cloud.calls) == n


# ---- one file, an interrupted upload, the comparison ------------------------------------------------------------------------------------
def test_one_file_is_removed_from_both_places_or_can_be_removed_again(server, db, settings, admin_engine):
    from brain_nexus.media.library import MediaLibrary
    from brain_nexus.media.lifecycle import LifecycleError

    cloud, (t, b), lib = server(), brand(admin_engine), MediaLibrary(db)
    opened(db, settings)
    st, (one, two), out = keep(db, t, b, b"the old picture\n", b"the new picture\n")
    assert out["stored"] == 2

    def purge(store=st, sha=one):
        return lib.purge_local(settings, store, t, b, sha, actor_id="admin-1", actor_human=True, reason="replaced by a new one")

    def no(f) -> str:
        with pytest.raises(LifecycleError) as e:
            f()
        return e.value.code

    assert no(purge) == "ILLEGAL_TRANSITION"
    lib.registry.transition(t, b, one, "soft_delete", actor_id="e", actor_human=True, reason="replaced")
    lib.registry.transition(t, b, one, "request_purge", actor_id="e", actor_human=True, reason="replaced")
    server(on=False)  # the copy could not be reached: nothing is removed and nothing is called removed
    assert no(lambda: purge(media_jobs.job_store(db=db))) == "MANAGED_OBJECT"
    server()
    cloud.faults.extend(["admin_timeout"] * 8)
    assert no(purge) == "FILE_NOT_REMOVED" and lib.registry.get(t, b, one)["state"] == "PURGE_PENDING" and len(cloud.resources) == 2
    cloud.faults.clear()
    lib.hold(t, b, one, "PLACE", reason="a question of the client", actor_id="admin-1", actor_human=True)
    assert no(purge) == "LEGAL_HOLD" and len(cloud.resources) == 2 and st.get(t, b, one) == b"the old picture\n"
    lib.hold(t, b, one, "RELEASE", reason="it is answered", actor_id="admin-1", actor_human=True)
    assert purge()["state"] == "PURGED"
    assert [p.rsplit("/", 1)[1] for _r, _d, p in cloud.resources] == [two] and not st.working.left(t, b, one) and st.get(t, b, two) == b"the new picture\n"
    said = rows(admin_engine, "SELECT event->'envelope'->>'event_type' FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type' LIKE 'media_asset.file%'"
                              " ORDER BY chain_index", t=t)
    assert [x for x, in said] == ["media_asset.file_not_removed", "media_asset.file_removed"]


@needs_renderer
def test_every_finished_real_piece_goes_there_by_itself_before_anybody_decides(paid, server, db, settings, admin_engine, monkeypatch):  # noqa: F811
    from brain_nexus.config import generation_gate
    from brain_nexus.config import settings as cfg
    from brain_nexus.workflows import worker

    x = paid("cls")
    here, workers = cfg.load_runtime_config(), cfg.load_worker_config()
    for m in (cfg, worker):
        monkeypatch.setattr(m, "load_runtime_config", lambda sources=None: here)
    monkeypatch.setattr(cfg, "load_worker_config", lambda *a, **k: workers)
    monkeypatch.setattr(generation_gate, "problems", lambda env=None: [])
    cloud = server()
    x.allow(code=None)
    v = x.pay(code=None)
    x.work(v["run_id"])
    assert x.get_run(v["run_id"])["run_status"] == "AWAITING_APPROVAL"
    st = media_jobs.job_store(db=db)

    def decisions():
        return rows(admin_engine, "SELECT approval_id, decision FROM approvals WHERE tenant_id=:t ORDER BY approval_id", t=x.tn)

    before = decisions()
    assert deliverables.resume(db, st)["stored"] == 0 and not cloud.calls  # not connected yet: it is queued
    opened(db, settings, days=None)
    with admin_engine.begin() as c:
        c.execute(text("UPDATE media_upload_tasks SET updated_at = now() - interval '1 hour' WHERE tenant_id=:t"), {"t": x.tn})
    assert deliverables.resume(db, st)["stored"] >= 1 and {d for _r, d, _p in cloud.resources} == {"authenticated"}
    kept = {hashlib.sha256(r["data"]).hexdigest() for r in cloud.resources.values()}
    finals = {s for s, in rows(admin_engine, "SELECT sha256 FROM media_upload_tasks WHERE tenant_id=:t AND state='STORED' AND requested_by='system:media-store'", t=x.tn)}
    assert kept == finals
    n = cloud.uploads_committed
    assert deliverables.resume(db, st) == {"queued": 0, "stored": 0, "failed": 0} and cloud.uploads_committed == n
    assert decisions() == before and "GO" not in {d for _i, d in before}  # storing approves nothing


def test_an_interrupted_upload_goes_on_by_itself_and_waits_longer_each_time(server, db, settings, admin_engine):
    cloud, (t, b) = server(), brand(admin_engine)
    st, (one,), out = keep(db, t, b, b"nobody opened the store yet\n")
    assert out["stopped_by"] == "STORE_NOT_ACTIVATED"
    opened(db, settings)

    def later(minutes: int) -> int:
        with admin_engine.begin() as c:
            c.execute(text("UPDATE media_upload_tasks SET updated_at = now() - make_interval(mins => :m) WHERE tenant_id=:t"), {"m": minutes, "t": t})
        deliverables.resume(db, st)
        return cloud.uploads_committed

    assert later(5) == 0 and not cloud.calls  # one try so far: ten minutes
    with admin_engine.begin() as c:
        c.execute(text("UPDATE media_upload_tasks SET attempts = 3 WHERE tenant_id=:t"), {"t": t})
    assert later(25) == 0 and later(35) == 1
    assert rows(admin_engine, "SELECT state, attempts FROM media_upload_tasks WHERE tenant_id=:t", t=t) == [("STORED", 4)]
    assert later(999) == 1 and st.is_managed(t, b, one)
    keep(db, t, b, b"tried too often\n")
    with admin_engine.begin() as c:
        c.execute(text("UPDATE media_upload_tasks SET state='FAILED', stored_at=NULL, retryable=true, attempts=40 WHERE tenant_id=:t"), {"t": t})
    n = len(cloud.calls)
    later(999)
    assert len(cloud.calls) == n  # from here on a person asks


def test_the_repeated_upload_runs_only_in_a_served_application_of_a_server(server, monkeypatch, settings, db):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app

    seen = []
    monkeypatch.setattr(deliverables, "RESUME_EVERY_S", 0.01)
    monkeypatch.setattr(deliverables, "resume", lambda d, store: seen.append(store.backend))
    server(on=False)
    monkeypatch.setenv("BN_ENV", "test")
    app = create_app(settings=settings, db=db)
    with TestClient(app):
        time.sleep(0.2)
    assert not seen
    app = create_app(settings=settings, db=db)
    server()
    time.sleep(0.1)
    assert not seen  # made, not served
    with TestClient(app):
        until = time.time() + 20
        while not seen and time.time() < until:
            time.sleep(0.02)
    assert seen and set(seen) == {"cloudinary"}


def test_the_comparison_asks_the_store_and_repairs_nothing(server, db, settings, admin_engine):
    from brain_nexus.media.library import MediaLibrary

    cloud, (t, b), other, lib = server(), brand(admin_engine), brand(admin_engine), MediaLibrary(db)
    opened(db, settings)
    st, (one, two), _ = keep(db, t, b, b"compare one\n", b"compare two\n")
    keep(db, *other, b"of another client\n")
    v = lib.reconcile_managed(st, t, b)
    assert (v["managed_state"], v["managed_files"], v["managed_missing_total"], v["managed_unregistered_total"], v["managed_different_total"]) == ("COMPARED", 2, 0, 0, 0)
    gone = next(k for k in cloud.resources if k[2].endswith(one))
    cloud.resources.pop(gone)
    cloud.put_resource("raw", "authenticated", f"bn/staging/{t}/{b}/{'cd' * 32}", b"nobody noted this one")
    v = lib.reconcile_managed(st, t, b)
    assert [x["sha256"] for x in v["managed_missing"]] == [one] and v["managed_unregistered_total"] == 1 and st.get(t, b, one) == b"compare one\n"
    cloud.faults.extend(["admin_timeout"] * 8)
    assert lib.reconcile_managed(st, t, b) == {"managed_state": "NOT_REACHED"}
    server(on=False)
    assert lib.reconcile_managed(media_jobs.job_store(db=db), t, b) == {}


# ---- the deletion of a client ----------------------------------------------------------------------------------------------------------
def test_the_deletion_of_a_client_reaches_both_places(two_clients, server, db, settings, admin_engine, monkeypatch):  # noqa: F811
    from brain_nexus.tests.test_m46_deletion_leftovers import paid as paid_file

    a, other, rid, orders, root, desk_, _old = two_clients
    paid_file(root / "local" / "paid-media", orders[a, "image"])
    cloud = server()
    monkeypatch.setenv("BN_MEDIA_STORE_DIR", str(root / "media"))
    opened(db, settings)
    for t in (a, other):
        assert keep(db, t, f"{t}-one", f"file one of {t}\n".encode(), f"file two of {t}\n".encode())[2]["stored"] == 2
    cloud.put_resource("raw", "authenticated", f"bn/staging/{a}/{a}-one/{'ab' * 32}", b"nobody noted this one")

    server(on=False)  # switched off: it says so and erases nothing
    refused(lambda: desk_.carry_out(ONE, a, rid, a), 409, "FILES_ELSEWHERE")
    server()
    assert desk_.preview(ONE, a, rid)["problems"] == [] and desk_.preview(ONE, a, rid)["files_elsewhere"] == 2
    cloud.faults.extend(["admin_timeout"] * 8)
    refused(lambda: desk_.carry_out(ONE, a, rid, a), 503, "MEDIA_STORE_NOT_REACHED")
    assert rows(admin_engine, "SELECT count(*) FROM media_assets WHERE tenant_id=:t", t=a) == [(2,)]
    cloud.faults.clear()
    desk_.carry_out(ONE, a, rid, a)
    left = [p for _r, _d, p in cloud.resources]
    assert len(left) == 2 and all(f"/{other}/" in p for p in left)
    assert not (root / "media" / a).exists() and not (root / "media" / "_cloudinary" / a).exists() and (root / "media" / other).is_dir()
    done = next(r for x in desk_.overview(ONE)["items"] if x["tenant_id"] == a for r in x["requests"])
    assert done["state"] == "done" and done["result"]["files_erased_elsewhere"] == 3


def test_a_deletion_does_not_wait_for_a_store_that_was_never_used(two_clients, server, monkeypatch):  # noqa: F811
    from brain_nexus.tests.test_m46_deletion_leftovers import paid as paid_file

    a, _b, rid, orders, root, desk_, _old = two_clients
    paid_file(root / "local" / "paid-media", orders[a, "image"])
    cloud = server()
    monkeypatch.setenv("BN_MEDIA_STORE_DIR", str(root / "media"))
    desk_.carry_out(ONE, a, rid, a)
    assert not cloud.calls


# ---- real content on a server, stored through it --------------------------------------------------------------------------------------
@needs_renderer
def test_a_real_piece_of_a_staging_server_goes_to_both_places_after_its_approval(paid, server, db, settings, admin_engine, monkeypatch):  # noqa: F811
    """The rules of a server with every switch on: the worker for real content works with the same store, the approval sends the finished file."""
    from brain_nexus.config import generation_gate
    from brain_nexus.config import settings as cfg
    from brain_nexus.workflows import worker

    x = paid("cld")
    here, workers = cfg.load_runtime_config(), cfg.load_worker_config()
    for m in (cfg, worker):
        monkeypatch.setattr(m, "load_runtime_config", lambda sources=None: here)
    monkeypatch.setattr(cfg, "load_worker_config", lambda *a, **k: workers)
    monkeypatch.setattr(generation_gate, "problems", lambda env=None: [])
    cloud = server()
    opened(db, settings)
    x.allow(code=None)
    v = x.pay(code=None)
    x.work(v["run_id"])
    done = x.get_run(v["run_id"])
    assert real_media(done)["status"] == "COMPLETE" and x.fake.calls == {"openai": 2}
    assert done["run_status"] == "AWAITING_APPROVAL" and not cloud.uploads_committed  # nothing unfinished leaves the server
    (item,) = x.call("approver", "GET", "/sandbox/v1/content/items?limit=100")["items"]
    url = f"/sandbox/v1/content/items/{item['content_id']}"
    act = x.call("approver", "GET", url)["actions"]
    x.call("approver", "POST", f"{url}/approve", {k: act[k] for k in ("asset_hash", "content_version", "expected_version")} | {"for_publication": False})
    assert cloud.uploads_committed >= 1 and {d for _r, d, _p in cloud.resources} == {"authenticated"}
    kept = {hashlib.sha256(r["data"]).hexdigest() for r in cloud.resources.values()}
    noted = rows(admin_engine, "SELECT a.sha256 FROM media_storage_objects o JOIN media_assets a ON a.asset_id=o.asset_id WHERE a.tenant_id=:t", t=x.tn)
    assert {s for s, in noted} == kept
    st, n = media_jobs.job_store(db=db), len(cloud.calls)
    for sha in kept:  # the same bytes on the disk, opened through the application and never by a public address
        assert hashlib.sha256(LocalAssetStore(media_jobs.shared_store_root()).get(x.tn, x.b, sha)).hexdigest() == sha and st.is_managed(x.tn, x.b, sha)
        got = x.http.get(f"{url}/media/{sha}/preview", headers={"Authorization": x.http_head("maker")})
        assert got.status_code == 200 and hashlib.sha256(got.content).hexdigest() == sha
    assert len(cloud.calls) == n


# ---- the command of the installer --------------------------------------------------------------------------------------------------------
class Screen(io.StringIO):
    def isatty(self):
        return True


def test_one_person_at_a_terminal_opens_and_stops_it(server, db, settings, monkeypatch):
    server()
    spec = importlib.util.spec_from_file_location("cloudinary_tool_m47", Path(__file__).resolve().parents[3] / "scripts" / "cloudinary_tool.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)

    def run(argv, answers=(), env=None, wrong=False):
        out, left = Screen(), list(answers)

        def typed(prompt):
            if prompt == "> ":
                return "no" if wrong else out.getvalue().strip().splitlines()[-1].strip()
            return left.pop(0) if left else ""
        rc = tool.main(argv, io={"stdin": Screen(), "stdout": out, "environ": {**ON, **ENV, "BN_ENV": "staging", **(env or {})}, "input_fn": typed,
                                 "bootstrap": False, "db_factory": lambda: (db, settings)})
        assert not any(s in out.getvalue() for s in (KEY, SECRET, CLOUD))
        return rc, json.loads(out.getvalue().strip().splitlines()[-1])

    assert run(["server-status"])[0] == 2
    assert run(["server-activate"], ["Example Owner"], {"CLAUDECODE": "1"})[1]["codes"] == ["AGENT_OR_CI_SESSION"]
    assert run(["server-activate"], ["Example Owner"], wrong=True)[1]["codes"] == ["CONFIRMATION_MISMATCH"]
    assert run(["server-activate"], ["Example Owner"], {"BN_CLOUDINARY_ENABLED": "0"})[1]["codes"] == ["CLOUDINARY_SWITCHED_OFF"]
    assert run(["server-status"])[1]["limits"] is None  # nothing was recorded so far
    rc, v = run(["server-activate"], ["Example Owner", "300", "5"])  # the other answers are the proposals
    assert rc == 0 and v["open"] and (v["limits"]["max_uploads"], v["limits"]["max_total_bytes"], v["limits"]["max_file_bytes"]) == (300, 5 * 10**9, 60 * 10**6)
    assert run(["server-status"])[1]["ready"] is True
    rc, v = run(["server-stop"], ["Example Owner", "enough for now"], {"BN_CLOUDINARY_ENABLED": "0"})
    assert rc == 0 and not v["open"] and run(["server-status"])[0] == 2


def test_the_super_admin_connects_and_stops_it_in_the_application(server, db, settings, admin_engine, monkeypatch):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator
    from brain_nexus.tests import m41ld_support as S

    server(on=False)
    monkeypatch.setenv("BN_ENV", "test")
    w = S.world("m47store")
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(w.table)))
    S.onboard(c, w)
    forget(admin_engine)
    url, head = "/sandbox/v1/platform/media-store", w.h("padmin1")
    body = {"uploads": 300, "total_gb": 5, "file_mb": 60, "plan_costs_nothing_extra": True, "reason": "keep the finished pieces"}
    for other in [k for k in w.tok if not k.startswith("padmin")]:
        assert c.get(url, headers=w.h(other)).status_code == 403 and c.post(url, headers=w.h(other), json=body).status_code == 403, other
        assert c.post(f"{url}/stop", headers=w.h(other), json={"reason": "not mine to say"}).status_code == 403, other
    v = c.get(url, headers=head).json()
    assert (v["switched_on"], v["keys_present"], v["open"]) == (False, False, False)
    assert c.post(url, headers=head, json=body).json()["error_code"] == "STORE_SWITCHED_OFF"
    server(keys=False)
    assert c.post(url, headers=head, json=body).json()["error_code"] == "STORE_SWITCHED_OFF"
    cloud = server()
    assert c.post(url, headers=head, json={**body, "plan_costs_nothing_extra": False}).json()["error_code"] == "PLAN_MAY_CHARGE"
    done = c.post(url, headers=head, json=body)
    assert done.status_code == 201, done.text
    v = done.json()
    assert v["open"] and v["limits"]["max_uploads"] == 300 and v["limits"]["expires_at"] is None and not any(x in done.text for x in (KEY, SECRET, CLOUD, TAG))
    assert keep(db, *brand(admin_engine), b"stored after a click\n")[2]["stored"] == 1 and cloud.uploads_committed == 1
    v = c.post(f"{url}/stop", headers=head, json={"reason": "the plan will change"}).json()
    assert not v["open"] and [x["code"] for x in v["problems"]] == ["STORE_STOPPED"]


def test_a_server_gives_no_grant_to_a_media_worker(server, db, tmp_path):
    server()
    with pytest.raises(cs.CloudinaryNotAuthorized) as e:
        ops.issue_grant(db, cs.CloudinaryCredentials.from_env(ENV), cs.settings_from({**ON, "BN_ENV": "staging"}), tmp_path / "g", tenants={"a-client": 1}, hours=1,
                        actor_id="x")
    assert e.value.codes == ("SERVER_NEEDS_NO_WORKER_GRANTS",)
    assert ops.start_pulse(db, {**ON, "BN_ENV": "staging"}, threading.Event()) is None
