"""Mission 39 lane F (DB + Temporal): production through the durable media jobs API and the production router,
registration in ``media_assets``, signed short-lived artifact access, revocation holds (direct + propagated) and
soft-delete of synthetic derived artifacts, S3 registration backend, and a media worker killed mid-production
(before commit: nothing committed; a second worker resumes and commits once). Throwaway Postgres + Temporal of
``./dev.sh test backend``; mock providers only; no network; nothing published; tiny renders."""

from __future__ import annotations

import json
import time
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.media import media_jobs as mj
from brain_nexus.media.render import engine, remote
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.tests.test_m37_a2_distributed_workers import CoreWorkerThread
from brain_nexus.tests.test_m38_media_workers import B, J, _h, _media, _poll, api, queued  # noqa: F401 - fixtures

needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")
P = "/sandbox/v1/creative/production"
SYN = Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True, recorded_by="test-m39f")


def _script(ref: str | None = None) -> dict:
    # a unique title per call: the store is content addressed, so identical renders would share one asset row
    tag = uuid.uuid4().hex[:8]
    return {"script_id": f"m39f-{tag}", "title": f"Why saving early matters {tag}",
            "brand_name": "Sandbox Brand", "cta": "Follow for more", "source_refs": [ref] if ref else [],
            "sections": [{"kind": "hook", "text": "Small amounts saved early grow over time."},
                         {"kind": "point", "text": "Consistency matters more than timing."},
                         {"kind": "disclosure", "text": "Educational content only, not financial advice."}]}


def _registered(admin_engine, shas: list[str]) -> list[dict]:
    with admin_engine.connect() as c:
        return [dict(r) for r in c.execute(text(
            "SELECT sha256, backend, storage_key, synthetic, rights_status FROM media_assets WHERE sha256 = ANY(:s)"),
            {"s": shas}).mappings().all()]


def test_formats_route_lists_every_enabled_format(api):
    r = api.get(f"{P}/formats", headers=_h(key=False))
    assert r.status_code == 200, r.text
    keys = {f["key"] for f in r.json()["formats"]}
    assert {"whatsapp_text", "whatsapp_static", "youtube_short", "youtube_long", "carousel"} <= keys


def test_production_job_inprocess_registers_outputs_and_serves_signed_access(api, admin_engine):
    from brain_nexus.tests.conftest import TOKENS

    h = _h()
    body = {"brand_id": B, "job_type": "production_render",
            "params": {"format": "whatsapp_static", "script": _script(), "scale": 8}}
    r = api.post(J, headers=h, json=body)
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["state"] == "SUCCEEDED", job
    res = job["output"]["result"] if "result" in (job["output"] or {}) else job["output"]
    assert res["status"] in ("PRODUCED", "PRODUCED_WITH_FLAGS") and res["publish"] == "BLOCKED"
    rows = _registered(admin_engine, job["output_assets"])
    assert len(rows) == len(job["output_assets"]) and all(x["backend"] == "local" and x["synthetic"] for x in rows)
    sha = job["output_sha256"]
    # signed short-lived access: scope from the token, verified bytes, no-store
    a = api.post(f"{P}/artifacts/{sha}/access", headers=_h(key=False), json={"brand_id": B, "ttl_s": 60})
    assert a.status_code == 200, a.text
    assert a.json()["ttl_s"] == 60 and a.json()["synthetic"] is True
    c = api.get(f"{P}/artifacts/content", params={"token": a.json()["token"]})
    assert c.status_code == 200 and c.headers["X-Content-SHA256"] == sha
    assert c.headers["Cache-Control"] == "private, no-store"
    import hashlib

    assert hashlib.sha256(c.content).hexdigest() == sha
    bad = a.json()["token"][:-3] + ("AAA" if not a.json()["token"].endswith("AAA") else "BBB")
    assert api.get(f"{P}/artifacts/content", params={"token": bad}).status_code == 401
    assert api.post(f"{P}/artifacts/{sha}/access", headers=_h(key=False), json={"brand_id": B, "ttl_s": 901}
                    ).status_code == 422
    # another tenant: the asset does not exist in its scope (forced RLS) - no token
    t2 = {"Authorization": f"Bearer {TOKENS['publisher_t2']}"}
    assert api.post(f"{P}/artifacts/{sha}/access", headers=t2, json={}).status_code == 404
    # invalid production parameters are refused by the job layer before anything runs
    bad_body = {**body, "params": {"format": "whatsapp_static", "script": {"title": "x"}}}
    assert api.post(J, headers=_h(), json=bad_body).status_code == 422


@needs_ffmpeg
def test_production_route_renders_video_with_measured_narration(api, admin_engine, tmp_path):
    from brain_nexus.media.render import audio as raudio

    from brain_nexus.tests.conftest import T1

    st = LocalAssetStore(tmp_path / "store")
    n = st.put(T1, B, raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=2000)), SYN, label="mock narration")
    req = {"format": "youtube_short", "script": _script(), "scale": 8, "fps": 8,
           "narration": [{"section_index": 0, "asset_sha256": n.sha256}]}
    r = api.post(f"{P}/render", headers=_h(), json={"brand_id": B, "request": req})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["status"] in ("PRODUCED", "PRODUCED_WITH_FLAGS")
    v = res["validation"]["video"]
    assert v["probe"]["video_codec"] == "h264" and v["decoded"] is True and v["subtitle_sync"]["in_sync"] is True
    assert res["registered_assets"] == len(res["assets"])
    assert len(_registered(admin_engine, [a["asset_sha256"] for a in res["assets"]])) == len(res["assets"])
    refused = api.post(f"{P}/render", headers=_h(), json={"brand_id": B, "request": {**req, "format": "youtube_long"}})
    assert refused.status_code == 422 and refused.json()["error_code"] == "SCRIPT_TOO_SHORT_FOR_FORMAT"
    assert api.post(f"{P}/render", headers=_h("VIEW"), json={"brand_id": B, "request": req}).status_code == 403


def test_revocation_holds_direct_and_propagated_and_soft_deletes_synthetic(api, db, admin_engine, tmp_path):
    from brain_nexus.media import artifacts as art
    from brain_nexus.memory import revocation
    from brain_nexus.tests.conftest import T1

    mem = str(uuid.uuid4())
    r = api.post(f"{P}/render", headers=_h(), json={"brand_id": B, "request": {
        "format": "whatsapp_static", "script": _script(f"mem:{mem}"), "scale": 8}})
    assert r.status_code == 200, r.text
    res = r.json()
    prim = res["primary_sha256"]
    tok = api.post(f"{P}/artifacts/{prim}/access", headers=_h(key=False), json={"brand_id": B}).json()["token"]
    assert api.get(f"{P}/artifacts/content", params={"token": tok}).status_code == 200
    # a downstream artifact built ONLY from the primary (no source ref of its own): held by propagation
    st = LocalAssetStore(tmp_path / "store")
    child = st.put(T1, B, b"derived delivery variant " + prim.encode(),
                   SYN.model_copy(update={"derived_from": (prim,)}), label="derived variant")
    mj.register_outputs(db, st, T1, B, [child.sha256], actor_id="test-m39f")
    with db.scoped(T1, B) as conn:
        revocation.record(conn, tenant_id=T1, brand_id=B, kind="memory_item", subject_id=mem, content_sha256=None,
                          source_event="test.m39f.revoke", reason="source withdrawn", actor_id="test-m39f")
    s = api.post(f"{P}/artifacts/revocation-sweep", headers=_h(), json={"brand_id": B})
    assert s.status_code == 200, s.text
    out = s.json()
    with admin_engine.connect() as c:
        ids = dict(c.execute(text("SELECT sha256, asset_id::text FROM media_assets WHERE sha256 = ANY(:s)"),
                             {"s": [prim, child.sha256]}).all())
    assert ids[prim] in {h["artifact_id"] for h in out["direct_holds"]}
    assert any(h["artifact_id"] == ids[child.sha256] and h["via"] == "propagated" and h["matched_ref"] == prim
               for h in out["propagated_holds"])
    assert {prim, child.sha256} <= set(out["held_assets"]) and {prim, child.sha256} <= set(out["soft_deleted"])
    assert out["physical_delete"] == "NEVER_BY_CODE" and out["needs_human_purge"] == []
    # a token minted BEFORE the revocation no longer reads; no new token is minted
    assert api.get(f"{P}/artifacts/content", params={"token": tok}).status_code == 410
    assert api.post(f"{P}/artifacts/{child.sha256}/access", headers=_h(key=False),
                    json={"brand_id": B}).status_code == 410
    with pytest.raises(art.AccessRefused):
        art.access_state(db, T1, B, prim)
    again = api.post(f"{P}/artifacts/revocation-sweep", headers=_h(), json={"brand_id": B}).json()
    assert again["direct_holds"] == [] and again["propagated_holds"] == [] and again["soft_deleted"] == []  # idempotent


def test_non_synthetic_held_asset_needs_a_human_and_is_unservable(api, db, admin_engine, tmp_path):
    from brain_nexus.media import artifacts as art
    from brain_nexus.memory import revocation
    from brain_nexus.tests.conftest import T1

    mem = str(uuid.uuid4())
    st = LocalAssetStore(tmp_path / "store")
    prov = Provenance(source="manual_upload", license_status="UNKNOWN", synthetic=False, recorded_by="test",
                      derived_from=(f"ref:mem:{mem}",))
    rec = st.put(T1, B, b"uploaded bytes " + mem.encode(), prov, label="upload")
    mj.register_outputs(db, st, T1, B, [rec.sha256], actor_id="test-m39f", actor_human=True)
    with db.scoped(T1, B) as conn:
        revocation.record(conn, tenant_id=T1, brand_id=B, kind="memory_item", subject_id=mem, content_sha256=None,
                          source_event="test.m39f.revoke", reason="withdrawn", actor_id="test-m39f")
    out = art.apply_revocation(db, T1, B)
    assert rec.sha256 in out["needs_human_purge"] and rec.sha256 not in out["soft_deleted"]
    with pytest.raises(art.AccessRefused) as e:
        art.access_state(db, T1, B, rec.sha256)
    assert e.value.code == "ASSET_HELD_REVOKED_SOURCE" and e.value.status == 423


def test_s3_outputs_are_registered_with_their_s3_key(db, admin_engine):
    from brain_nexus.tests.conftest import T1
    from brain_nexus.tests.test_b8c_media import _FakeS3, _s3

    fake = _FakeS3()
    st = _s3(fake)
    rec = st.put(T1, B, b"s3 artifact " + uuid.uuid4().hex.encode(), SYN, label="s3 out")
    assert mj.register_outputs(db, st, T1, B, [rec.sha256], actor_id="test-m39f") == 1
    row = _registered(admin_engine, [rec.sha256])[0]
    assert row["backend"] == "s3" and row["storage_key"] == f"media/{T1}/{B}/objects/{rec.sha256}"


@needs_ffmpeg
def test_media_worker_killed_before_commit_commits_nothing_and_another_worker_resumes(api, db, queued, tmp_path,
                                                                                     monkeypatch):
    from brain_nexus.tests.conftest import T1

    monkeypatch.setenv("BN_WORKER_HEARTBEAT_S", "0.5")
    # long enough for a healthy worker on a busy machine: a missed beat would start attempt 2 before the kill, and only
    # attempt 1 stops at the marker
    monkeypatch.setenv("BN_WORKER_HEARTBEAT_TIMEOUT_S", "15")
    params = mj.validate_params("production_render", {"format": "youtube_short", "script": _script(), "scale": 8,
                                                      "fps": 8})
    store = LocalAssetStore(tmp_path / "store")
    a, b = _media(queued, tmp_path, "a"), _media(queued, tmp_path, "b")
    try:
        a.start()
        with CoreWorkerThread():
            row, _ = remote.submit(db, T1, B, job_type="production_render", params=params,
                                   idempotency_key=f"m39f-{uuid.uuid4()}", actor_id="actor-b8c-editor",
                                   correlation_id="corr-m39f-crash", inject={"hold_before_commit_s": 120})
            marker = tmp_path / "scratch" / "markers" / f"{row['job_id']}.precommit"
            deadline = time.monotonic() + 180
            while not marker.is_file() and time.monotonic() < deadline:
                time.sleep(0.2)
            assert json.loads(marker.read_text(encoding="utf-8"))["pid"] == a.pid
            journal = tmp_path / "store" / T1 / B / "jobs" / f"mj-{row['job_id']}-a1.json"
            assert not journal.exists() and store.list(T1, B) == []  # rendered, staged, NOT committed
            a.kill()  # hard crash before the commit
            b.start()
            job = _poll(api, row["job_id"], _h(), timeout_s=240)
    finally:
        a.stop()
        b.stop()
    assert job["state"] == "SUCCEEDED", job
    assert job["worker_identity"].startswith(f"media:{b.pid}@") and job["activity_attempts"] >= 2
    commit = json.loads(journal.read_text(encoding="utf-8"))
    assert commit["output_sha256"] == job["output_sha256"] and set(commit["outputs"]) == set(job["output_assets"])
    assert {x.sha256 for x in store.list(T1, B)} == set(job["output_assets"])  # every output, each hash-verified
    for sha in job["output_assets"]:
        store.get(T1, B, sha)
    ledger = [json.loads(x) for x in (tmp_path / "scratch" / "media_jobs.log").read_text(encoding="utf-8").splitlines()
              if json.loads(x)["job_id"] == row["job_id"]]
    assert [x["pid"] for x in ledger] == [b.pid]  # exactly one commit, by the surviving worker
