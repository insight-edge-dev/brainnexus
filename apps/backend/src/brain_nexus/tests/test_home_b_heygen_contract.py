"""Home lane B (2026-12-21): HeyGen v3 contract fixes, sidecar retrieval, job state machine, billable key, consent,
smoke plan. DB-free; no network (scripted in-process transport only, socket connect refused)."""

from __future__ import annotations

import itertools
import socket
from datetime import date

import pytest

from brain_nexus.connectors.adapters.heygen_adapter import (
    HeyGenAdapter,
    HeyGenAdapterConfig,
    HeyGenClient,
    HttpResponse,
    build_create_body,
    classify_http,
    heygen_config_from,
    retrieve_assets,
    sniff_image,
    valid_srt,
)
from brain_nexus.connectors.adapters.mock_media import MockAssetStore
from brain_nexus.connectors.provider_types import CancelToken, ChargeStatus, ErrorKind, MediaKind, ProviderError
from brain_nexus.media import video_jobs as vj
from brain_nexus.media.video_tasks import (
    AvatarConsent,
    AvatarVideoTask,
    billable_key,
    consent_problem,
    prepare_avatar_video,
    recorder_is_ai,
)
from brain_nexus.tests.test_heygen_adapter import CREATED, ENV, FakeTransport, Clock, err, ok, MP4

ENGINE = "heygen-avatar-6-turbo"
VID = "https://files2.heygen.ai/x/v.mp4?Signature=s"
THUMB = "https://files2.heygen.ai/x/t.jpg?Signature=s"
SRT_URL = "https://files2.heygen.ai/x/c.srt?Signature=s"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
SRT = b"1\n00:00:00,000 --> 00:00:02,000\nHello\n"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(self, *a, **k):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)


def cfg(**kw):
    return HeyGenAdapterConfig(enabled=True, engine_resolutions={ENGINE: "1080p"}, **kw)


def done(**extra):
    return ok({"data": {"id": "v123", "status": "completed", "video_url": VID, "duration": 12.0, **extra}})


def request(task=None, provider="heygen"):
    t = task or AvatarVideoTask(task_id="t1", script="Index funds spread risk.", avatar_id="look_abc",
                                voice_id="voice_xyz")
    p = prepare_avatar_video(t, tenant_id="tenant-a", brand_id="brand-a1", correlation_id="c", provider_id=provider,
                             consents={"look_abc": consent()}, as_of=date(2026, 12, 21))
    return p.request.model_copy(update={"model_id": ENGINE})


def consent(**kw):
    base = dict(avatar_id="look_abc", consent_ref="consent-test-only", subject="self", recorded_by="Owner Name",
                brands=("brand-a1",), voice_ids=("voice_xyz",), expires_on=date(2027, 6, 30))
    base.update(kw)
    return AvatarConsent(**base)


# ---- 1. contract fixes (docs re-read 2026-12-21) ----------------------------------------------------------------
def test_4k_only_for_avatar_iii_and_unknown_section_keys_refused():
    with pytest.raises(ValueError, match="4k"):
        heygen_config_from({"providers": {"heygen": {"engine_resolutions": {"avatar_iv": "4k"}}}})
    assert heygen_config_from({"providers": {"heygen": {"engine_resolutions": {"avatar_iii": "4k"}}}})
    c = heygen_config_from({"providers": {"heygen": {"request_captions": True,
                                                     "webhook_secret_env": "HEYGEN_WEBHOOK_SECRET_STAGING"}}})
    assert c.request_captions is True and c.webhook_secret_env == "HEYGEN_WEBHOOK_SECRET_STAGING"
    for bad in ({"request_captions": "yes"}, {"webhook_secret_env": "whsec_" + "a" * 20}, {"nope": 1}):
        with pytest.raises(ValueError):
            heygen_config_from({"providers": {"heygen": bad}})


def test_caption_sidecar_is_requested_only_when_configured_and_never_burned_in():
    assert "caption" not in build_create_body(request(), cfg())
    body = build_create_body(request(), cfg(request_captions=True))
    assert body["caption"] == {"file_format": "srt"} and "style" not in body["caption"]
    assert body["engine"] == {"type": ENGINE} and body["service_tier"] == "default"


@pytest.mark.parametrize("status,code,submitted,kind,charge", [
    (400, "avatar_consent_required", False, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE),
    (400, "avatar_expired", False, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE),
    (400, "voice_expired", False, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE),
    (451, "content_policy_blocked", False, ErrorKind.CONTENT_POLICY, ChargeStatus.NONE),
    (400, "avatar_not_usable", False, ErrorKind.CONTENT_POLICY, ChargeStatus.NONE),
    (403, "workspace_payment_required", False, ErrorKind.QUOTA_EXHAUSTED, ChargeStatus.NONE),
    (402, "trial_limit_exceeded", False, ErrorKind.QUOTA_EXHAUSTED, ChargeStatus.NONE),
    (503, "render_not_started", True, ErrorKind.SERVER_ERROR, ChargeStatus.NONE),
    (503, "service_unavailable", True, ErrorKind.SERVER_ERROR, ChargeStatus.POSSIBLE),
    (504, "gateway_timeout", False, ErrorKind.SERVER_ERROR, ChargeStatus.POSSIBLE),
    (429, "quota_exceeded", False, ErrorKind.QUOTA_EXHAUSTED, ChargeStatus.NONE),
    (429, "rate_limit_exceeded", False, ErrorKind.RATE_LIMITED, ChargeStatus.NONE),
])
def test_documented_error_codes_are_classified(status, code, submitted, kind, charge):
    e = classify_http(err(status, code), submitted=submitted)
    assert (e.kind, e.charge) == (kind, charge)
    assert "consent" in e.message if code in ("avatar_consent_required", "avatar_expired", "voice_expired") else True


def test_sniffers():
    assert sniff_image(JPEG) == "image/jpeg" and sniff_image(b"\x89PNG\r\n\x1a\n" + b"0" * 8) == "image/png"
    assert sniff_image(b"<svg>") is None
    assert valid_srt(SRT) and not valid_srt(b"no cues here") and not valid_srt(b"\xff\xfe\x00")


# ---- 2. create -> poll -> video + thumbnail + captions ------------------------------------------------------------
def adapter(routes, **c):
    t = FakeTransport(routes)
    clk = Clock()
    conf = cfg(**c)
    return HeyGenAdapter(conf, client=HeyGenClient(conf, transport=t, environ=ENV), sleeper=clk.sleep,
                         clock=clk), t


def test_execute_retrieves_video_thumbnail_and_srt_with_hashes_and_no_resend():
    a, t = adapter({("POST", "/v3/videos"): [CREATED],
                    ("GET", "/v3/videos/v123"): [done(thumbnail_url=THUMB, subtitle_url=SRT_URL)],
                    ("GET", "t.jpg"): [HttpResponse(200, {}, JPEG)], ("GET", "c.srt"): [HttpResponse(200, {}, SRT)],
                    ("GET", "v.mp4"): [HttpResponse(200, {}, MP4)]})
    resp = a.execute(request(), timeout_s=120, cancel=CancelToken())
    assert resp.asset.kind is MediaKind.VIDEO and resp.provider_request_ref == "v123"
    side = resp.output_json
    assert side["thumbnail"]["mime_type"] == "image/jpeg" and side["captions"]["mime_type"] == "text/srt"
    assert side["warnings"] == [] and side["synthetic"] is False
    assert len([c for c in t.calls if c["method"] == "POST"]) == 1
    # presigned URLs never appear in the response / repr
    assert "Signature" not in repr(resp) and "Signature" not in str(side)


def test_bad_sidecars_are_warnings_not_failures_and_foreign_hosts_are_refused():
    a, _ = adapter({("POST", "/v3/videos"): [CREATED],
                    ("GET", "/v3/videos/v123"): [done(thumbnail_url="https://evil.example/t.jpg",
                                                      subtitle_url=SRT_URL)],
                    ("GET", "c.srt"): [HttpResponse(200, {}, b"not srt")],
                    ("GET", "v.mp4"): [HttpResponse(200, {}, MP4)]})
    resp = a.execute(request(), timeout_s=120, cancel=CancelToken())
    w = resp.output_json["warnings"]
    assert resp.asset is not None and resp.output_json["thumbnail"] is None and resp.output_json["captions"] is None
    assert any(x.startswith("THUMBNAIL_UNAVAILABLE") for x in w) and any(x.startswith("CAPTIONS_INVALID") for x in w)


def test_retrieve_assets_reads_by_id_without_creating():
    t = FakeTransport({("GET", "/v3/videos/v9"): [ok({"data": {"status": "processing"}})]})
    client = HeyGenClient(cfg(), transport=t, environ=ENV)
    got = retrieve_assets(client, "v9", MockAssetStore(synthetic=False).sink, model_id=ENGINE)
    assert got.video is None and got.status.status == "processing"
    assert all(c["method"] == "GET" for c in t.calls)
    t2 = FakeTransport({("GET", "/v3/videos/v9"): [done()], ("GET", "v.mp4"): [HttpResponse(200, {}, MP4)]})
    with pytest.raises(ProviderError) as e:
        retrieve_assets(HeyGenClient(cfg(), transport=t2, environ=ENV), "v9", MockAssetStore(synthetic=False).sink,
                        model_id=ENGINE, max_duration_s=5)
    assert e.value.kind is ErrorKind.BUDGET_EXCEEDED and e.value.charge is ChargeStatus.CONFIRMED


# ---- 4. state machine ---------------------------------------------------------------------------------------------
def test_transition_table_is_closed_and_terminal_states_never_move():
    for src, dst in itertools.product(vj.STATES, vj.STATES):
        assert vj.allowed(src, dst) == (dst in vj.TRANSITIONS[src])
    for t in vj.TERMINAL:
        assert vj.TRANSITIONS[t] == frozenset()
    assert vj.allowed("HELD", "PREPARED") and not vj.allowed("HELD", "PREPARED", has_video=True)
    assert not vj.allowed("UNCERTAIN", "PREPARED") and not vj.allowed("SUBMITTED", "PREPARED")  # never re-sent
    assert not vj.allowed("bogus", "COMPLETED")


@pytest.mark.parametrize("status,state", [("pending", "PROCESSING"), ("waiting", "PROCESSING"),
                                          ("processing", "PROCESSING"), ("completed", "COMPLETED"),
                                          ("failed", "FAILED"), ("cancelled", "CANCELLED"), ("", "UNCERTAIN"),
                                          ("weird", "UNCERTAIN")])
def test_status_mapping(status, state):
    assert vj.state_for_status(status) == state


@pytest.mark.parametrize("args,state", [
    (("ALLOW", "SUCCEEDED", "r", None, None, "v1", True), "COMPLETED"),
    (("ALLOW", "DUPLICATE_SUCCEEDED", "r", None, None, None, True), "COMPLETED"),
    (("ALLOW", "SUCCEEDED", "r", None, None, None, False), "UNCERTAIN"),
    (("HOLD", "UNCERTAIN", "r", "read_timeout", "POSSIBLE", "v1", False), "SUBMITTED"),
    (("HOLD", "UNCERTAIN", "r", "cancelled", "POSSIBLE", "v1", False), "SUBMITTED"),
    (("HOLD", "UNCERTAIN", "r", "read_timeout", "POSSIBLE", None, False), "UNCERTAIN"),
    (("HOLD", "UNCERTAIN", "r", "response_invalid", "CONFIRMED", "v1", False), "UNCERTAIN"),
    (("DENY", "PROVIDER_NOT_APPROVED", None, "not_authorized", None, None, False), "REFUSED"),
    (("DENY", "CANCELLED", "r", "cancelled", "NONE", None, False), "CANCELLED"),
    (("DENY", "PROVIDER_ERROR", "r", "response_invalid", "NONE", "v1", False), "FAILED"),
    (("DENY", "DUPLICATE_IN_FLIGHT", None, None, None, None, False), "PREPARED"),
])
def test_gateway_outcome_mapping(args, state):
    d, reason, rid, kind, charge, vid, asset = args
    assert vj.state_for_outcome(d, reason, request_id=rid, error_kind=kind, charge=charge, video_id=vid,
                                has_asset=asset) == state


# ---- 5/6. consent + billable key ----------------------------------------------------------------------------------
def test_billable_key_ignores_task_id_and_covers_every_render_setting():
    base = AvatarVideoTask(task_id="a", script="Same script.", avatar_id="look_abc", voice_id="voice_xyz")
    k = billable_key("t", "b", "heygen", base)
    assert billable_key("t", "b", "heygen", base.model_copy(update={"task_id": "other"})) == k
    for upd in ({"script": "Same script!"}, {"avatar_id": "look_x"}, {"voice_id": "voice_y"},
                {"aspect_ratio": "9:16"}, {"speed": 1.1}, {"language": "hi"}, {"use": "long_form_intro"},
                {"variant": 1}):
        assert billable_key("t", "b", "heygen", base.model_copy(update=upd)) != k, upd
    assert billable_key("t2", "b", "heygen", base) != k and billable_key("t", "b2", "heygen", base) != k
    assert billable_key("t", "b", "mock", base) != k
    assert billable_key("t", "b", "heygen", base, attempt=2) == k + ":r2"
    with pytest.raises(ValueError):
        billable_key("t", "b", "heygen", base, attempt=0)


def test_consent_problem_covers_recorder_expiry_brand_voice_use():
    t = AvatarVideoTask(task_id="a", script="x", avatar_id="look_abc", voice_id="voice_xyz")
    d = date(2026, 12, 21)
    assert consent_problem(t, "brand-a1", {"look_abc": consent()}, as_of=d) is None
    assert consent_problem(t, "brand-a1", {}, as_of=d)[0].startswith("AVATAR_CONSENT_MISSING")
    assert consent_problem(t, "brand-a1", {"look_abc": consent(recorded_by="Claude Code")}, as_of=d)[0] \
        .startswith("AVATAR_CONSENT_RECORDER")
    assert consent_problem(t, "brand-a1", {"look_abc": consent(expires_on=date(2026, 12, 20))}, as_of=d)[0] \
        .startswith("AVATAR_CONSENT_EXPIRED")
    assert consent_problem(t, "brand-zz", {"look_abc": consent()}, as_of=d)[0].startswith("AVATAR_CONSENT_BRAND")
    assert consent_problem(t.model_copy(update={"voice_id": "v2"}), "brand-a1", {"look_abc": consent()},
                           as_of=d)[0].startswith("VOICE_NOT_APPROVED")
    for who in ("ai-operator", "GPT helper", "openai-bot", "assistant", "codex", "release-bot", "AI"):
        assert recorder_is_ai(who), who
    for who in ("Owner Name", "Aisha Rao", "Botha K"):
        assert not recorder_is_ai(who), who


def test_consent_checker_for_stored_jobs():
    chk = vj.consent_checker({"look_abc": consent()}, as_of=date(2026, 12, 21))
    job = {"provider_id": "heygen", "synthetic": False, "avatar_id": "look_abc", "voice_id": "voice_xyz",
           "brand_id": "brand-a1", "task_id": "t", "settings": {"use": "presenter_segment"}}
    assert chk(job) is None
    assert chk({**job, "brand_id": "brand-other"}).startswith("AVATAR_CONSENT_BRAND")
    assert vj.consent_checker({}, as_of=date(2026, 12, 21))({**job, "provider_id": "mock", "synthetic": True}) is None
    late = vj.consent_checker({"look_abc": consent(expires_on=date(2026, 12, 22))}, as_of=date(2026, 12, 23))
    assert late(job).startswith("AVATAR_CONSENT_EXPIRED")


# ---- 9. smoke plan (prepared, never executed) ---------------------------------------------------------------------
def test_smoke_plan_is_one_short_clip_with_a_bound_and_no_network():
    import importlib.util
    from pathlib import Path

    p = Path(__file__).resolve().parents[3] / "scripts" / "heygen_tool.py"
    spec = importlib.util.spec_from_file_location("heygen_tool_b", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = mod.smoke_plan(brand="brand-a1", avatar="look_abc", voice="voice_xyz", usd_per_minute=6.0, data={},
                         consents={}, env={})
    assert out["executed"] is False and out["network_calls"] == 0 and out["clips"] == 1
    assert out["script_chars"] < 100 and out["bound_seconds"] == 60
    assert out["planning_rate"]["worst_case_usd_per_clip"] == 6.0
    assert out["request_body"]["provider_id"] == "heygen" and out["request_body"]["video"]["avatar_id"] == "look_abc"
    assert out["readiness"]["ready"] is False and "CREDENTIAL_ABSENT" in out["readiness"]["missing"]
    assert out["consent_recorded"] is False
    assert any("--max-requests 1" in c for c in out["commands"])
