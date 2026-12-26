"""Mission 43: a production run's finished media are made by the creative engine (DB-backed, real local render)."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1

B, P = "brand-m43pd", "prop-m43pd-std"
ASKED = {"youtube_thumbnail": "static", "social_static": "static"}  # pictures: a video takes minutes (``order`` covers them)


def _brand(want: str) -> str:
    return f"{B}-{want.replace('_', '-')}"


@pytest.fixture(scope="module")
def env(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_DESIGN", "engine")
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("pd-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("pd-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("pd-cfg") / "absent.json"))
    pr = inprocess.principals(T1, B, P, "t43pd")
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=B, property_id=P)
    asked = {}
    for i, want in enumerate(ASKED):
        b = _brand(want)
        asked[b] = inprocess.principals(T1, b, f"{b}-std", f"t43pd{i}")
        inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=b, property_id=f"{b}-std")
    with inprocess.build_client(settings, db, {**pr.table, **{k: v for x in asked.values() for k, v in x.table.items()}}) as c:
        yield {"c": c, "pr": pr, "asked": asked}
    mp.undo()


def _h(tok, idem=None):
    return {"Authorization": f"Bearer {tok}", **({"Idempotency-Key": idem} if idem else {})}


def _run(env, key, day):
    r = env["c"].post("/sandbox/v1/production/runs", headers=_h(env["pr"].author.token, f"pd-{key}"),
                      json={"brand_id": B, "property_id": P, "pipeline": key,
                            "planned_date": (date.today() + timedelta(days=day)).isoformat()})
    assert r.status_code in (200, 202), r.text  # 200: the same request again
    v = r.json()
    return v, {s["index"]: s for s in v["stages"]}


@pytest.mark.parametrize("key,day,roles", [("carousel", 210, {"slide_1", "slide_2", "slide_3"}),
                                           ("shorts", 211, {"video", "srt", "vtt"})])
def test_the_run_is_designed_inspected_registered_and_then_waits_for_approval(env, db, key, day, roles):
    v, st = _run(env, key, day)
    s14 = st[14]
    design = s14["evidence"]["design"]
    assert design["status"] == "MADE" and design["holds"] == [], (s14["status"], s14["reason"], design)
    assert design["score"] >= 85 and s14["evidence"]["renderer"] == "creative_engine"
    files = {f["role"]: f for f in s14["evidence"]["bundles"][0]["files"]}
    assert roles <= set(files) and all(f["sha256_verified"] and f["publish"] == "BLOCKED" for f in files.values())
    main = files["video" if key == "shorts" else "slide_1"]
    assert (main["width"], main["height"]) == ((1080, 1920) if key == "shorts" else (1080, 1080))
    assert v["run_status"] == "AWAITING_APPROVAL"
    # finished and reviewable, but said to be a fixture everywhere, without a quality for publication
    assert design["media_origin"] == "TEST_FIXTURE" and design["publication_score"] is None
    assert any(n.startswith("test fixture, never publishable") for n in design["notes"])
    assert "not applicable" in s14["reason"] and "/100" not in s14["reason"]
    assert all(f["synthetic"] for f in files.values())
    _never_publishable(env, db, main)
    with db.scoped(T1, B) as conn:  # the finished pieces are in the brand's media library
        n = conn.execute(text("SELECT count(*) FROM media_assets WHERE brand_id=:b AND sha256 = ANY(:s)"),
                         {"b": B, "s": [f["sha256"] for f in files.values()]}).scalar()
    assert n == len(files)


def _never_publishable(env, db, file):
    """The mark is in the picture, and both rights and lifecycle refuse the file, whatever a person decides."""
    import io

    from PIL import Image

    from brain_nexus.media import lifecycle, rights_records
    from brain_nexus.media.media_jobs import job_store

    if file["mime_type"] == "image/png":
        im = Image.open(io.BytesIO(job_store(db=db).get(T1, B, file["sha256"]))).convert("RGB")
        assert all(p[0] > 150 and p[1] < 70 and p[2] < 70 for p in (im.getpixel((x, 2)) for x in (3, im.width // 2, im.width - 4)))
    with db.scoped(T1, B) as conn:
        rights = rights_records.effective(conn, T1, B, file["sha256"])
    assert rights["status"] == "BLOCKED" and any("never publishable" in r for r in rights["reasons"])
    asset = {"rights_status": "CLEARED_PENDING_HUMAN", "license_status": "CLEARED", "synthetic": file["synthetic"],
             "state": "ACTIVE", "expired_by_date": False}
    assert not lifecycle.publish_eligibility(asset, rights={"status": "CLEARED", "reasons": []})["eligible"]


def test_nobody_approves_a_piece_whose_media_is_still_being_made(env, db):
    c, ap = env["c"], env["pr"].approver.token
    v, _ = _run(env, "carousel", 210)  # the same request: the stored run
    aid, rid = v["waiting_for"]["approval_id"], v["run_id"]

    def stage(status):
        with db.scoped(T1, B) as conn:
            conn.execute(text("UPDATE brain_executions SET result=jsonb_set(result, '{stages,13,status}',"
                              " to_jsonb(CAST(:s AS text))) WHERE execution_id=:e"), {"s": status, "e": rid})

    item = next(i for i in c.get("/sandbox/v1/approvals", headers=_h(ap)).json()["items"] if i["approval_id"] == aid)

    def approve():
        return c.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(ap, f"d-{uuid.uuid4()}"),
                      json={"decision": "approve", "asset_hash": item["asset_hash"], "note": "synthetic"})

    stage("PENDING")
    r = approve()
    assert r.status_code == 409 and r.json()["error_code"] == "CONTENT_NOT_FINISHED", r.text
    stage("PASS")
    assert approve().status_code == 200


@pytest.mark.parametrize("want,key", list(ASKED.items()))
def test_a_simulated_run_makes_the_format_it_was_asked_for(env, want, key):
    """A brand each: a channel plans one topic only once. Whether its layout passes the design check is not asked here."""
    brand = _brand(want)
    r = env["c"].post("/sandbox/v1/production/runs", headers=_h(env["asked"][brand].author.token, f"pd-ask-{want}"),
                      json={"brand_id": brand, "property_id": f"{brand}-std", "pipeline": key, "design": {"format": want},
                            "planned_date": (date.today() + timedelta(days=230)).isoformat()})
    assert r.status_code in (200, 202), r.text
    s14 = next(s for s in r.json()["stages"] if s["index"] == 14)
    design = s14["evidence"].get("design") or {}
    assert (design.get("status"), design.get("format")) == ("MADE", want), (s14["status"], s14["reason"], design)
