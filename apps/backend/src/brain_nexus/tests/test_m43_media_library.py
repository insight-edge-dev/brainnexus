"""Mission 43 lane C: asset-role routing (D5), the media library, legal holds, in-use protection and migration 0048.

Throwaway database (``./dev.sh test backend``). Cloudinary is the signature-verifying fake: no network, no account.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.content_items import SCHEMA_REVISION
from brain_nexus.infra import bootstrap
from brain_nexus.media import asset_roles, deliverables
from brain_nexus.media import cloudinary_store as cs
from brain_nexus.media import media_jobs as mj
from brain_nexus.media.lifecycle import LifecycleError, MediaAssetRegistry
from brain_nexus.media.render import remote
from brain_nexus.media.render.pipelines import RenderContext
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import AssetPurged, LocalAssetStore, MediaStoreError
from brain_nexus.media.tiered_store import TieredStore
from brain_nexus.tests import test_m41_lb_cloudinary_db as LB
from brain_nexus.tests.cloudinary_fake import ENV, FakeCloudinary
from brain_nexus.tests.conftest import TOKEN_TABLE
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m41_lb_0041_migration import drop_cloudinary_rows
from brain_nexus.tests.test_m41_lb_cloudinary_store import png

TN, OTHER = "tenant-m41lb", "tenant-m41lb-two"  # the activation helpers of the Cloudinary tests work on these
SYN = Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True)
LIB = "/sandbox/v1/media/library"
TOK = {k: secrets.token_urlsafe(32) for k in ("editor", "admin", "viewer", "robot", "super", "other", "pinned")}


def drop_library_rows(engine, tenants: list[str]) -> None:
    """Test hygiene: the 0048 downgrade refuses while such rows exist (nothing is deleted by design)."""
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("media_upload_tasks", "media_asset_holds", "client_content_requests"):
            if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar() is not None:
                c.execute(text(f"DELETE FROM {t} WHERE tenant_id = ANY(:x)"), {"x": tenants})


@pytest.fixture(scope="module")
def world(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:a, 'Tenant M43 one'), (:b, 'Tenant M43 two')"
                       " ON CONFLICT DO NOTHING"), {"a": TN, "b": OTHER})
    yield admin_engine
    drop_library_rows(admin_engine, [TN, OTHER])
    drop_cloudinary_rows(admin_engine, [TN, OTHER])


@pytest.fixture
def brand(world):
    def make(tenant: str = TN) -> str:
        b = f"brand-m43-{secrets.token_hex(4)}"
        with world.begin() as c:
            c.execute(text("INSERT INTO brands VALUES (:b, :t, :n)"), {"b": b, "t": tenant, "n": f"Brand {b[-4:]}"})
        return b
    return make


@pytest.fixture
def activated(db, settings, world):
    yield lambda go: LB.activate(db, settings, LB.store_settings(), go=go)
    LB.act.revoke(db, settings, LB._people(TN)[0], provider_id=cs.PROVIDER_ID, what="ALL", reason="test teardown")


def tiered(db, tmp_path, fake) -> TieredStore:
    return TieredStore(LB.make_store(db, tmp_path / "idx", LB.store_settings(), fake), LocalAssetStore(tmp_path / "work"))


def add(db, st, b: str, role: str | None, *, tenant: str = TN, tag: str = "", prov: Provenance = SYN) -> str:
    rec = st.put(tenant, b, png(f"{role}-{tag}-{b}"), prov, label=f"{role or 'file'} {tag}".strip())
    mj.register_outputs(db, st, tenant, b, [rec.sha256], actor_id="m43-maker", actor_human=True,
                        roles={rec.sha256: role} if role else None)
    return rec.sha256


# ---- which file goes where ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("role,final", [
    ("video", True), ("static", True), ("static_image", True), ("static_creative", True), ("slide", True),
    ("slide_12", True), ("thumbnail", True), ("thumbnail_16x9", True), ("layer:headline", False), ("manifest", False),
    ("scene_keyframe", False), ("video_joined", False), ("storyboard", False), ("audio_mix", False), ("srt", False),
    ("poster", False), ("preview", False), ("presenter_segment", False), ("video_v2_draft", False), ("", False),
    (None, False), ("a role nobody defined", False)])
def test_only_finished_files_are_final_and_an_unknown_role_never_is(role, final):
    assert asset_roles.is_final(role) is final
    assert asset_roles.tier_for(role) == ("MANAGED" if final else "WORKING")
    assert asset_roles.tier_for(role, reusable=True) == "MANAGED"


def test_a_production_uploads_its_finished_files_only(db, brand, activated, tmp_path):
    activated(2)  # a GO of two uploads: enough for the two finished files of eleven stored ones
    fake, b = FakeCloudinary(now=time.time), brand()
    st = tiered(db, tmp_path, fake)
    items = [(add(db, st, b, r), r) for r in ("video", "thumbnail", "manifest", "storyboard", "scene_keyframe", "srt",
                                               "layer:bg", "layer:headline", "audio_mix", "poster", "preview")]
    assert fake.calls == []  # storing eleven files sent nothing
    out = deliverables.store_finals(db, st, TN, b, items, source_ref="test:one", actor_id="m43-maker", actor_human=True)
    assert out == {"stored": 2, "failed": [], "open_tasks": 0, "stopped_by": None} and fake.uploads_committed == 2
    reg = MediaAssetRegistry(db)
    where = {r: bool(reg.get(TN, b, s)["storage_object"]) for s, r in items}
    assert {r for r, managed in where.items() if managed} == {"video", "thumbnail"}
    again = deliverables.store_finals(db, st, TN, b, items, source_ref="test:one", actor_id="m43-maker", actor_human=True)
    assert again["stored"] == 0 and fake.uploads_committed == 2  # idempotent
    assert reg.get(TN, b, items[0][0])["asset_role"] == "video"


def test_a_failed_upload_keeps_the_file_is_visible_and_is_retried(db, brand, activated, tmp_path):
    activated(3)
    fake, b = FakeCloudinary(now=time.time), brand()
    st = tiered(db, tmp_path, fake)
    sha = add(db, st, b, "video")
    kw = {"source_ref": "test:two", "actor_id": "m43-maker", "actor_human": True}
    real, st.managed.put = st.managed.put, _refuse
    out = deliverables.store_finals(db, st, TN, b, [(sha, "video")], **kw)
    assert out["stored"] == 0 and out["failed"] == [{"sha256": sha, "code": "CLOUDINARY_REFUSED", "retryable": False}]
    assert out["open_tasks"] == 1 and st.get(TN, b, sha)  # the working copy is untouched
    st.managed.put = real
    assert deliverables.run(db, st, TN, b, actor_id="m43-maker", actor_human=True)["stored"] == 0  # not automatic
    deliverables.retry(db, TN, b, sha)
    assert deliverables.run(db, st, TN, b, actor_id="m43-maker", actor_human=True)["stored"] == 1
    with pytest.raises(deliverables.DeliverableError, match="no open upload"):
        deliverables.retry(db, TN, b, sha)


def _refuse(*_a, **_k):
    raise cs.CloudinaryError("CLOUDINARY_REFUSED", "upload refused: HTTP 400", status=502, retryable=False)


def test_an_exhausted_go_stops_the_run_and_the_rest_stays_queued(db, brand, activated, tmp_path):
    activated(1)
    fake, b = FakeCloudinary(now=time.time), brand()
    st = tiered(db, tmp_path, fake)
    items = [(add(db, st, b, "slide_1"), "slide_1"), (add(db, st, b, "slide_2"), "slide_2"),
             (add(db, st, b, "slide_3"), "slide_3")]
    out = deliverables.store_finals(db, st, TN, b, items, source_ref="test:go", actor_id="m43-maker", actor_human=True)
    assert out["stored"] == 1 and out["stopped_by"] == "GO_EXHAUSTED" and out["open_tasks"] == 2
    assert fake.uploads_committed == 1  # the GO ceiling held
    for s, _ in items:
        assert st.get(TN, b, s)


def test_an_outage_serves_the_verified_working_copy(db, brand, activated, tmp_path, monkeypatch):
    activated(1)
    fake, b = FakeCloudinary(now=time.time), brand()
    st = tiered(db, tmp_path, fake)
    sha = add(db, st, b, "video")
    deliverables.store_finals(db, st, TN, b, [(sha, "video")], source_ref="t", actor_id="m43-maker", actor_human=True)
    LB.drop_cache(tmp_path / "idx", TN, b)

    def down(*_a, **_k):
        raise cs.CloudinaryError("CLOUDINARY_UNREACHABLE", "down")

    monkeypatch.setattr(st.managed, "get", down)
    assert hashlib.sha256(st.get(TN, b, sha)).hexdigest() == sha
    st.working.delete(TN, b, sha)
    with pytest.raises(cs.CloudinaryError):  # no copy left: the outage is reported, nothing is invented
        st.get(TN, b, sha)


def test_a_real_file_is_kept_as_reusable_only_with_cleared_rights(db, brand, activated, tmp_path):
    activated(1)
    fake, b = FakeCloudinary(now=time.time), brand()
    st = tiered(db, tmp_path, fake)
    sha = add(db, st, b, None, prov=Provenance(source="manual_upload", recorded_by="m43-maker"))
    with pytest.raises(deliverables.DeliverableError) as e:
        deliverables.mark_reusable(db, st, TN, b, sha, actor_id="m43-maker", actor_human=True)
    assert e.value.code == "RIGHTS_NOT_CLEARED" and fake.calls == []
    with pytest.raises(deliverables.DeliverableError) as e:
        deliverables.mark_reusable(db, st, TN, b, add(db, st, b, "logo"), actor_id="m43-bot", actor_human=False)
    assert e.value.code == "HUMAN_REQUIRED"


# ---- the API ------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def api(db, settings, world, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("m43-lib")
    mp.setenv("BN_MEDIA_STORE_DIR", str(root / "store"))
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(root / "runs"))
    mp.delenv("BN_MEDIA_STORE_BACKEND", raising=False)
    with world.begin() as c:
        c.execute(text("INSERT INTO brands VALUES ('brand-m43-pin', :t, 'Pinned brand') ON CONFLICT DO NOTHING"),
                  {"t": TN})
    who = lambda role, t=TN, **kw: {"actor_id": f"m43-{role}", "tenant_id": t, "human": True, **kw}  # noqa: E731
    app = create_app(settings=settings, db=db, authn=DevTokenAuthenticator({
        **TOKEN_TABLE,
        TOK["editor"]: who("editor", roles=["brand_editor"]), TOK["admin"]: who("admin", roles=["tenant_admin"]),
        TOK["viewer"]: who("viewer", roles=["client_viewer"]), TOK["other"]: who("other", OTHER, roles=["tenant_admin"]),
        TOK["robot"]: {**who("robot", roles=["brand_editor", "tenant_admin"]), "human": False},
        TOK["pinned"]: who("pinned", roles=["brand_editor"], brand_id="brand-m43-pin"),
        TOK["super"]: who("super", operator_tenant(), roles=["platform_admin"])}))
    yield TestClient(app), root
    mp.undo()


def h(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}"}


def ok(r, code: int = 200) -> dict:
    assert r.status_code == code, r.text
    return r.json()


def no(r) -> tuple[int, str]:
    return r.status_code, r.json()["error_code"]


def upload(c, b: str, tag: str, who: str = "editor", w: int = 3) -> str:
    return ok(c.post("/sandbox/v1/creative/assets", headers=h(who), params={"brand_id": b, "label": tag},
                     content=png(tag, w, w)), 201)["sha256"]


def test_the_list_filters_and_pages_in_the_database(api, db, brand):
    c, root = api
    b, st = brand(), LocalAssetStore(root / "store")
    ids = {r: add(db, st, b, r) for r in ("video", "slide_1", "slide_2", "manifest", "layer:bg")}
    up = upload(c, b, "Logo upload")  # registered at once, also on local storage
    q = {"brand_id": b}
    full = ok(c.get(LIB, headers=h("editor"), params=q))
    assert full["total"] == 6 and {a["tier"] for a in full["items"]} == {"WORKING"}
    page = [ok(c.get(LIB, headers=h("editor"), params={**q, "limit": 4, "offset": o})) for o in (0, 4)]
    assert [len(p["items"]) for p in page] == [4, 2]
    assert [a["sha256"] for p in page for a in p["items"]] == [a["sha256"] for a in full["items"]]
    finals = ok(c.get(LIB, headers=h("editor"), params={**q, "final": True}))
    assert {a["sha256"] for a in finals["items"]} == {ids["video"], ids["slide_1"], ids["slide_2"]}
    assert ok(c.get(LIB, headers=h("editor"), params={**q, "q": "logo"}))["items"][0]["sha256"] == up
    assert ok(c.get(LIB, headers=h("editor"), params={**q, "q": up[:10]}))["total"] == 1
    assert ok(c.get(LIB, headers=h("editor"), params={**q, "q": "100%_"}))["total"] == 0  # text, not a pattern
    assert ok(c.get(LIB, headers=h("editor"), params={**q, "tier": "MANAGED"}))["items"] == []
    assert no(c.get(LIB, headers=h("editor"))) == (422, "BRAND_REQUIRED")


def test_scope_and_roles(api, brand):
    c, _ = api
    b, foreign = brand(), brand(OTHER)
    sha = upload(c, b, "scoped")
    assert no(c.get(LIB, headers=h("viewer"), params={"brand_id": b})) == (403, "FORBIDDEN")
    assert no(c.get(LIB, headers=h("editor"), params={"brand_id": foreign})) == (404, "NOT_FOUND")
    assert no(c.get(LIB, headers=h("editor"), params={"brand_id": foreign, "tenant_id": OTHER})) == (403, "SCOPE_DENIED")
    assert no(c.get(LIB, headers=h("pinned"), params={"brand_id": b})) == (403, "SCOPE_DENIED")
    assert no(c.get(f"{LIB}/assets/{sha}", headers=h("other"), params={"brand_id": foreign})) == (404, "NOT_FOUND")
    hold = {"brand_id": b, "action": "PLACE", "reason": "court order"}
    assert no(c.post(f"{LIB}/assets/{sha}/hold", headers=h("editor"), json=hold)) == (403, "FORBIDDEN")
    assert no(c.post(f"{LIB}/assets/{sha}/hold", headers=h("robot"), json=hold)) == (403, "HUMAN_REQUIRED")
    # a platform administrator reads the client, audited, and changes nothing
    assert no(c.get(LIB, headers=h("super"))) == (422, "CLIENT_REQUIRED")
    adm = {"tenant_id": TN, "brand_id": b}
    assert ok(c.get(LIB, headers=h("super"), params=adm))["total"] == 1
    assert no(c.post(f"{LIB}/uploads/run", headers=h("super"), params={"tenant_id": TN}, json={"brand_id": b})) == \
        (403, "CLIENT_READ_ONLY")
    assert no(c.get(LIB, headers=h("super"), params={"tenant_id": "no-such-client", "brand_id": b})) == (404, "NOT_FOUND")


def test_a_legal_hold_blocks_delete_expiry_and_purge_until_it_is_released(api, db, brand):
    c, root = api
    b = brand()
    sha = upload(c, b, "held")
    reg, place = MediaAssetRegistry(db), {"brand_id": b, "action": "PLACE", "reason": "dispute 12"}
    d = ok(c.post(f"{LIB}/assets/{sha}/hold", headers=h("admin"), json=place))
    assert d["on_hold"] and d["holds"][0]["reason"] == "dispute 12"
    assert no(c.post(f"{LIB}/assets/{sha}/hold", headers=h("admin"), json=place)) == (409, "HOLD_UNCHANGED")
    life = f"/sandbox/v1/creative/assets/{sha}/lifecycle"
    assert no(c.post(life, headers=h("editor"), json={"brand_id": b, "action": "soft_delete"})) == (409, "LEGAL_HOLD")
    from datetime import datetime, timedelta, timezone

    later = datetime.now(timezone.utc) + timedelta(days=4000)
    assert reg.expire_due(TN, b, now=later) == 0
    with pytest.raises(DBAPIError, match="LEGAL_HOLD"), db.scoped(TN, b) as conn:  # the database refuses it as well
        reg._event(conn, uuid.UUID(d["asset_id"]), TN, b, "SOFT_DELETED", "SOFT_DELETED", "m43-admin", True, None)
    ok(c.post(f"{LIB}/assets/{sha}/hold", headers=h("admin"), json={**place, "action": "RELEASE"}))
    assert reg.expire_due(TN, b, now=later) == 1
    assert ok(c.post(life, headers=h("editor"), json={"brand_id": b, "action": "request_purge"}))["asset"]["state"] == \
        "PURGE_PENDING"
    purge = {"brand_id": b, "confirm": sha[:12], "reason": "client asked"}
    assert no(c.post(f"{LIB}/assets/{sha}/purge", headers=h("editor"), json=purge)) == (403, "FORBIDDEN")
    assert no(c.post(f"{LIB}/assets/{sha}/purge", headers=h("admin"), json={**purge, "confirm": "0" * 12})) == \
        (422, "CONFIRMATION_MISMATCH")
    assert ok(c.post(f"{LIB}/assets/{sha}/purge", headers=h("admin"), json=purge))["state"] == "PURGED"
    assert not (root / "store" / TN / b / "objects" / sha[:2] / sha).exists()


def test_a_file_that_cannot_be_removed_is_not_called_removed_and_goes_at_the_next_try(api, brand, db, monkeypatch):
    c, root = api
    b = brand()
    sha, other = upload(c, b, "open elsewhere"), upload(c, b, "not touched")
    file, life, q = root / "store" / TN / b / "objects" / sha[:2] / sha, f"/sandbox/v1/creative/assets/{sha}/lifecycle", {"brand_id": b}
    for action in ("soft_delete", "request_purge"):
        ok(c.post(life, headers=h("editor"), json={**q, "action": action}))
    look = lambda: ok(c.get(f"{LIB}/assets/{sha}", headers=h("admin"), params=q))  # noqa: E731
    purge = lambda: c.post(f"{LIB}/assets/{sha}/purge", headers=h("admin"), json={**q, "confirm": sha[:12], "reason": "client asked"})  # noqa: E731
    real = Path.unlink

    def held(self, *a, **k):  # what Windows does while another program has the file open
        if self.name == sha:
            raise PermissionError(13, "in use")
        return real(self, *a, **k)

    piece = lambda base: c.post("/sandbox/v1/creative/render/thumbnail/compose", headers=h("editor"),  # noqa: E731
                                json={**q, "headline": "Budget basics", "variant": "1:1", "base_asset_sha256": base})
    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", held)
        for _ in range(2):  # the record says purged from the first try on; the answer never does while the file is there
            r = purge()
            assert no(r) == (503, "FILE_NOT_REMOVED") and "still stored" in r.text
            assert file.exists() and (look()["state"], look()["file_left"], look()["removed_at"]) == ("PURGED", True, None)
        assert [x["file_left"] for x in ok(c.get(LIB, headers=h("admin"), params={**q, "state": "PURGED"}))["items"]] == [True]
        assert ok(c.get(life, headers=h("editor"), params=q))["physical_purge"] == "FILE_STILL_STORED"
        assert c.get(f"/sandbox/v1/creative/assets/{sha}/download", headers=h("editor"), params=q).status_code in (403, 404, 409, 410)  # nobody opens it any more
        assert no(piece(sha)) == (410, "ASSET_PURGED") and ok(piece(other))["assets"]  # and no new piece is made from it
        monkeypatch.setattr(remote, "default_db", lambda: db)
        job = RenderContext(store=LocalAssetStore(root / "store"), tenant_id=TN, brand_id=b, as_of="2026-12-28T00:00:00Z")
        for read in (job.store.head, job.store.get):  # every piece that is made inside the API: lab, production page, benchmark
            with pytest.raises(AssetPurged):
                read(TN, b, sha)
            assert read(TN, b, other)
        with pytest.raises(AssetPurged, match="removed for good"):  # nor by the media worker, which has no database to ask
            remote.run_job(job, "delivery_transcode", {"asset_sha256": sha}, input_shas=[sha])
    with monkeypatch.context() as m:  # a storage that does not answer: said, and the list still opens
        m.setattr(LocalAssetStore, "left", lambda *_a: (_ for _ in ()).throw(MediaStoreError("no answer")))
        assert [x["file_left"] for x in ok(c.get(LIB, headers=h("admin"), params={**q, "state": "PURGED"}))["items"]] == [None]
        assert ok(c.get(life, headers=h("editor"), params=q))["physical_purge"] == "STORAGE_NOT_CHECKED"
    done = ok(purge())
    assert (done["state"], done["file_left"]) == ("PURGED", False) and not file.exists()
    assert [e["event"] for e in done["history"]].count("PURGED") == 1
    tries = done["removals"]  # every try has its own line: who, when, removed or not and why; the newest first
    assert [t["removed"] for t in tries] == [True, False, False] and {t["actor_id"] for t in tries} == {"m43-admin"}
    assert tries[0]["why"] is None and "open" in tries[1]["why"] and str(root) not in r.text + str(tries)
    assert done["removed_at"] == tries[0]["created_at"] > tries[1]["created_at"] > tries[2]["created_at"]
    assert ok(c.get(life, headers=h("editor"), params=q))["physical_purge"] == "PURGED_BY_OPERATOR"
    assert no(purge()) == (409, "ILLEGAL_TRANSITION")  # gone is gone
    assert ok(c.get(f"{LIB}/assets/{other}", headers=h("admin"), params=q))["file_left"] is False


def run_row(engine, b: str, media: list[dict], *, decision: str | None, tenant: str = TN, pipeline: str = "static") -> str:
    """A recorded production run with its approval row, as the Central Brain stores them."""
    eid, aid = uuid.uuid4(), uuid.uuid4()
    result = {"run_status": "RUNNING", "state": {"approval_id": str(aid) if decision else None},
              "stages": [{"index": 14, "key": "video_composition", "status": "PASS", "media": media}]}
    with engine.begin() as c:
        if decision:
            c.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, asset_sha256, author_id,"
                           " risk_class, level, decision, source, synthetic) VALUES (:a, :t, :b, 'm43', :h, 'm43-author',"
                           " 'standard', 'sandbox_review', :d, 'SYNTHETIC', true)"),
                      {"a": aid, "t": tenant, "b": b, "h": "b" * 64, "d": decision})
        c.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id,"
                       " idempotency_key, request_sha256, temporal_workflow_id, spec_workflow_id, status, objective, result)"
                       " VALUES (:e, :t, :b, 'm43-author', 'c', :k, :h, :w, 'PROD', 'RUNNING', CAST(:o AS jsonb),"
                       " CAST(:r AS jsonb))"),
                  {"e": eid, "t": tenant, "b": b, "k": f"m43-{eid}", "h": "0" * 64, "w": f"m43-{eid}",
                   "o": json.dumps({"kind": "production_run_b9c", "pipeline": pipeline, "topic": "M43 topic"}),
                   "r": json.dumps(result)})
    return str(eid)


@pytest.mark.parametrize("decision,kept", [("GO", True), ("PENDING", True), ("REJECTED", False)])
def test_a_file_current_content_needs_is_not_deleted(api, db, brand, world, decision, kept):
    c, _ = api
    b = brand()
    sha = upload(c, b, f"in use {decision}")
    run = run_row(world, b, [{"asset_sha256": sha, "role": "static", "mime_type": "image/png"}], decision=decision)
    d = ok(c.get(f"{LIB}/assets/{sha}", headers=h("editor"), params={"brand_id": b}))
    assert d["in_use"] is kept and [u["production_run_id"] for u in d["used_by"]] == ([run] if kept else [])
    r = c.post(f"/sandbox/v1/creative/assets/{sha}/lifecycle", headers=h("editor"),
               json={"brand_id": b, "action": "soft_delete"})
    assert no(r) == (409, "ASSET_IN_USE") if kept else r.status_code == 200, r.text


def test_a_file_names_the_content_it_was_made_for(api, db, brand, world, tmp_path):
    """The library shows a readable name: the title of the run that lists the file or that its provenance names; a file
    without such a record has no content. Finished files come first when asked, and the shown title can be searched."""
    c, _ = api
    b, st = brand(), LocalAssetStore(tmp_path / "work")
    final = add(db, st, b, "static", tag="final")
    run = run_row(world, b, [{"asset_sha256": final, "role": "static", "mime_type": "image/png"}], decision=None)
    layer = add(db, st, b, "layer:chart", tag="layer",
                prov=SYN.model_copy(update={"derived_from": [f"ref:script:production-run:{run}"]}))
    loose = add(db, st, b, None, tag="loose")
    want = {"content_id": f"pr-{run}", "title": "M43 topic", "production_run_id": run}
    d = ok(c.get(LIB, headers=h("editor"), params={"brand_id": b, "sort": "finished"}))["items"]
    assert d[0]["sha256"] == final
    assert {x["sha256"]: x["content"] for x in d} == {final: want, layer: want, loose: None}
    assert ok(c.get(f"{LIB}/assets/{final}", headers=h("editor"), params={"brand_id": b}))["content"] == want
    q = ok(c.get(LIB, headers=h("editor"), params={"brand_id": b, "q": "m43 TOPIC"}))
    assert {x["sha256"] for x in q["items"]} == {final, layer} and q["total"] == 2


def test_approved_run_files_come_into_the_library_and_other_files_do_not(api, brand, world):
    c, root = api
    b = brand()
    final, working, tampered = png("final", 5, 5), png("work", 5, 5), png("real bytes", 5, 5)
    sha = hashlib.sha256(final).hexdigest()
    lost = hashlib.sha256(b"never written").hexdigest()
    media = [{"asset_sha256": sha, "role": "static_creative", "file": "final.png", "mime_type": "image/png"},
             {"asset_sha256": hashlib.sha256(working).hexdigest(), "role": "layer:bg", "file": "work.png"},
             {"asset_sha256": lost, "role": "thumbnail", "file": "lost.png"},
             {"asset_sha256": "c" * 64, "role": "slide_1", "file": "tampered.png"},
             {"asset_sha256": "d" * 64, "role": "slide_2", "file": "../final.png"},
             {"asset_sha256": "e" * 64, "role": "video", "file": "real.mp4", "synthetic": False}]
    run = run_row(world, b, media, decision="GO")
    d = root / "runs" / run / "static" / "artifacts" / "media"
    d.mkdir(parents=True)
    for n, data in (("final.png", final), ("work.png", working), ("tampered.png", tampered)):
        (d / n).write_bytes(data)
    out = ok(c.post(f"{LIB}/uploads/run", headers=h("editor"), json={"brand_id": b}))
    assert out["collected"] == 1 and out["managed_store"] is False and out["unregistered_real"] == ["e" * 64]
    assert out["missing_files"] == sorted([lost, "c" * 64, "d" * 64])
    a = ok(c.get(LIB, headers=h("editor"), params={"brand_id": b}))["items"]
    assert [(x["sha256"], x["asset_role"], x["synthetic"], x["in_use"]) for x in a] == [(sha, "static_creative", True, True)]
    v = ok(c.get(f"{LIB}/assets/{sha}", headers=h("editor"), params={"brand_id": b}))["versions"]
    assert [(x["version"], x["production_run_id"], x["current"]) for x in v] == [(1, run, True)]


def test_usage_and_duplicates_per_client(api, db, brand):
    c, _ = api
    b1, b2, empty = brand(), brand(), brand()
    one = upload(c, b1, "shared logo", w=9)
    assert upload(c, b2, "shared logo", w=9) == one
    again = ok(c.post("/sandbox/v1/creative/assets", headers=h("editor"), params={"brand_id": b1, "label": "again"},
                      content=png("shared logo", 9, 9)), 201)
    assert again["duplicate"] is True  # the same bytes in one brand: the first file answers
    size = len(png("shared logo", 9, 9))
    u = {x["brand_id"]: x for x in ok(c.get(f"{LIB}/usage", headers=h("editor")))["brands"]}
    assert u[b1]["total"] == {"files": 1, "bytes": size} and u[b1]["managed"] == {"files": 0, "bytes": None}
    assert u[empty]["total"] == {"files": 0, "bytes": None} and u[empty]["managed_usage"] is None  # not reported
    dup = next(x for x in ok(c.get(f"{LIB}/duplicates", headers=h("editor"), params={"limit": 100}))["items"]
               if x["sha256"] == one)
    assert {x["brand_id"] for x in dup["copies"]} == {b1, b2} and dup["extra_bytes"] == size
    mine = ok(c.get(f"{LIB}/duplicates", headers=h("pinned")))  # one brand in scope: nothing to compare with
    assert mine["items"] == [] and mine["extra_bytes"] is None and mine["brands_compared"] == 1


def test_reconcile_reports_both_directions_and_registers_found_files(api, brand):
    c, root = api
    b = brand()
    sha, st = upload(c, b, "will vanish"), LocalAssetStore(root / "store")
    st.delete(TN, b, sha)
    found = st.put(TN, b, png("orphan"), SYN, label="orphan").sha256
    r = ok(c.get(f"{LIB}/reconcile", headers=h("editor"), params={"brand_id": b}))
    assert [x["sha256"] for x in r["missing_files"]] == [sha] and [x["sha256"] for x in r["unregistered_files"]] == [found]
    assert r["repairs_made"] == 0
    assert no(c.post(f"{LIB}/register-found", headers=h("robot"), json={"brand_id": b})) == (403, "HUMAN_REQUIRED")
    assert ok(c.post(f"{LIB}/register-found", headers=h("editor"), json={"brand_id": b})) == {"registered": 1}
    assert ok(c.get(f"{LIB}/reconcile", headers=h("editor"), params={"brand_id": b}))["unregistered_files_total"] == 0


def test_store_health_names_the_refusal_and_contacts_nobody(api, monkeypatch, tmp_path):
    c, _ = api
    s = ok(c.get(f"{LIB}/store", headers=h("editor")))
    assert (s["backend"], s["managed_state"], s["provider_contacted"]) == ("local", "NOT_SELECTED", False)
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps(LB.store_settings().model_dump(mode="json", by_alias=True)), encoding="utf-8")
    for k, v in {"BN_MEDIA_STORE_BACKEND": "cloudinary", cs.CONFIG_ENV: str(cfg), **ENV}.items():
        monkeypatch.setenv(k, v)
    s = ok(c.get(f"{LIB}/store", headers=h("editor")))
    assert s["managed_state"] == "REFUSED" and s["codes"] and not any(v in json.dumps(s) for v in ENV.values())


# ---- migration 0048 -------------------------------------------------------------------------------------------------
def test_0048_round_trip_guards_and_refuses_to_drop_records(downgradable, settings, db, world, brand, tmp_path):
    prev = "0047_intelligence_operations"
    b, st = brand(), LocalAssetStore(tmp_path / "s")
    sha = add(db, st, b, "video")
    aid = uuid.UUID(MediaAssetRegistry(db).get(TN, b, sha)["asset_id"])
    put = text("INSERT INTO media_asset_holds (hold_event_id, asset_id, tenant_id, brand_id, action, reason, actor_id,"
               " actor_human) VALUES (:h, :a, :t, :b, :x, 'migration test', 'm43', :hu)")
    row = {"a": aid, "t": TN, "b": b, "x": "PLACE", "hu": True}
    with pytest.raises(DBAPIError, match="ILLEGAL_HOLD"), db.scoped(TN, b) as c:
        c.execute(put, {**row, "h": uuid.uuid4(), "x": "RELEASE"})
    with pytest.raises(DBAPIError, match="actor_human"), db.scoped(TN, b) as c:
        c.execute(put, {**row, "h": uuid.uuid4(), "hu": False})
    with db.scoped(TN, b) as c:
        c.execute(put, {**row, "h": uuid.uuid4()})
    with pytest.raises(DBAPIError) as e, db.scoped(TN, b) as c:
        c.execute(text("DELETE FROM media_asset_holds"))
    assert e.value.orig.sqlstate == "42501"
    with db.scoped(OTHER, b) as c:  # another client sees nothing
        assert c.execute(text("SELECT count(*) FROM media_asset_holds")).scalar() == 0
    try:
        with pytest.raises(Exception, match="MEDIA_LIBRARY_ROWS_PRESENT"):
            _alembic("downgrade", prev)
        assert bootstrap.current_revision(settings) == SCHEMA_REVISION
        with world.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            for t in ("media_upload_tasks", "media_asset_holds", "client_content_requests"):
                c.execute(text(f"DELETE FROM {t}"))
        _alembic("downgrade", prev)
        with world.connect() as c:
            assert c.execute(text("SELECT to_regclass('content_index')")).scalar() is None
            assert "LEGAL_HOLD" not in c.execute(text(
                "SELECT prosrc FROM pg_proc WHERE proname = 'media_asset_events_guard'")).scalar()
    finally:
        _alembic("upgrade", "head")
    assert bootstrap.current_revision(settings) == SCHEMA_REVISION
    with world.connect() as c:  # existing runs are queued for the first index build
        runs = c.execute(text("SELECT count(*) FROM brain_executions WHERE objective->>'kind' = 'production_run_b9c'"))
        n = runs.scalar_one()
        # each of them at least once: a run whose film was made later is told again by 0123
        assert c.execute(text("SELECT count(*) FROM brain_executions r WHERE r.objective->>'kind' = 'production_run_b9c' AND EXISTS (SELECT 1 FROM"
                              " content_index_dirty d WHERE d.kind = 'run' AND d.tenant_id = r.tenant_id AND d.ref = r.execution_id::text)")).scalar_one() == n > 0
    assert MediaAssetRegistry(db).get(TN, b, sha)["asset_role"] is None  # dropped with the column, never guessed
    with pytest.raises(LifecycleError):
        MediaAssetRegistry(db).transition(TN, b, sha, "restore", actor_id="m43", actor_human=True)
