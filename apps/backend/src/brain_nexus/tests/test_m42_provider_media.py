"""Mission 42 (operator OP-11, beyond RC4): real provider media inside creative productions.

No provider is called: the bytes are made here and stored with the provenance ``media.provider_assets`` records for a
real answer (``provider_generated``, not synthetic, provider and request id), so only the composition, its gates and its
labels are tested. The database tests obtain their receipt from the gateway itself, over an in-process fake transport.

Covers: which stored media is refused (mock, upload, wrong type, wrong unit, other brand, unregistered, no recorded
request); a design with the provider image (layers, tones, label, rights hold); a voiced video on measured speech with a
presenter clip; incomplete or doubled speech; a remix keeps the speech; the job handler's mismatch refusal; the API route
end to end including repair, and that a client cannot supply a receipt.
"""

from __future__ import annotations

import io
import json
import secrets
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.media import media_job_exec as mx
from brain_nexus.media import media_jobs as mj
from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import provider_media as PM
from brain_nexus.media.creative import qc
from brain_nexus.media.creative import render as R
from brain_nexus.media.render import engine
from brain_nexus.media.rights import Provenance
from brain_nexus.tests import test_m41_le_benchmark_live_db as LV
from brain_nexus.tests.conftest import TOKEN_TABLE
from brain_nexus.tests.test_m41_lc_produce import BR, T, _brief, _ctx

scope = LV.scope  # the activation fixture (own tenant per test, every record revoked at teardown)
needs_renderer = pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is not installed")
needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")


def _picture(size: int = 512) -> bytes:
    from PIL import Image

    im = Image.linear_gradient("L").resize((size, size)).convert("RGB")
    im.paste((236, 120, 40), (size // 2, 0, size, size // 2))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _put(ctx, role, data: bytes, *, provider: str, rid: str, unit: str | None = None, **prov) -> PM.ProviderInput:
    p = Provenance(**{"source": "provider_generated", "provider_id": provider, "request_id": rid, **prov})
    rec = ctx.store.put(ctx.tenant_id, ctx.brand_id, data, p, label=role)
    return PM.ProviderInput(role=role, unit_id=unit, asset_sha256=rec.sha256, provider_id=provider,
                            provider_request_id=rid, receipt=str(uuid.uuid4()))


def _speech(work, seconds: float, freq: int) -> bytes:
    work.mkdir(parents=True, exist_ok=True)
    out = f"s{freq}.mp3"
    engine.run_ffmpeg(["-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}", "-c:a", "libmp3lame",
                       out], cwd=work)
    return (work / out).read_bytes()


def _clip(work, seconds: float, *, sound: bool = True) -> bytes:
    work.mkdir(parents=True, exist_ok=True)
    snd = ["-f", "lavfi", "-i", f"sine=frequency=300:duration={seconds}", "-c:a", "aac"] if sound else []
    engine.run_ffmpeg(["-y", "-f", "lavfi", "-i", f"testsrc=size=360x640:rate=25:duration={seconds}", *snd, "-c:v",
                       "libx264", "-pix_fmt", "yuv420p", "clip.mp4"], cwd=work)
    return (work / "clip.mp4").read_bytes()


def _seconds(u) -> float:  # a plausible reading of the unit's narration
    return round(len(B.timed_text(u, True).split()) / 2.6, 1)


# ---- what is accepted as provider media ------------------------------------------------------------------------------
def test_only_real_provider_media_of_this_brand_and_unit_is_loaded(tmp_path):
    ctx, br = _ctx(tmp_path), _brief("social_static", "Inflation and your savings")
    good = _put(ctx, "artwork", _picture(), provider="openai", rid="req-1")
    pm = PM.load(ctx, br, [good])
    assert pm.artwork is not None and (pm.artwork.width, len(pm.artwork.tones) > 2) == (512, True)
    assert pm.rights(use="whatsapp", as_of=ctx.as_of)[0]["cleared"] is False  # a provider licence is UNKNOWN
    upload = _put(ctx, "artwork", _picture(300), provider="openai", rid="req-2", source="manual_upload")
    mock = _put(ctx, "artwork", _picture(301), provider="mock", rid="req-3")
    video = _brief("faceless_short", "Fund costs and expense ratio", "youtube", units=3)
    other = _ctx(tmp_path, brand="brand-a2")
    cases = [
        ("NOT_PROVIDER_MEDIA", ctx, br, [upload]), ("NOT_PROVIDER_MEDIA", ctx, br, [mock]),
        ("PROVIDER_MEDIA_DUPLICATE", ctx, br, [good, good]),
        ("INPUT_ASSET_NOT_FOUND", other, br, [good]),
        ("PROVIDER_RECEIPT_MISMATCH", ctx, br, [good.model_copy(update={"provider_request_id": "req-9"})]),
        ("PROVIDER_MEDIA_UNIT", ctx, br, [good.model_copy(update={"unit_id": "u09"})]),  # one of its units, or none
        ("PROVIDER_MEDIA_FORMAT", ctx, br, [good.model_copy(update={"role": "narration", "unit_id": "u01"})]),
        ("PROVIDER_MEDIA_TYPE", ctx, video, [good.model_copy(update={"role": "narration", "unit_id": "u01"})]),
        ("PROVIDER_MEDIA_UNIT", ctx, video, [good.model_copy(update={"role": "narration", "unit_id": "u09"})]),
        ("PROVIDER_MEDIA_UNIT", ctx, video, [good.model_copy(update={"role": "presenter", "unit_id": "u01"})]),
    ]
    for want, c, b, inputs in cases:
        with pytest.raises(PM.ProviderMediaRefused) as e:
            PM.load(c, b, inputs)
        assert e.value.code == want, (want, e.value)


def test_artwork_led_picks_a_picture_layout_and_keeps_older_ids():
    def batch(**kw):
        return B.build_batch(tenant_id=T, brand_id=BR, seed="led", requests=[B.BriefRequest(
            topic="Why a SIP rewards starting early", platform="whatsapp", **kw)])

    led = batch(format_key="social_static", artwork_led=True).briefs[0]
    assert led.units[0].layout_family == "editorial_split"
    plain = B.BriefRequest(topic="Why a SIP rewards starting early", platform="whatsapp", format_key="social_static")
    assert "artwork_led" not in plain.identity()  # stored briefs keep their ids
    with pytest.raises(B.BriefRefused) as e:
        batch(format_key="financial_infographic", artwork_led=True)
    assert e.value.code == "ARTWORK_LED_NOT_AVAILABLE"


# ---- designs ---------------------------------------------------------------------------------------------------------
@needs_renderer
def test_a_design_with_the_provider_image_is_real_labelled_and_held_for_rights(tmp_path):
    ctx, br = _ctx(tmp_path), _brief("social_static", "Inflation and your savings", artwork_led=True)
    art = _put(ctx, "artwork", _picture(), provider="openai", rid="req-1")
    res = P.produce_brief(ctx, br, scale=4, provider_inputs=[art])
    assert res["synthetic"] is False and res["publish_status"] == "BLOCKED"
    assert res["artwork"]["used_in_render"] is True and res["artwork"]["stand_in"] is None
    pg = res["pages"][0]
    assert P.AI_BADGE in qc.rendered_text(pg["metrics"]) and pg["metrics"]["artwork"]
    for sha in (pg["asset_sha256"], *pg["layers"].values()):
        prov = ctx.store.head(T, BR, sha).provenance
        assert (prov.synthetic, prov.license_status) == (False, "UNKNOWN") and art.asset_sha256 in prov.derived_from
    rep = qc.evaluate(br, res, tenant_id=T, brand_id=BR)
    by = {c.check_id: c for c in rep.checks}
    assert (rep.synthetic, rep.output_origin) == (False, "provider_composed") and by["A-SYNTHETIC"].passed
    assert not by["R-ARTWORK"].passed and rep.verdict == "HELD"  # nobody has decided the rights yet
    stripped = {**res, "provider_inputs": [{**res["provider_inputs"][0], "receipt": None}]}
    bad = qc.evaluate(br, stripped, tenant_id=T, brand_id=BR)  # real origin without a receipt is never accepted
    assert not next(c for c in bad.checks if c.check_id == "A-SYNTHETIC").passed
    plain = P.produce_brief(ctx, br, scale=4)
    assert plain["synthetic"] is True and P.AI_BADGE not in qc.rendered_text(plain["pages"][0]["metrics"])


# ---- video -----------------------------------------------------------------------------------------------------------
@needs_renderer
@needs_ffmpeg
def test_a_voiced_short_follows_the_real_speech_and_a_remix_keeps_it(tmp_path):
    ctx = _ctx(tmp_path)
    br = _brief("faceless_short", "Fund costs and expense ratio", "youtube", units=3)
    art = _put(ctx, "artwork", _picture(), provider="openai", rid="req-art")
    narr = [_put(ctx, "narration", _speech(tmp_path / "s", _seconds(u), 200 + 40 * i), provider="elevenlabs",
                 rid=f"req-n{i}", unit=u.unit_id) for i, u in enumerate(br.units)]
    with pytest.raises(P.CreativeProductionError) as e:
        P.produce_brief(ctx, br, scale=4, provider_inputs=[art, *narr[:2]])
    assert e.value.code == "NARRATION_INCOMPLETE" and e.value.details == {"units": [br.units[2].unit_id]}
    res = P.produce_brief(ctx, br, scale=4, provider_inputs=[art, *narr])
    v = res["video"]
    assert res["synthetic"] is False and v["validation"]["verdict"] in ("PASS", "PASS_WITH_FLAGS"), v["validation"]
    au = v["audio"]
    assert (au["voice"], au["voice_synthetic"], au["ducked"]) == ("provider speech", False, True)
    assert "own" in au["music"].lower() and au["music_gain_db"] <= -15  # Mission 44: a quiet, disclosed own bed
    src = au["provider_voice"]["sources"]
    assert [s["asset_sha256"] for s in src] == [n.asset_sha256 for n in narr]
    for sc, s in zip(v["scenes"], src, strict=True):  # a scene is as long as its speech, not as the estimate
        assert sc["duration_ms"] >= s["duration_ms"]
    rep = qc.evaluate(br, res, tenant_id=T, brand_id=BR)
    by = {c.check_id: c for c in rep.checks}
    assert by["P-NARRATION"].passed and by["P-SPEECH-PACE"].passed and by["T-LOUDNESS"].passed
    assert rep.verdict == "HELD"
    remix = P.produce_brief(ctx, br, provider_inputs=[art, *narr], video_repair={
        "components": ["subtitle"], "prior_manifest_sha256": res["manifest_sha256"], "min_cue_ms": 1400})
    assert remix["video"]["audio"]["provider_voice"]["track_sha256"] == au["provider_voice"]["track_sha256"]
    assert remix["synthetic"] is False and remix["video"]["joined_sha256"] == v["joined_sha256"]


@needs_renderer
@needs_ffmpeg
def test_a_presenter_clip_brings_its_own_voice_and_a_mix_with_placeholders_stays_synthetic(tmp_path):
    ctx = _ctx(tmp_path)
    br = _brief("presenter_short", "Fund costs and expense ratio", "youtube", units=3)
    assert [u.presenter for u in br.units] == [True, False, True]  # the opening and the closing on camera
    clips = [_put(ctx, "presenter", _clip(tmp_path / f"c{i}", _seconds(u) + i / 10), provider="heygen", rid=f"req-p{i}",
                  unit=u.unit_id) if u.presenter else
             _put(ctx, "narration", _speech(tmp_path / f"n{i}", _seconds(u), 200), provider="elevenlabs", rid=f"req-n{i}",
                  unit=u.unit_id) for i, u in enumerate(br.units)]
    extra = _put(ctx, "narration", _speech(tmp_path / "s", 4, 240), provider="elevenlabs", rid="req-n",
                 unit=br.units[0].unit_id)
    with pytest.raises(P.CreativeProductionError) as e:
        P.produce_brief(ctx, br, scale=4, provider_inputs=[*clips, extra])
    assert e.value.code == "NARRATION_CONFLICT"
    mute = _put(ctx, "presenter", _clip(tmp_path / "m", 4, sound=False), provider="heygen", rid="req-m",
                unit=br.units[0].unit_id)
    with pytest.raises(P.CreativeProductionError) as e:
        P.produce_brief(ctx, br, scale=4, provider_inputs=[mute, *clips[1:]])
    assert e.value.code == "PROVIDER_MEDIA_UNREADABLE"
    res = P.produce_brief(ctx, br, scale=4, provider_inputs=clips)
    pres = res["video"]["presenter"]
    assert (pres["synthetic"], pres["provider_id"], len(pres["clips"])) == (False, "heygen", 2)
    assert res["synthetic"] is True  # the background artwork is still the sandbox stand-in: labelled as such
    by = {c.check_id: c for c in qc.evaluate(br, res, tenant_id=T, brand_id=BR).checks}
    assert by["P-PRESENTER"].passed and by["P-NARRATION"].passed


def test_the_job_handler_refuses_media_that_was_not_authorized(tmp_path):
    ctx, br = _ctx(tmp_path), _brief("social_static", "Inflation and your savings")
    art = _put(ctx, "artwork", _picture(), provider="openai", rid="req-1")
    params = mj.validate_params("creative_render", {"brief": br.model_dump(mode="json"), "scale": 4,
                                                    "provider_media": [art.asset_sha256]})
    for internal in ({}, {"provider_inputs": [{**art.model_dump(mode="json"), "asset_sha256": "f" * 64}]}):
        with pytest.raises(mx.JobFailure) as e:
            mx.run_handler("creative_render", params, internal, ctx, lambda *_a: None)
        assert e.value.code == "INPUT_INVALID" and "PROVIDER_MEDIA_MISMATCH" in e.value.detail


# ---- database and API ------------------------------------------------------------------------------------------------
L = "/sandbox/v1/creative/lab"


@needs_renderer
def test_the_api_uses_only_media_with_a_recorded_provider_request(db, settings, admin_engine, scope, tmp_path,
                                                                 monkeypatch):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator
    from brain_nexus.media.store import LocalAssetStore
    from brain_nexus.tests.test_m41_lc_0044_migration import drop_creative_rows
    from brain_nexus.tests.test_m42_0046_media_rights import drop_rights_rows

    tn, b = scope("m42")
    other_t, other_b = scope("m42o")
    monkeypatch.setenv("BN_MEDIA_STORE_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("BN_MEDIA_SCRATCH_DIR", str(tmp_path / "scratch"))
    ed, view, out, bot, appr = (secrets.token_urlsafe(32) for _ in range(5))
    api = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator({
        **TOKEN_TABLE, ed: {"actor_id": "m42-ed", "roles": ["brand_editor"], "tenant_id": tn, "brand_id": b, "human": True},
        bot: {"actor_id": "m42-bot", "roles": ["brand_editor"], "tenant_id": tn, "brand_id": b},
        appr: {"actor_id": "m42-approver", "roles": ["sandbox_approver"], "tenant_id": tn, "brand_id": b, "human": True},
        view: {"actor_id": "m42-view", "roles": ["sandbox_approver"], "tenant_id": tn, "brand_id": b},
        out: {"actor_id": "m42-out", "roles": ["brand_editor"], "tenant_id": other_t, "brand_id": other_b}})))
    h = {k: {"Authorization": f"Bearer {v}"} for k, v in {"ed": ed, "view": view, "out": out, "bot": bot, "appr": appr}.items()}
    store = LocalAssetStore(tmp_path / "store")
    try:
        # the image comes from the guarded gateway path (activation records, reservation, receipt) over a fake transport
        for prov in LV.PROVIDERS:
            LV.activate(db, settings, tn, prov)
        fakes = LV.fakes()
        fakes["openai"].data = _picture(1024)
        gw, op, run = LV.live_gw(db, settings, fakes), LV.operator(tn, b), str(uuid.uuid4())
        prepared = LV.prepare(tn, b, run)
        pre = LV.preflight(gw, op, prepared)
        res = LV.execute(gw, db, op, prepared, run, store, pre["handle_ceilings_microcredits"])
        assert res["halted"] is None
        sha = {a["role"]: a["sha256"] for s in res["samples"].values() for a in s["assets"]}
        art = sha["provider_artwork_image"]

        r = api.get(f"{L}/provider-media", headers=h["view"])
        assert r.status_code == 200, r.text
        got = {x["asset_sha256"]: x for x in r.json()["items"]}
        assert set(got) == set(sha.values())
        assert (got[art]["role"], got[art]["license_status"]) == ("artwork", "UNKNOWN")
        assert api.get(f"{L}/provider-media", headers=h["out"]).json()["items"] == []

        # same provenance, stored and registered, but no such request was ever made: refused
        ctx = _ctx(tmp_path, tenant=tn, brand=b)
        forged = _put(ctx, "artwork", _picture(333), provider="openai", rid="never-requested")
        loose = _put(ctx, "artwork", _picture(334), provider="openai", rid="not-registered")
        mj.register_outputs(db, store, tn, b, [forged.asset_sha256], actor_id="m42", actor_human=True)
        items = [{"topic": "Inflation and your savings", "format_key": "social_static", "platform": "whatsapp",
                  "artwork_led": True}]
        batch = api.post(f"{L}/briefs", headers=h["ed"], json={"seed": run[:8], "items": items, "use_dna": False})
        assert batch.status_code == 200, batch.text
        bid = batch.json()["stored"][0]

        def produce(who="ed", **pm):
            return api.post(f"{L}/productions", headers=h[who], json={"brief_id": bid, "scale": 4, "ai_advisory": False,
                                                                     "provider_media": pm})

        for want, s in (("PROVIDER_RECEIPT_MISSING", forged.asset_sha256), ("INPUT_ASSET_NOT_FOUND", loose.asset_sha256),
                        ("INPUT_ASSET_NOT_FOUND", "e" * 64), ("PROVIDER_MEDIA_TYPE", sha["provider_narration"])):
            bad = produce(artwork_sha256=s)
            assert bad.json()["error_code"] == want, bad.text
        assert produce(artwork_sha256=art, receipt="mine").status_code == 422  # a client never supplies a receipt
        assert produce("view", artwork_sha256=art).status_code == 403
        assert produce("bot", artwork_sha256=art).json()["error_code"] == "HUMAN_OPERATOR_REQUIRED"
        # Mission 44: a picture of its own for a unit, defects apart from the open rights, and Hindi needs its own copy
        assert produce(artwork={"u09": art}).json()["error_code"] == "PROVIDER_MEDIA_UNIT"
        assert produce(artwork={"one": art}).status_code == 422
        unit = produce(artwork={"u01": art})
        assert unit.status_code == 200, unit.text
        shown = unit.json()["production"]["artwork"]["units"]
        assert [(x["unit_id"], x["asset_sha256"], x["source"]) for x in shown] == [("u01", art, "own")]
        report = unit.json()["qc"]
        assert {d["check_id"] for d in report["awaiting_decision"]} == {"R-MANIFEST", "R-ARTWORK"}
        assert "T-SCALE" in {d["check_id"] for d in report["blocking_defects"]} and report["score"] <= 49
        assert report["rubric_score"] >= report["score"] and isinstance(unit.json()["asset_requests"], list)
        hindi = api.post(f"{L}/briefs", headers=h["ed"], json={"seed": "hi", "items": [{**items[0], "language": "hi"}]})
        assert (hindi.status_code, hindi.json()["error_code"]) == (422, "COPY_REQUIRED")
        ok = produce(artwork_sha256=art)
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["qc"]["synthetic"] is False and body["summary"]["synthetic"] is False
        assert body["production"]["artwork"]["used_in_render"] is True and body["publish"] == "BLOCKED"
        assert body["production"]["provider_inputs"][0]["receipt"] == got[art]["receipt"]
        assert body["qc"]["verdict"] == "HELD" and "RIGHTS" in json.dumps(body["qc"]["mandatory_holds"])
        # a repair verifies and uses the same media again; the platform-size render is real and still held for rights
        rid = body["qc"]["report_id"]
        assert api.post(f"{L}/qc/{rid}/repair", headers=h["ed"], json={}).status_code == 409  # HELD: a human decides
        # queue mode: the worker leaves real outputs to the person's request (it is no human actor)
        page = body["production"]["primary_sha256"]
        with db.scoped(tn, b) as c:
            by = c.execute(text("SELECT registered_by, registered_human, synthetic FROM media_assets WHERE sha256=:s"),
                           {"s": page}).one()
        assert tuple(by) == ("m42-ed", True, False)
        from brain_nexus.workflows import media_job as wf

        mock = store.put(tn, b, _picture(335), Provenance(source="synthetic", license_status="SYNTHETIC",
                                                          synthetic=True), label="placeholder")
        monkeypatch.setattr(mj.MediaJobStore, "finalize", lambda *_a, **_k: {"created_by": "m42-ed", "correlation_id": str(uuid.uuid4())})
        monkeypatch.setattr(mj, "view", lambda _row: {})
        done = wf.MediaJobCore(db).core_media_job_finalize(wf.FinalizeInput(
            tenant_id=tn, brand_id=b, job_id=str(uuid.uuid4()), attempt=1, state="SUCCEEDED", actor_id="m42-ed",
            outputs=[loose.asset_sha256, mock.sha256]))
        assert done["registered_assets"] == 1  # the placeholder only
        # rights: only an independent human approver decides; then the same design passes the rights gate and is repaired
        # to platform size, with the image used again and no provider asked
        rights = f"/sandbox/v1/creative/assets/{art}/rights"
        clear = {"decision": "CLEARED", "uses": ["whatsapp"], "evidence_ref": "licence:openai-terms", "reason": "reviewed"}
        assert api.post(rights, headers=h["ed"], json=clear).status_code == 403  # an editor is no approver
        assert api.post(rights, headers=h["view"], json=clear).status_code == 403  # not signed in as a person
        assert api.post(rights, headers=h["out"], json=clear).status_code in (403, 404)
        done = api.post(rights, headers=h["appr"], json=clear)
        assert done.status_code == 200 and done.json()["effective"]["uses"] == ["whatsapp"], done.text
        item = next(x for x in api.get(f"{L}/provider-media", headers=h["ed"]).json()["items"] if x["role"] == "artwork")
        assert (item["rights"], item["rights_uses"], item["license_status"]) == ("CLEARED", ["whatsapp"], "UNKNOWN")
        again = produce(artwork_sha256=art).json()
        assert again["qc"]["verdict"] == "REPAIR_REQUIRED" and again["qc"]["mandatory_holds"] == []  # a 1/4 preview
        fixed = api.post(f"{L}/qc/{again['qc']['report_id']}/repair", headers=h["ed"], json={"ai_advisory": False})
        assert fixed.status_code == 200, fixed.text
        final = fixed.json()["final"]
        assert final["qc"]["verdict"] == "QC_PASSED_PENDING_HUMAN_REVIEW" and final["qc"]["synthetic"] is False
        assert final["production"]["artwork"]["used_in_render"] is True
        life = f"/sandbox/v1/creative/assets/{final['production']['primary_sha256']}/lifecycle"
        assert api.get(life, headers=h["ed"]).json()["publish"]["status"] == "NEEDS_HUMAN_APPROVAL"
        gone = {**clear, "decision": "REVOKED", "uses": []}
        assert api.post(rights, headers=h["appr"], json=gone).status_code == 200
        assert api.get(life, headers=h["ed"]).json()["publish"]["status"] == "BLOCKED"  # finished work is blocked at once
        assert LV.calls(fakes) == dict.fromkeys(LV.PROVIDERS, 1)  # producing asked no provider for anything
    finally:
        drop_rights_rows(admin_engine, [tn])
        drop_creative_rows(admin_engine, [tn, other_t])
