"""Home lane C (2026-12-21): the production-run API exposes the content pipeline (15 stages), per-stage timing / refs /
errors / cost bounds, the output package, generated assets, the approval status and the estimated provider cost.

DB-backed (disposable DB + throwaway Temporal via ``./dev.sh test backend``); mock mode only; brand-homec inserted
here. Additive fields only: every pre-existing field keeps its value and type (backwards compatible).
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.production_package import PIPELINE_STAGES
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1

B, P = "brand-homec", "prop-homec-std"
PIPES = ["whatsapp", "shorts", "longform", "static", "carousel"]
FRAMES = {"whatsapp": ("1080x1080", "1024x1024"), "static": ("1080x1080", "1024x1024"),
          "carousel": ("1080x1080", "1024x1024"), "shorts": ("1080x1920", "1024x1536"),
          "longform": ("1280x720", "1536x1024")}


def _h(tok: str, idem: str | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {tok}"}
    if idem:
        h["Idempotency-Key"] = idem
    return h


@pytest.fixture(scope="module")
def env(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("homec-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("homec-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("homec-cfg") / "absent.json"))
    pr = inprocess.principals(T1, B, P, "thc")
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=B, property_id=P)
    with inprocess.build_client(settings, db, pr.table) as c:
        yield {"c": c, "pr": pr, "admin": admin_engine}
    mp.undo()


@pytest.fixture(scope="module")
def runs(env):
    c, a = env["c"], env["pr"].author.token
    out = {}
    for i, key in enumerate(PIPES):
        body = {"brand_id": B, "property_id": P, "pipeline": key,
                "planned_date": (date.today() + timedelta(days=210 + i)).isoformat()}
        r = c.post("/sandbox/v1/production/runs", headers=_h(a, f"homec-{key}"), json=body)
        assert r.status_code == 202, r.text
        out[key] = r.json()
        if out[key]["run_status"] != "AWAITING_APPROVAL":
            pytest.fail("\n".join(f"{s['index']} {s['status']} {s['reason'][:400]}" for s in out[key]["stages"]
                                   if s["status"] not in ("PASS", "PENDING")), pytrace=False)
    return out


@pytest.mark.parametrize("key", PIPES)
def test_run_exposes_the_fifteen_stage_content_pipeline(runs, key):
    v = runs[key]
    ps = v["pipeline_stages"]
    assert [s["key"] for s in ps] == [k for _, k, _, _ in PIPELINE_STAGES] and len(ps) == 15
    by = {s["key"]: s for s in ps}
    assert by["human_approval"]["status"] == "WAITING" and by["scheduling_preparation"]["status"] == "PENDING"
    assert by["research"]["status"] in ("PASS", "HELD") and by["research"]["duration_ms"] is not None
    if key in ("whatsapp", "static", "carousel"):
        assert by["subtitles"]["status"] == "NOT_APPLICABLE"
    else:
        assert by["subtitles"]["status"] in ("PASS", "HELD") and by["subtitles"]["package_items"]
    assert all(s["synthetic"] is True and s["real_spent_microcredits"] == 0 for s in ps)
    # pre-existing fields unchanged (backwards compatible)
    assert len(v["stages"]) == 19 and v["run_status"] == "AWAITING_APPROVAL" and v["published"] is False
    assert v["activity"]["phase"] == "waiting_for_human"


@pytest.mark.parametrize("key", PIPES)
def test_every_finished_stage_records_timing_refs_errors_and_a_cost_bound(runs, key):
    for s in runs[key]["stages"]:
        if s["status"] in ("PENDING",):
            assert s["duration_ms"] is None and s["cost"] == {}
            continue
        assert isinstance(s["duration_ms"], int) and s["duration_ms"] >= 0, s["key"]
        assert s["cost"]["synthetic"] is True and s["cost"]["real_requests"] == 0
        assert s["cost"]["real_spent_microcredits"] == 0
        assert s["cost"]["bound_status"] in ("NO_PROVIDER_CALL", "MOCK_ZERO_COST")
        if s["status"] in ("HELD", "FAILED", "BLOCKED"):
            assert s["error"]["code"] and s["error"]["recoverable"] is True and s["error"]["recovery"]
        else:
            assert s["error"] is None
        assert all(isinstance(x, str) for x in s["inputs"] + s["outputs"])
    st = {s["key"]: s for s in runs[key]["stages"]}
    assert "stage:creative_direction" in st["image_generation"]["inputs"]
    assert set(st["video_composition"]["artifacts"]) <= set(st["video_composition"]["outputs"])


@pytest.mark.parametrize("key", PIPES)
def test_g1_provider_size_is_requested_and_g3_composition_is_honest(runs, key):
    st = {s["key"]: s for s in runs[key]["stages"]}
    ev = st["image_generation"]["evidence"]
    assert (ev["delivery_frame"], ev["provider_size"]) == FRAMES[key]
    comp = st["video_composition"]["evidence"]["provider_image_composition"]
    assert comp["status"] == "NOT_APPLICABLE"  # mock reference: never composed as pixels
    assert st["image_generation"]["cost"]["provider_requests"] == 1


@pytest.mark.parametrize("key", PIPES)
def test_package_assets_approval_and_cost_estimate(runs, key):
    v = runs[key]
    pk = v["package"]
    assert pk is not None and pk["content_type"] == key and pk["synthetic"] is True and pk["publish"] == "BLOCKED"
    assert pk["approval"] == "PENDING_INDEPENDENT_HUMAN" and isinstance(pk["complete"], bool)
    assert set(pk["missing"]) | set(pk["failing"]) == {i["key"] for i in pk["items"]
                                                         if i["required"] and not i["ok"]}
    if pk["complete"] is False:
        qc = {s["key"]: s for s in v["pipeline_stages"]}["quality_checks"]
        assert qc["status"] == "HELD"  # an incomplete package is visible, never hidden
    assert v["assets"] and all(a["publish"] in ("BLOCKED", None) for a in v["assets"])
    assert all(a["synthetic"] is True for a in v["assets"])
    ap = v["approval"]
    assert ap["status"] == "WAITING" and ap["approval_id"] == v["waiting_for"]["approval_id"]
    assert ap["decided_by_this_run"] is False and ap["endpoint"].endswith("/decision")
    ce = v["cost_estimate"]
    assert ce["real_requests"] == 0 and ce["real_spent_microcredits"] == 0 and ce["real_spend_authorized"] is False
    assert ce["provider_requests"] >= 1 and ce["mock_requests"] == ce["provider_requests"]
    assert ce["real_rate_status"] == "UNKNOWN_PENDING_OWNER_RATES" and ce["per_stage"]
    assert v["errors"] == [s["error"] for s in v["stages"] if s["error"]]


def test_video_packages_carry_subtitles_metadata_and_thumbnails(runs):
    for key in ("shorts", "longform"):
        items = {i["key"]: i for i in runs[key]["package"]["items"]}
        for k in ("video", "subtitles_srt", "subtitles_vtt", "metadata_title", "metadata_description", "thumbnail"):
            assert items[k]["present"], (key, k, items[k])
    assert "chapters" in {i["key"] for i in runs["longform"]["package"]["items"]}
    wa = {i["key"]: i for i in runs["whatsapp"]["package"]["items"]}
    assert wa["message_text"]["present"] and wa["image_card"]["present"]


def test_connected_carousel_package_carries_its_sequence_manifest(runs):
    """Home integration: the creative render stores slides only, so the run writes the W10 sequence manifest from the
    rendered slide order and hashes (synthetic, publish BLOCKED); the package item is then present."""
    v = runs["carousel"]
    items = {i["key"]: i for i in v["package"]["items"]}
    assert items["sequence_manifest"]["present"], items["sequence_manifest"]
    s14 = {s["index"]: s for s in v["stages"]}[14]
    man = s14["evidence"]["sequence_manifest"]
    slides = [a for a in v["assets"] if str(a["role"]).startswith("slide_")]
    assert man["slides"] == len(slides) >= 3 and man["synthetic"] is True
    m = [a for a in v["assets"] if a["role"] == "sequence_manifest"]
    assert len(m) == 1 and m[0]["asset_sha256"] == man["sha256"] and m[0]["publish"] == "BLOCKED"


def test_list_and_get_carry_the_new_fields(env, runs):
    c, a = env["c"], env["pr"].author.token
    items = c.get("/sandbox/v1/production/runs", headers=_h(a)).json()["items"]
    mine = {i["run_id"]: i for i in items}
    for key, v in runs.items():
        assert mine[v["run_id"]]["package_complete"] == v["package"]["complete"]
        g = c.get(f"/sandbox/v1/production/runs/{v['run_id']}", headers=_h(a)).json()
        assert g["pipeline_stages"] == v["pipeline_stages"] and g["cost_estimate"] == v["cost_estimate"]


def test_no_real_provider_request_and_nothing_published(env, runs):
    with env["admin"].connect() as conn:
        real = conn.execute(text("SELECT count(*) FROM provider_requests WHERE brand_id=:b AND provider_id<>'mock'"),
                            {"b": B}).scalar_one()
    assert real == 0
    assert all(v["published"] is False and v["real_spend_authorized"] is False for v in runs.values())


def test_approval_view_follows_the_independent_decision(env, runs):
    c, pr = env["c"], env["pr"]
    v = runs["static"]
    aid = v["approval"]["approval_id"]
    items = c.get("/sandbox/v1/approvals", headers=_h(pr.approver.token)).json()["items"]
    item = next(i for i in items if i["approval_id"] == aid)
    r = c.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(pr.approver.token, f"d-{uuid.uuid4()}"),
               json={"decision": "approve", "asset_hash": item["asset_hash"], "note": "home-c synthetic approver"})
    assert r.status_code in (200, 201), r.text
    after = c.post(f"/sandbox/v1/production/runs/{v['run_id']}/advance", headers=_h(pr.author.token), json={}).json()
    ap = after["approval"]
    assert ap["status"] == "PASS" and ap["decision"] == "GO" and ap["decided_by_this_run"] is False
    by = {s["key"]: s for s in after["pipeline_stages"]}
    assert by["human_approval"]["status"] == "PASS" and by["scheduling_preparation"]["status"] in ("PASS", "HELD")


def test_a_held_stage_is_visible_with_its_code_and_recovery(env, runs):
    """A topic the approved knowledge does not support: the claims review HOLDS stage 5 and every later stage that
    needs its output is BLOCKED; each carries a coded error with its recovery path, and the pipeline view shows it."""
    c, a = env["c"], env["pr"].author.token
    body = {"brand_id": B, "property_id": P, "pipeline": "whatsapp", "topic": "Budgeting basics part 1",
            "planned_date": (date.today() + timedelta(days=260)).isoformat()}
    v = c.post("/sandbox/v1/production/runs", headers=_h(a, "homec-held"), json=body).json()
    assert v["run_status"] == "COMPLETED_WITH_HOLDS" and v["status"] == "HELD"
    st = {s["index"]: s for s in v["stages"]}
    assert st[5]["status"] == "HELD" and st[5]["error"]["status"] == "HELD" and st[5]["error"]["recoverable"]
    assert all(st[i]["status"] == "BLOCKED" and st[i]["error"]["code"] == "UPSTREAM_MISSING" for i in range(6, 15))
    by = {s["key"]: s for s in v["pipeline_stages"]}
    assert by["editorial_brief"]["status"] == "HELD" and by["editorial_brief"]["errors"]
    assert by["rendering"]["status"] == "BLOCKED" and by["quality_checks"]["status"] == "BLOCKED"
    assert v["package"] is None and len(v["errors"]) >= 10
    rec = c.post(f"/sandbox/v1/production/runs/{v['run_id']}/recovery", headers=_h(a, "homec-rec"), json={})
    assert rec.status_code in (202, 409)  # W24 assessment when a generation execution exists; never a retry here
