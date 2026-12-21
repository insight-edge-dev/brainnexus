"""HeyGen webhook verification + avatar video task preparation + VIDEO gateway policy (2026-12-21 office HeyGen
lane). DB-free; no network."""

from __future__ import annotations

import json
from datetime import date

import pytest

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors.heygen_webhook import (
    EventDeduper,
    WebhookRejected,
    compute_signature,
    handle_event,
    parse_event,
    verify_signature,
)
from brain_nexus.connectors.mock_adapter import MockAdapter
from brain_nexus.connectors.model_routing import PURPOSES
from brain_nexus.connectors.provider_types import CancelToken, MediaKind, Operation, ProviderRequest, RateSnapshot, Usage
from brain_nexus.connectors.usage_cost_b8a import actual_cost
from brain_nexus.media.video_tasks import (
    AvatarConsent,
    AvatarVideoTask,
    cost_bound_microcredits,
    duration_bound_s,
    load_consents,
    prepare_avatar_video,
)

SECRET = "whsec-test-" + "k" * 24  # test-only, not a real secret


def signed(obj, secret=SECRET, event_id="evt_1"):
    raw = json.dumps(obj).encode()
    return raw, {"Signature": compute_signature(raw, secret), "X-HeyGen-Event-Id": event_id}


SUCCESS = {"event_type": "avatar_video.success",
           "event_data": {"video_id": "v123", "url": "https://files2.heygen.ai/x.mp4", "callback_id": "media:video:1"}}


# ---- webhook -----------------------------------------------------------------------------------------------------
def test_valid_signature_parses_and_routes_once():
    raw, h = signed(SUCCESS)
    ev = parse_event(raw, h, secret=SECRET)
    assert (ev.event_type, ev.video_id, ev.succeeded, ev.event_id) == ("avatar_video.success", "v123", True, "evt_1")
    seen, dd = [], EventDeduper()
    assert handle_event(ev, known_video=lambda v: v == "v123", deduper=dd, on_completed=seen.append) == "ACCEPTED"
    assert handle_event(ev, known_video=lambda v: True, deduper=dd, on_completed=seen.append) == "DUPLICATE"
    assert len(seen) == 1


def test_signature_failures_fail_closed():
    raw, h = signed(SUCCESS)
    with pytest.raises(WebhookRejected) as e1:
        parse_event(raw + b" ", h, secret=SECRET)          # tampered body
    assert e1.value.code == "SIGNATURE_INVALID"
    with pytest.raises(WebhookRejected) as e2:
        parse_event(raw, h, secret="other-secret")
    assert e2.value.code == "SIGNATURE_INVALID"
    with pytest.raises(WebhookRejected) as e3:
        parse_event(raw, h, secret=None)
    assert e3.value.code == "SECRET_NOT_CONFIGURED"
    with pytest.raises(WebhookRejected) as e4:
        parse_event(raw, {"X-HeyGen-Event-Id": "evt_1"}, secret=SECRET)
    assert e4.value.code == "SIGNATURE_INVALID"
    with pytest.raises(WebhookRejected) as e5:
        parse_event(raw, {"signature": h["Signature"]}, secret=SECRET)
    assert e5.value.code == "EVENT_ID_MISSING"
    with pytest.raises(WebhookRejected) as e6:
        parse_event(b"x" * (64 * 1024 + 1), h, secret=SECRET)
    assert e6.value.code == "BODY_TOO_LARGE"
    assert not verify_signature(raw, "not-hex", SECRET)
    assert verify_signature(raw, h["Signature"].upper(), SECRET)  # hex case-insensitive


def test_unknown_videos_and_other_events_are_no_ops():
    dd = EventDeduper()
    raw, h = signed(SUCCESS, event_id="evt_2")
    assert handle_event(parse_event(raw, h, secret=SECRET), known_video=lambda v: False, deduper=dd) == \
        "UNKNOWN_VIDEO"
    raw, h = signed({"event_type": "video_translate.success", "event_data": {"video_id": "v9"}}, event_id="evt_3")
    assert handle_event(parse_event(raw, h, secret=SECRET), known_video=lambda v: True, deduper=dd) == \
        "IGNORED_EVENT"
    raw, h = signed({"event_type": "avatar_video.fail", "event_data": {"video_id": "v123"}}, event_id="evt_4")
    ev = parse_event(raw, h, secret=SECRET)
    assert ev.succeeded is False
    assert handle_event(ev, known_video=lambda v: True, deduper=dd) == "ACCEPTED"


# ---- task preparation --------------------------------------------------------------------------------------------
def consent(**kw):
    base = dict(avatar_id="look_abc", consent_ref="consent-2026-12-21-signed", subject="self",
                recorded_by="Owner Name", brands=("brand-a1",), voice_ids=("voice_xyz",),
                expires_on=date(2027, 12, 31))
    base.update(kw)
    return AvatarConsent(**base)


def task(**kw):
    base = dict(task_id="seg-1", script="Index funds spread risk. Past returns do not guarantee future results.",
                avatar_id="look_abc", voice_id="voice_xyz", aspect_ratio="16:9")
    base.update(kw)
    return AvatarVideoTask(**base)


def prep(t=None, provider="heygen", consents=None, **kw):
    return prepare_avatar_video(t or task(), tenant_id="tenant-a", brand_id="brand-a1", correlation_id="c-1",
                                provider_id=provider, consents={"look_abc": consent()} if consents is None else consents,
                                as_of=date(2026, 12, 21), **kw)


def test_real_requests_need_recorded_consent_brand_voice_and_use():
    assert prep(consents={}).reason.startswith("AVATAR_CONSENT_MISSING")
    assert prep(consents={"look_abc": consent(expires_on=date(2026, 1, 1))}).reason.startswith(
        "AVATAR_CONSENT_EXPIRED")
    assert prep(consents={"look_abc": consent(brands=("brand-other",))}).reason.startswith("AVATAR_CONSENT_BRAND")
    assert prep(t=task(voice_id="voice_other")).reason.startswith("VOICE_NOT_APPROVED")
    assert prep(t=task(use="short_presenter")).reason.startswith("AVATAR_USE_NOT_COVERED")
    for p in (prep(consents={}), prep(t=task(voice_id="voice_other"))):
        assert p.status == "HELD" and p.request is None


def test_mock_needs_no_consent_and_prepared_request_is_well_formed_and_deterministic():
    m = prep(provider="mock", consents={}, t=task(avatar_id="mock-avatar", voice_id="mock-voice"))
    assert m.status == "PREPARED" and m.request.provider_id == "mock"
    p = prep()
    r = p.request
    assert p.status == "PREPARED" and r.operation is Operation.VIDEO and r.input_texts == (task().script,)
    assert "purpose" not in r.options and r.options["max_duration_s"] == 60  # routed by (VIDEO, standard)
    assert r.max_output_units == 60 and not r.messages
    assert gp.request_problem(r) is None
    assert prep().request.idempotency_key == r.idempotency_key  # deterministic
    assert prep(t=task(script=task().script + " ")).request.idempotency_key != r.idempotency_key


def test_duration_bound_is_conservative_and_clip_ceiling_holds():
    # ~15 chars/s is typical narration; the bound must exceed it with margin
    script = "x" * 1500
    assert duration_bound_s(script, billing_increment_s=1) >= 1500 / 15 * 1.5
    assert duration_bound_s(script, speed=0.5, billing_increment_s=1) > duration_bound_s(script, billing_increment_s=1)
    assert duration_bound_s("hi") == 60 and duration_bound_s("x" * 500) == 120
    held = prep(t=task(script="y" * 4000))
    assert held.status == "HELD" and held.reason.startswith("CLIP_TOO_LONG")
    rate = RateSnapshot(provider_id="heygen", model_id="heygen-avatar-6-turbo", version="owner-x", unit="second",
                        input_microcredits_per_unit=0, output_microcredits_per_unit=50_000, source="OWNER_VERIFIED")
    assert cost_bound_microcredits(120, rate) == 6_000_000
    assert cost_bound_microcredits(120, None) is None


def test_consent_registry_refuses_ai_recorders(tmp_path):
    f = tmp_path / "heygen_avatars.json"
    assert load_consents(f) == {}
    good = consent().model_dump(mode="json")
    f.write_text(json.dumps({"avatars": [good]}), encoding="utf-8")
    assert list(load_consents(f)) == ["look_abc"]
    f.write_text(json.dumps({"avatars": [{**good, "recorded_by": "ai-operator"}]}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_consents(f)


# ---- gateway policy for VIDEO ------------------------------------------------------------------------------------
def vreq(**kw):
    base = dict(idempotency_key="media:video:" + "b" * 40, correlation_id="c", tenant_id="t", brand_id="b",
                provider_id="heygen", operation=Operation.VIDEO, input_texts=("script",),
                options={"avatar_id": "look_abc", "voice_id": "voice_xyz", "max_duration_s": 120})
    base.update(kw)
    return ProviderRequest(**base)


@pytest.mark.parametrize("over,needle", [
    ({"input_texts": ()}, "exactly one"),
    ({"input_texts": ("a", "b")}, "exactly one"),
    ({"input_texts": ("x" * 5001,)}, "5000"),
    ({"options": {"voice_id": "v", "max_duration_s": 60}}, "avatar_id"),
    ({"options": {"avatar_id": "../x", "voice_id": "v", "max_duration_s": 60}}, "avatar_id"),
    ({"options": {"avatar_id": "a", "voice_id": "v"}}, "max_duration_s"),
    ({"options": {"avatar_id": "a", "voice_id": "v", "max_duration_s": 99999}}, "max_duration_s"),
    ({"options": {"avatar_id": "a", "voice_id": "v", "max_duration_s": True}}, "max_duration_s"),
])
def test_video_request_shape_is_validated(over, needle):
    prob = gp.request_problem(vreq(**over))
    assert prob is not None and prob[0] == "REQUEST_INVALID" and needle in prob[1]


def test_video_cost_estimation_and_settlement_rules():
    sec_rate = RateSnapshot(provider_id="heygen", model_id="m", version="v", unit="second",
                            input_microcredits_per_unit=0, output_microcredits_per_unit=50_000,
                            source="OWNER_VERIFIED")
    assert gp.estimate_cost(vreq(), sec_rate) == 120 * 50_000
    tok_rate = sec_rate.model_copy(update={"unit": "token"})
    assert gp.estimate_cost(vreq(), tok_rate) is None  # never token-estimated
    u = Usage(input_units=0, output_units=60)
    assert actual_cost(u, sec_rate) is None                                   # real: keep the reserved bound
    assert actual_cost(u, sec_rate.model_copy(update={"source": "SYNTHETIC"})) == 60 * 50_000
    assert all(op is not Operation.VIDEO for op, _ in PURPOSES.values())  # OpenAI-scoped purposes never route video
    from brain_nexus.connectors.model_routing import worst_case_microcredits
    assert worst_case_microcredits(vreq(), sec_rate) == 120 * 50_000


def test_mock_adapter_answers_video_with_a_synthetic_ref():
    r = vreq(provider_id="mock", model_id="mock-video", options={**vreq().options, "aspect_ratio": "9:16"})
    resp = MockAdapter().execute(r, timeout_s=1, cancel=CancelToken())
    assert resp.asset.kind is MediaKind.VIDEO and resp.asset.synthetic and resp.synthetic
    assert (resp.asset.width, resp.asset.height) == (1080, 1920)
    assert 1 <= resp.usage.output_units <= 120
    assert gp.response_problem(r, resp, synthetic=True) is None
