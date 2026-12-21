"""HeyGen adapter (2026-12-21 office HeyGen lane): DB-free, no network (scripted in-process transport only).

Covers the request body, idempotency header, polling, download allow-list, error/charge classification, the
duration bound, cancellation, later retrieval, catalog reads, config parsing and secret hygiene.
"""

from __future__ import annotations

import json
import socket

import pytest

from brain_nexus.connectors.adapters.heygen_adapter import (
    HeyGenAdapter,
    HeyGenAdapterConfig,
    HeyGenClient,
    HttpResponse,
    TransportError,
    billed_seconds,
    heygen_config_from,
    host_allowed,
    retrieve_video,
)
from brain_nexus.connectors.adapters.mock_media import MockAssetStore
from brain_nexus.connectors.provider_types import (
    CancelToken,
    ChargeStatus,
    ErrorKind,
    MediaKind,
    Operation,
    ProviderError,
    ProviderRequest,
)

FAKE_KEY = "hg-" + "Qx7" * 12  # key-shaped, not a real key
ENV = {"HEYGEN_API_KEY": FAKE_KEY}
ENGINE = "heygen-avatar-6-turbo"
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
DL = "https://files2.heygen.ai/aws_pacific/avatar_tmp/v123.mp4?Expires=1&Signature=s"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(self, *a, **k):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)


class FakeTransport:
    """Routes (method, path prefix) -> list of responses/exceptions, consumed in order. Records every call."""

    def __init__(self, routes):
        self.routes = {k: list(v) for k, v in routes.items()}
        self.calls: list[dict] = []

    def request(self, method, url, *, headers, body, connect_timeout_s, read_timeout_s, max_bytes):
        self.calls.append({"method": method, "url": url, "headers": dict(headers),
                           "body": json.loads(body) if body else None})
        for (m, prefix), queue in self.routes.items():
            if m == method and (prefix in url):
                item = queue.pop(0) if len(queue) > 1 else queue[0]
                if isinstance(item, Exception):
                    raise item
                return item
        raise AssertionError(f"unexpected call {method} {url.split('?')[0]}")


def ok(obj, status=200, headers=None):
    return HttpResponse(status, headers or {}, json.dumps(obj).encode())


def err(status, code, headers=None):
    return HttpResponse(status, headers or {}, json.dumps({"error": {"code": code, "message": "x",
                                                                     "request_id": "req-1"}}).encode())


CREATED = ok({"data": {"video_id": "v123", "status": "pending"}})
PROCESSING = ok({"data": {"id": "v123", "status": "processing"}})
DONE = ok({"data": {"id": "v123", "status": "completed", "video_url": DL, "duration": 42.3}})
DOWNLOAD = HttpResponse(200, {}, MP4)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def config(**kw):
    return HeyGenAdapterConfig(**{"enabled": True, "engine_resolutions": {ENGINE: "1080p"}, **kw})


def adapter(routes, cfg=None, env=ENV):
    clk = Clock()
    t = FakeTransport(routes)
    c = cfg or config()
    a = HeyGenAdapter(c, client=HeyGenClient(c, transport=t, environ=env), sleeper=clk.sleep, clock=clk)
    return a, t, clk


def vreq(**kw) -> ProviderRequest:
    base = dict(idempotency_key="media:video:" + "a" * 40, correlation_id="corr-1", tenant_id="t1", brand_id="b1",
                provider_id="heygen", operation=Operation.VIDEO, model_id=ENGINE,
                input_texts=("Markets carry risk. This is education, not advice.",),
                options={"avatar_id": "look_abc", "voice_id": "voice_xyz", "aspect_ratio": "9:16",
                         "max_duration_s": 60})
    base.update(kw)
    return ProviderRequest(**base)


def run(a, r=None, timeout=300.0, cancel=None):
    return a.execute(r or vreq(), timeout_s=timeout, cancel=cancel or CancelToken())


def expect(a, kind, charge, r=None, **kw):
    with pytest.raises(ProviderError) as ei:
        run(a, r, **kw)
    assert ei.value.kind is kind and ei.value.charge is charge, (ei.value.kind, ei.value.charge, ei.value.message)
    return ei.value


# ---- success path ------------------------------------------------------------------------------------------------
def test_success_submits_once_polls_downloads_and_returns_a_video_ref():
    a, t, _ = adapter({("POST", "/v3/videos"): [CREATED], ("GET", "/v3/videos/v123"): [PROCESSING, DONE],
                       ("GET", "files2.heygen.ai"): [DOWNLOAD]})
    resp = run(a)
    posts = [c for c in t.calls if c["method"] == "POST"]
    assert len(posts) == 1
    h, b = posts[0]["headers"], posts[0]["body"]
    assert h["Idempotency-Key"] == vreq().idempotency_key and h["X-Api-Key"] == FAKE_KEY
    assert b["type"] == "avatar" and b["engine"] == {"type": ENGINE} and b["resolution"] == "1080p"
    assert b["service_tier"] == "default" and b["aspect_ratio"] == "9:16" and b["output_format"] == "mp4"
    assert b["avatar_id"] == "look_abc" and b["voice_id"] == "voice_xyz" and "callback_url" not in b
    assert resp.asset.kind is MediaKind.VIDEO and resp.asset.mime_type == "video/mp4"
    assert resp.asset.synthetic is False and resp.synthetic is False
    assert resp.asset.request_id == "v123" and resp.provider_request_ref == "v123"
    assert resp.asset.duration_ms == 42300 and resp.asset.byte_size == len(MP4)
    assert resp.usage.output_units == 60 and resp.usage.cost_status == "ESTIMATED"  # whole-minute bound
    assert a.asset_reader(resp.asset) == MP4
    # the download carries no API key
    assert "X-Api-Key" not in [c for c in t.calls if "files2" in c["url"]][0]["headers"]


def test_billed_seconds_and_host_allow_list():
    assert billed_seconds(42.3, 60) == 60 and billed_seconds(61, 60) == 120 and billed_seconds(42.3, 1) == 43
    sfx = ("heygen.ai", "heygen.com")
    assert host_allowed("https://files2.heygen.ai/x", sfx) and host_allowed("https://heygen.com/x", sfx)
    for bad in ("http://files2.heygen.ai/x", "https://heygen.ai.evil.example/x", "https://evilheygen.ai/x",
                "https://169.254.169.254/x", "file:///etc/passwd"):
        assert not host_allowed(bad, sfx), bad


# ---- refusals before any call ------------------------------------------------------------------------------------
def test_disabled_unconfigured_and_unsupported_make_no_call():
    a, t, _ = adapter({}, cfg=config(enabled=False))
    expect(a, ErrorKind.PROVIDER_DISABLED, ChargeStatus.NONE)
    a, t2, _ = adapter({}, env={})
    expect(a, ErrorKind.AUTHENTICATION, ChargeStatus.NONE)
    a, t3, _ = adapter({})
    expect(a, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, r=vreq(model_id="avatar_iv"))  # engine not pinned
    expect(a, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE,
           r=vreq(options={**vreq().options, "service_tier": "fast"}))
    expect(a, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, r=vreq(options={**vreq().options, "speed": 3}))
    with pytest.raises(ProviderError) as ei:
        a.execute(vreq(operation=Operation.TEXT, input_texts=(), options={}), timeout_s=1, cancel=CancelToken())
    assert ei.value.kind is ErrorKind.UNSUPPORTED
    assert t.calls == t2.calls == t3.calls == []


# ---- submission errors -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("resp,kind,charge,retryable", [
    (err(402, "insufficient_credit"), ErrorKind.QUOTA_EXHAUSTED, ChargeStatus.NONE, False),
    (err(429, "rate_limit_exceeded", {"retry-after": "7"}), ErrorKind.RATE_LIMITED, ChargeStatus.NONE, True),
    (err(429, "quota_exceeded"), ErrorKind.QUOTA_EXHAUSTED, ChargeStatus.NONE, False),
    (err(401, "unauthorized"), ErrorKind.AUTHENTICATION, ChargeStatus.NONE, False),
    (err(403, "insufficient_api_key_scope"), ErrorKind.AUTHENTICATION, ChargeStatus.NONE, False),
    (err(400, "invalid_parameter"), ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, False),
    (err(404, "avatar_not_found"), ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, False),
    (err(410, "endpoint_retired"), ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, False),
    (err(409, "request_in_progress"), ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE, False),
    (err(503, "service_unavailable"), ErrorKind.SERVER_ERROR, ChargeStatus.NONE, True),
    (err(504, "gateway_timeout"), ErrorKind.SERVER_ERROR, ChargeStatus.POSSIBLE, False),
])
def test_create_errors_are_classified(resp, kind, charge, retryable):
    a, t, _ = adapter({("POST", "/v3/videos"): [resp]})
    e = expect(a, kind, charge)
    assert e.retryable is retryable
    if kind is ErrorKind.RATE_LIMITED:
        assert e.retry_after_s == 7.0
    assert FAKE_KEY not in str(e) and FAKE_KEY not in e.message


def test_transport_failures_on_create():
    a, _, _ = adapter({("POST", "/v3/videos"): [TransportError("connect", "refused")]})
    assert expect(a, ErrorKind.CONNECT_TIMEOUT, ChargeStatus.NONE).retryable
    a, _, _ = adapter({("POST", "/v3/videos"): [TransportError("read", "timeout")]})
    assert not expect(a, ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE).retryable
    a, _, _ = adapter({("POST", "/v3/videos"): [ok({"data": {}})]})
    expect(a, ErrorKind.RESPONSE_INVALID, ChargeStatus.POSSIBLE)


# ---- after submission: every uncertainty keeps the video id for reconciliation ---------------------------------
def test_poll_deadline_is_uncertain_with_the_video_ref():
    a, t, clk = adapter({("POST", "/v3/videos"): [CREATED], ("GET", "/v3/videos/v123"): [PROCESSING]})
    e = expect(a, ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE, timeout=55.0)
    assert e.provider_request_ref == "v123" and not e.retryable
    assert clk.t == pytest.approx(55.0) and len([c for c in t.calls if c["method"] == "POST"]) == 1


def test_transient_status_errors_keep_polling():
    a, _, _ = adapter({("POST", "/v3/videos"): [CREATED],
                       ("GET", "/v3/videos/v123"): [err(503, "service_unavailable"), err(429, "rate_limit_exceeded"),
                                                    TransportError("read", "t"), DONE],
                       ("GET", "files2.heygen.ai"): [DOWNLOAD]})
    assert run(a).provider_request_ref == "v123"


def test_failed_render_is_not_charged_and_policy_refusal_is_classified():
    failed = ok({"data": {"id": "v123", "status": "failed", "failure_code": "moderation_rejected"}})
    a, _, _ = adapter({("POST", "/v3/videos"): [CREATED], ("GET", "/v3/videos/v123"): [failed]})
    e = expect(a, ErrorKind.CONTENT_POLICY, ChargeStatus.NONE)
    assert e.provider_request_ref == "v123" and not e.retryable
    other = ok({"data": {"id": "v123", "status": "failed", "failure_code": "generation_failed"}})
    a, _, _ = adapter({("POST", "/v3/videos"): [CREATED], ("GET", "/v3/videos/v123"): [other]})
    assert not expect(a, ErrorKind.RESPONSE_INVALID, ChargeStatus.NONE).retryable


@pytest.mark.parametrize("done,download,kind", [
    (ok({"data": {"id": "v123", "status": "completed", "video_url": DL, "duration": 75}}), DOWNLOAD,
     ErrorKind.BUDGET_EXCEEDED),                                                    # longer than the 60 s bound
    (ok({"data": {"id": "v123", "status": "completed", "video_url": "https://evil.example/v.mp4",
                  "duration": 10}}), DOWNLOAD, ErrorKind.RESPONSE_INVALID),         # host not allow-listed
    (DONE, HttpResponse(200, {}, b"<html>not a video</html>"), ErrorKind.RESPONSE_INVALID),
    (DONE, HttpResponse(403, {}, b"expired"), ErrorKind.RESPONSE_INVALID),
    (ok({"data": {"id": "v123", "status": "completed"}}), DOWNLOAD, ErrorKind.RESPONSE_INVALID),
])
def test_completed_but_unusable_is_a_confirmed_charge_held_for_reconciliation(done, download, kind):
    a, t, _ = adapter({("POST", "/v3/videos"): [CREATED], ("GET", "/v3/videos/v123"): [done],
                       ("GET", "files2.heygen.ai"): [download], ("GET", "evil.example"): [DOWNLOAD]})
    e = expect(a, kind, ChargeStatus.CONFIRMED)
    assert e.provider_request_ref == "v123" and not e.retryable
    assert not any("evil.example" in c["url"] for c in t.calls)


def test_cancel_after_submission_is_a_possible_charge():
    cancel = CancelToken()
    a, _, clk = adapter({("POST", "/v3/videos"): [CREATED], ("GET", "/v3/videos/v123"): [PROCESSING]})
    orig = clk.sleep

    def sleep_then_cancel(s):
        orig(s)
        cancel.cancel()

    a._sleep = sleep_then_cancel
    e = expect(a, ErrorKind.CANCELLED, ChargeStatus.POSSIBLE, cancel=cancel)
    assert e.provider_request_ref == "v123"
    pre = CancelToken()
    pre.cancel()
    a2, t2, _ = adapter({})
    expect(a2, ErrorKind.CANCELLED, ChargeStatus.NONE, cancel=pre)
    assert t2.calls == []


def test_retrieve_video_completes_an_uncertain_render_later_without_spend():
    t = FakeTransport({("GET", "/v3/videos/v123"): [DONE], ("GET", "files2.heygen.ai"): [DOWNLOAD]})
    c = HeyGenClient(config(), transport=t, environ=ENV)
    store = MockAssetStore(synthetic=False)
    ref = retrieve_video(c, "v123", store.sink, model_id=ENGINE)
    assert ref.kind is MediaKind.VIDEO and ref.request_id == "v123" and not ref.synthetic
    assert all(call["method"] == "GET" for call in t.calls)
    t2 = FakeTransport({("GET", "/v3/videos/v123"): [PROCESSING]})
    with pytest.raises(ProviderError):
        retrieve_video(HeyGenClient(config(), transport=t2, environ=ENV), "v123", store.sink, model_id=ENGINE)


# ---- catalog reads -----------------------------------------------------------------------------------------------
def test_catalog_pages_and_parses_without_secrets():
    looks1 = ok({"data": [{"id": "look_1", "name": "Ana", "avatar_type": "digital_twin",
                           "supported_api_engines": ["heygen-avatar-6", "bogus"], "default_voice_id": "voice_1"}],
                 "has_more": True, "next_token": "tok2"})
    looks2 = ok({"data": [{"id": "look_2", "name": "Ben"}, {"id": "../bad"}], "has_more": False, "next_token": None})
    voices = ok({"data": [{"voice_id": "voice_1", "name": "V", "language": "en", "status": "ACTIVE"}],
                 "has_more": False})
    me = ok({"data": {"billing_type": "wallet", "wallet": {"remaining_balance": 12.5, "currency": "usd"}}})
    t = FakeTransport({("GET", "/v3/avatars/looks"): [looks1, looks2], ("GET", "/v3/models/audio/voices"): [voices],
                       ("GET", "/v3/users/me"): [me]})
    c = HeyGenClient(config(), transport=t, environ=ENV)
    looks = c.list_avatar_looks(avatar_type="digital_twin", ownership="private")
    assert [x.avatar_id for x in looks] == ["look_1", "look_2"]
    assert looks[0].supported_api_engines == ("heygen-avatar-6",)
    assert "token=tok2" in t.calls[1]["url"] and "avatar_type=digital_twin" in t.calls[0]["url"]
    assert [v.voice_id for v in c.list_voices()] == ["voice_1"]
    w = c.wallet()
    assert (w.billing_type, w.remaining_balance, w.currency) == ("wallet", 12.5, "usd")
    assert FAKE_KEY not in repr(c)
    with pytest.raises(ValueError):
        c.list_avatar_looks(avatar_type="anything")


# ---- config + hygiene --------------------------------------------------------------------------------------------
def test_config_parsing_fails_closed():
    good = {"providers": {"heygen": {"enabled": False, "api_key_env": "HEYGEN_API_KEY",
                                     "engine_resolutions": {ENGINE: "1080p", "avatar_iv": "720p"},
                                     "billing_increment_s": 60}}}
    cfg = heygen_config_from(good)
    assert cfg.enabled is False and cfg.engine_resolutions[ENGINE] == "1080p"
    assert cfg.api_key_ref.env_var == "HEYGEN_API_KEY"
    for bad in ({"surprise": 1}, {"engine_resolutions": {ENGINE: "720p"}}, {"engine_resolutions": {"sora": "1080p"}},
                {"base_url": "http://api.heygen.com"}, {"billing_increment_s": 0}, {"enabled": "yes"},
                {"download_host_suffixes": ["Evil Host"]}):
        with pytest.raises(ValueError):
            heygen_config_from({"providers": {"heygen": bad}})
    with pytest.raises(ValueError):
        heygen_config_from({"providers": {}})


def test_key_never_in_repr_health_or_errors():
    a, _, _ = adapter({("POST", "/v3/videos"): [err(401, "unauthorized")]})
    assert FAKE_KEY not in repr(a) and FAKE_KEY not in json.dumps(a.health())
    assert a.health()["configured"] is True and a.health()["synthetic"] is False
    e = expect(a, ErrorKind.AUTHENTICATION, ChargeStatus.NONE)
    assert FAKE_KEY not in repr(e) and a.health()["last_error_kind"] == "authentication"
