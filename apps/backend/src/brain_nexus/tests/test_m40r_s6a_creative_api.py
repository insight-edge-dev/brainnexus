"""Mission 40 recovery S6A: the RC4 creative format variants over the Central Brain executions API (DB-backed;
sandbox, pre-T00).

One brand of its own (``brand-s6a``, inserted here) holds the synthetic seed pack, the synthetic visual style and
four fuller synthetic knowledge items, so every W08/W09/W10 plan runs to a pending human approval. Each variant
format selects exactly one step's variant capability; the run goes through the real service (context, planner,
plan validation, StepEngine gates, synthetic receipts, approval request) and the variant's sealed output is the one
the downstream steps and the approved payload bind. The two media placements run behind the creative render API
(tiny local renders, FFmpeg dev-only). Nothing is uploaded, approved or published.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain import seed_knowledge as seed
from brain_nexus.agents.central_brain.m40r_s6a_formats import BY_FORMAT
from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.media.render import engine as render_engine
from brain_nexus.media.render import samples
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, principal

B = "brand-s6a"
PUB = secrets.token_urlsafe(32)
TABLE = {**TOKEN_TABLE, PUB: {"actor_id": "actor-s6a-pub", "roles": ["publisher"], "tenant_id": T1, "brand_id": B}}
H = {"Authorization": f"Bearer {PUB}"}
OBJ = "Create an educational explainer on basic risk management in forex trading"
SRC = "manual:s6a-test (synthetic; not client data)"
FULLER = (  # synthetic, general educational statements: no prices, figures, predictions or signals
    ("Risk management in practice",
     "Risk management means deciding in advance how much of your account you are prepared to lose on a single "
     "trade, and writing that limit down before you open any position at all."),
    ("Placing a stop-loss",
     "A stop-loss order closes a position at a pre-set level to limit a loss. Place it where your trade idea is "
     "proven wrong, not at a distance chosen only to feel comfortable."),
    ("Leverage in practice",
     "Leverage increases both potential gains and potential losses. A small move against a highly leveraged "
     "position can remove a large share of the account in a short time."),
    ("Sizing each position",
     "Position sizing links the distance to your stop-loss with the amount you are willing to risk, so every "
     "trade risks a similar, planned share of the account balance."),
)
M = "/sandbox/v1/creative"
needs_ffmpeg = pytest.mark.skipif(render_engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")
DEFAULT = {"W08": ["C058", "C022", "C052", "C031", "C056", "C027", "C039"],
           "W09": ["C021", "C022", "C051", "C031", "C056", "C027", "C039"],
           "W10": ["C023", "C026", "C024", "C033", "C036", "C034"]}


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand S6A (creative variant tests)') "
                       "ON CONFLICT DO NOTHING"), {"b": B, "t": T1})
    mem = BrandMemory(db)
    ed = principal(actor=f"editor-{B}", roles=("brand_editor",), brand=B, prop=None, human=True)
    for kind, title, content, tags in seed.ITEMS + seed.VISUAL_ITEMS:
        mem.add_knowledge(ed, B, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)
    for title, content in FULLER:
        mem.add_knowledge(ed, B, kind="knowledge", title=title, content=content, source_ref=SRC, tags=seed.FOREX_TAGS)
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _post(client, platform: str, fmt: str) -> dict:
    r = client.post("/sandbox/v1/brain/executions", headers={**H, **_idem()},
                    json={"objective": OBJ, "brand_id": B, "platform": platform, "channel_id": f"{B}-{platform}-1",
                          "format": fmt})
    assert r.status_code == 202, r.text
    g = client.get(f"/sandbox/v1/brain/executions/{r.json()['execution_id']}", headers=H)
    assert g.status_code == 200, g.text
    return g.json()


def _variant(client, platform: str, fmt: str) -> tuple[dict, dict]:
    """Runs the variant format to the human approval; checks the variant step, its gates and its receipt."""
    v = BY_FORMAT[fmt]
    x = _post(client, platform, fmt)
    assert x["status"] == "AWAITING_APPROVAL" and x["approval_id"], (fmt, x["status"], x.get("failure"))
    want = [v.capability_id if i == v.step - 1 else c for i, c in enumerate(DEFAULT[v.workflow_id])]
    assert x["spec_workflow_id"] == v.workflow_id and [s["capability_id"] for s in x["steps"]] == want, fmt
    step = x["steps"][v.step - 1]
    assert step["role_id"] == v.role_id and step["status"] in ("COMPLETED", "DRAFT", "NEEDS_REVIEW"), step
    plan_step = x["plan"]["steps"][v.step - 1]
    assert (plan_step["role_id"], plan_step["capability_id"]) == (v.role_id, v.capability_id)
    assert any(f"exact spec mapping ({v.role_id}, {v.capability_id}, {v.workflow_id})" in b
               for b in plan_step["routing"]["selected_because"])
    for s, ps in zip(x["steps"], x["plan"]["steps"], strict=True):  # tools stay inside each step's allowlist
        assert set(s["tools_used"]) <= set(ps["allowed_tools"]), s["step_id"]
    assert not any(p["role_id"] == "A29" for p in x["plan"]["steps"])  # no publishing role in the plan
    ev = [e for e in x["events"] if e["kind"] == "step" and e["step_id"] == step["step_id"]]
    assert ev and all(e["payload"]["evidence"]["synthetic"] is True for e in ev)  # synthetic receipt, never real
    res = x["result"]
    assert res["synthetic"] is True and res["approval_level"] == "L4_qualified_human"
    fv = res["media"]["format_variant"]
    assert (fv["format"], fv["capability_id"], fv["variant_of"], fv["step"]) == (fmt, v.capability_id,
                                                                                 v.default_capability_id, v.step)
    return x, step["output"]


def _payload_binds(x: dict, sha: str) -> None:
    assert len(sha) == 64 and sha in x["result"]["payload"]  # the human approves the exact hash


def _review(x: dict) -> dict:
    return x["steps"][-1]["output"]


# ---- W09 / W08 step 2: A18 C023 visual identity -------------------------------------------------------------------
def test_w09_brand_identity_runs_to_approval(client):
    x, out = _variant(client, "youtube", "short_video_brand_identity")
    vi = out["visual_identity"]
    assert vi["palette"]["primary"] == "#0B3C5D" and vi["defaulted_roles"] == [] and vi["typeface"] == "Inter"
    assert all(out["checks"][k] for k in out["checks"] if k.startswith("identity_"))
    assert [p["shot_id"] for p in vi["shots"]] == [s["shot_id"] for s in out["shots"]]
    assert x["result"]["media"]["assets"]["storyboard"] == out["storyboard_sha256"]
    _payload_binds(x, out["storyboard_sha256"])
    assert x["steps"][2]["output"]["source_storyboard_sha256"] == out["storyboard_sha256"]  # the cut consumed it
    assert x["result"]["media"]["format_variant"]["palette_from_brand"] is True


def test_w08_brand_identity_runs_to_approval(client):
    x, out = _variant(client, "youtube", "long_video_brand_identity")
    assert out["frame"] == {"width": 1920, "height": 1080} and out["visual_identity"]["defaulted_roles"] == []
    assert all(out["checks"].values())
    _payload_binds(x, out["storyboard_sha256"])
    assert x["steps"][2]["output"]["source_storyboard_sha256"] == out["storyboard_sha256"]
    assert x["result"]["media"]["duration_s"] > 60 and len(x["result"]["media"]["chapters"]) >= 3


# ---- W09 / W08 step 5: A20 C024 original graphic cover ------------------------------------------------------------
def test_w09_graphic_cover_runs_to_approval(client):
    x, out = _variant(client, "youtube", "short_video_graphic_cover")
    g = out["graphic"]
    assert all(g["checks"].values()) and g["canvas"] == {"width": 1080, "height": 1920}
    assert out["image_spec"]["layout"] == "original_graphic_cover"
    assert x["result"]["media"]["assets"]["cover"] == out["cover_sha256"]
    _payload_binds(x, out["cover_sha256"])
    sel = next(v for v in out["variants"] if v["variant_id"] == out["selected_variant_id"])
    assert x["result"]["media"]["cover_headline"] == sel["headline"]


def test_w08_graphic_thumbnail_runs_to_approval(client):
    x, out = _variant(client, "youtube", "long_video_graphic_thumbnail")
    g = out["graphic"]
    assert all(g["checks"].values()) and g["canvas"] == {"width": 1280, "height": 720}
    _payload_binds(x, out["cover_sha256"])
    assert x["result"]["media"]["format_variant"]["graphic_sha256"] == out["graphic_sha256"]


# ---- W09 / W08 step 7: A22 C033 accessibility review on top of the C039 inspection ---------------------------------
def test_w09_accessibility_review_runs_to_approval(client):
    x, out = _variant(client, "youtube", "short_video_accessibility_review")
    rv = out["accessibility_review"]
    assert all(rv["checks"].values()) and rv["metrics"]["cues"] == x["result"]["media"]["caption_cues"]
    assert out["decision"] == "HOLD_FOR_HUMAN_APPROVAL" and out["defects"] == []
    assert out["asset_sha256"] == hashlib.sha256(x["result"]["payload"].encode("utf-8")).hexdigest()
    assert out["claims_pipeline"] is not None and x["result"]["claims_pipeline"] is not None  # same review inputs
    assert any(f["rule"] == "accessibility_needs_real_render" for f in out["findings"])


def test_w08_accessibility_review_runs_to_approval(client):
    x, out = _variant(client, "youtube", "long_video_accessibility_review")
    rv = out["accessibility_review"]
    assert all(rv["checks"].values()) and rv["profile_id"] == "sandbox.youtube_longform.v1"
    assert out["decision"] == "HOLD_FOR_HUMAN_APPROVAL" and out["claims_pipeline"] is not None
    assert out["asset_sha256"] == hashlib.sha256(x["result"]["payload"].encode("utf-8")).hexdigest()


# ---- W08 step 3: A19 C051 Shorts cut-down of the long-form master --------------------------------------------------
def test_w08_shorts_cutdown_runs_to_approval(client):
    x, out = _variant(client, "youtube", "long_video_shorts_cutdown")
    cut = out["shorts_cutdown"]
    assert all(cut["checks"].values()) and 0 < cut["duration_s"] <= 60 and cut["aspect"] == "9:16"
    assert out["duration_s"] > 60 and out["chapter_markers"]  # the long-form master itself is unchanged
    assert x["result"]["media"]["assets"]["render_manifest"] == out["manifest_sha256"]
    _payload_binds(x, out["manifest_sha256"])
    assert x["result"]["media"]["format_variant"]["cutdown_sha256"] == cut["cutdown_sha256"]


# ---- W10 step 1: A18 C022 carousel storyboard ----------------------------------------------------------------------
def test_w10_carousel_storyboard_runs_to_approval(client):
    x, out = _variant(client, "whatsapp", "carousel_storyboard")
    sb = out["storyboard"]
    media = x["result"]["media"]
    assert all(sb["checks"].values()) and sb["frame_count"] == len(media["slides"]) >= 3
    assert [f["frame_no"] for f in sb["frames"]] == [s["slide_no"] for s in media["slides"]]
    assert media["format"] == "carousel" and media["concept_id"] == out["concept_id"]
    assert _review(x)["version_pins"]["concept_sha256"] == out["concept_sha256"]  # the review pins the storyboard
    assert _review(x)["decision"] == "HOLD_FOR_HUMAN_APPROVAL"


# ---- W10 step 3: A20 C056 controlled cover variants -----------------------------------------------------------------
def test_w10_cover_variants_run_to_approval(client):
    x, out = _variant(client, "youtube", "carousel_cover_variants")
    media = x["result"]["media"]
    assert out["selected_cover_variant_id"] and all(out["checks"].values())
    assert media["assets"][0]["spec_sha256"] == out["layouts"][0]["layout_sha256"]
    _payload_binds(x, out["layouts"][0]["layout_sha256"])
    assert media["design_sha256"] == out["design_sha256"] == x["steps"][3]["output"]["reviewed_design_sha256"]
    assert _review(x)["version_pins"]["design_sha256"] == out["design_sha256"]


# ---- W10 step 4: A22 C039 creative final inspection ---------------------------------------------------------------
def test_w10_final_inspection_runs_to_approval(client):
    x, out = _variant(client, "whatsapp", "carousel_final_inspection")
    assert out["decision"] == "PASS" and all(out["final_inspection"]["checks"].values())
    assert x["result"]["media"]["qa_decision"] == "PASS"
    assert _review(x)["version_pins"]["qa_sha256"] == out["qa_sha256"]  # the package and review bind this QA


# ---- negatives -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("platform", "fmt"), [("whatsapp", "short_video_brand_identity"),
                                               ("whatsapp", "carousel_cover_variants"),
                                               ("whatsapp", "long_video_shorts_cutdown")])
def test_variant_format_elsewhere_holds_before_planning(client, admin_engine, platform, fmt):
    x = _post(client, platform, fmt)
    assert x["status"] == "HELD" and x["failure"]["code"] == "NO_EXECUTABLE_WORKFLOW", x
    assert x["failure"]["failure_class"] == "POLICY_HOLD" and f"format {fmt!r} runs only as" in x["failure"]["message"]
    assert x["plan"] is None and x["steps"] == [] and x["approval_id"] is None
    with admin_engine.connect() as c:  # nothing was planned, so no approval request exists
        n = c.execute(text("SELECT count(*) FROM approvals WHERE subject_ref LIKE :s"),
                      {"s": f"brain:{x['execution_id']}%"}).scalar_one()
    assert n == 0


def test_studio_refuses_variant_formats(client):
    body = {"brand_id": B, "platform": "whatsapp", "channel_id": f"{B}-whatsapp-2", "format": "carousel_storyboard",
            "brief": "Topic: Forex risk management\n\n" + OBJ, "engine": "central_brain"}
    r = client.post("/sandbox/v1/content-requests", headers={**H, **_idem()}, json=body)
    assert r.status_code == 422 and r.json()["error_code"] == "FORMAT_UNSUPPORTED", r.text
    assert "POST /sandbox/v1/brain/executions" in r.json()["message"]


# ---- media placements over the creative render API ------------------------------------------------------------------
@needs_ffmpeg
def test_api_youtube_carousel_slideshow_runs_encoding_qa(client, tmp_path, monkeypatch):
    monkeypatch.setenv(STORE_ENV, str(tmp_path))
    d = samples.w10_design("carousel", platform="youtube").model_dump(mode="json")
    body = {"design": d, "profile_key": "youtube:carousel", "slideshow": True, "slide_ms": 1000, "width": 160,
            "height": 160}
    r = client.post(f"{M}/render/carousel", headers=H, json=body)
    assert r.status_code == 200, r.text
    b = r.json()
    run = next(c for c in b["capability_runs"] if c["capability_id"] == "C063")
    assert (run["role_id"], run["workflow_id"], run["status"], run["step_id"]) == ("A22", "W10", "NEEDS_REVIEW", "s4")
    assert run["runtime"] == "central_brain.step_engine" and run["evidence_synthetic"] is True
    assert run["output"]["report"]["verdict"] == "PASS" and run["output"]["playback_tested"] is False
    assert b["checks"]["slideshow"]["encoding_qa"]["status"] == "NEEDS_REVIEW" and b["publish"] == "BLOCKED"
    lc = client.get(f"{M}/assets/{run['record_sha256']}/lifecycle", headers=H).json()  # the run record is registered
    assert lc["asset"]["state"] == "ACTIVE" and lc["publish"]["status"] == "BLOCKED"
    wa = client.post(f"{M}/render/carousel", headers=H, json={**body, "profile_key": "whatsapp:carousel"})
    assert wa.status_code == 200 and not any(c["capability_id"] == "C063" for c in wa.json()["capability_runs"])


@needs_ffmpeg
def test_api_whatsapp_motion_production_clears_the_audio(client, tmp_path, monkeypatch):
    from brain_nexus.tests.test_m39_media_production import _script

    monkeypatch.setenv(STORE_ENV, str(tmp_path))
    req = {"format": "whatsapp_motion", "script": _script(1).model_dump(mode="json"), "scale": 8, "fps": 8}
    r = client.post(f"{M}/production/render", headers=H, json={"brand_id": B, "request": req})
    assert r.status_code == 200, r.text
    res = r.json()
    ac = res["audio_clearance"]
    assert (ac["role_id"], ac["capability_id"], ac["workflow_id"], ac["status"]) == ("A43", "C030", "W12", "HELD")
    assert [a["role"] for a in ac["assets"]] == ["music"] and ac["all_cleared"] is False  # synthetic bed: never cleared
    run = res["capability_runs"][-1]
    assert run["runtime"] == "central_brain.step_engine" and run["step_id"] == "s4" and run["status"] == "HELD"
    rec = next(a for a in res["assets"] if a["role"] == "capability_run")
    assert rec["asset_sha256"] == ac["record_sha256"] and res["registered_assets"] == len(res["assets"])
    assert res["publish"] == "BLOCKED" and res["approval_effect"] == "NONE"
    short = client.post(f"{M}/production/render", headers=H,
                        json={"brand_id": B, "request": {**req, "format": "youtube_short"}})
    assert short.status_code == 200 and "audio_clearance" not in short.json()  # other formats are unchanged
