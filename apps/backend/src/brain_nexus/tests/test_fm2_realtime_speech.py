"""Final mission fm-2-ai: speech over the Realtime API + strict cost bounds. DB-free; zero sockets.

The real ``openai.OpenAI`` client (installed SDK 3.63.0) and its real ``RealtimeConnection`` run end to end; only the
WebSocket itself is replaced (``openai.lib._websocket._connect_sync`` -> an in-process fake that answers scripted
server events when it receives the matching client event). Nothing can leave the process. A fake key is set in a
test-only env var name.
"""

from __future__ import annotations

import base64
import json
import threading
import time
import wave
import io

import openai
import pytest

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors import model_routing as mr
from brain_nexus.connectors.adapters import openai_adapter as oa
from brain_nexus.connectors.adapters import openai_realtime_speech as rt
from brain_nexus.connectors.adapters.mock_media import MockAssetStore
from brain_nexus.connectors.provider_types import (
    CancelToken,
    ChargeStatus,
    ContentPart,
    ErrorKind,
    MediaAssetRef,
    MediaKind,
    Message,
    Operation,
    ProviderError,
    ProviderRequest,
    RateSnapshot,
    SecretRef,
    Usage,
)
from brain_nexus.connectors.usage_cost_b8a import actual_cost

KEY_ENV = "BN_TEST_FAKE_OPENAI_KEY"
FAKE_KEY = "test-not-a-key-rt-91c2"
MODEL = "rt-model-a"
PCM = b"\x01\x00\x02\x00" * 600  # 2,400 bytes = 50 ms of 24 kHz 16-bit mono


class FakeWS:
    """Scripted WebSocket: on each client event type, queue the configured server events."""

    def __init__(self, script: dict[str, list[dict]]):
        self.script = {k: list(v) for k, v in script.items()}
        self.sent: list[dict] = []
        self.inbox: list[bytes] = []
        self.cv = threading.Condition()
        self.closed = False
        self._queue(self.script.pop("__open__", []))

    def _queue(self, events: list[dict]) -> None:
        with self.cv:
            self.inbox.extend(json.dumps(e).encode() for e in events)
            self.cv.notify_all()

    def send(self, data):
        ev = json.loads(data)
        self.sent.append(ev)
        self._queue(self.script.pop(ev["type"], []))

    def recv(self, decode=None, timeout=None):
        from websockets.exceptions import ConnectionClosedError

        with self.cv:
            while not self.inbox and not self.closed:
                self.cv.wait(0.01)
            if self.inbox:
                return self.inbox.pop(0)
            raise ConnectionClosedError(None, None)

    def close(self, code=1000, reason=""):
        with self.cv:
            self.closed = True
            self.cv.notify_all()


@pytest.fixture
def ws(monkeypatch):
    monkeypatch.setenv(KEY_ENV, FAKE_KEY)
    holder: dict = {"urls": []}

    def install(script=None, exc: BaseException | None = None):
        def connect(uri, **options):
            holder["urls"].append(uri)
            holder["options"] = options
            if exc is not None:
                raise exc
            holder["ws"] = FakeWS(script or {})
            return holder["ws"]

        import openai.lib._websocket as w

        monkeypatch.setattr(w, "_connect_sync", connect)
        return holder

    return install


@pytest.fixture(autouse=True)
def _no_default_factory(monkeypatch):
    def boom(**_):
        raise AssertionError("default client factory must never run in tests")

    monkeypatch.setattr(oa, "_default_client_factory", boom)


def adapter(store=None, **cfg):
    store = store or MockAssetStore()

    def factory(**kwargs):
        return openai.OpenAI(**kwargs)

    config = oa.OpenAIAdapterConfig(enabled=True, api_key_ref=SecretRef(env_var=KEY_ENV),
                                    base_url="https://api.example.invalid/v1", realtime_speech_models=(MODEL,), **cfg)
    return oa.OpenAIAdapter(config, client_factory=factory, asset_sink=store.sink, asset_reader=store.reader)


def sreq(text="Hello there.", **kw) -> ProviderRequest:
    base = dict(idempotency_key="idem-speech-0001", correlation_id="corr-s", tenant_id="tenant-a", brand_id="brand-a1",
                provider_id="openai", operation=Operation.SPEECH, model_id=MODEL, input_texts=(text,),
                max_output_units=400, options={"voice": "marin"})
    base.update(kw)
    return ProviderRequest(**base)


def audio_events(chunks=(PCM,), *, status="completed", usage=True, reason=None):
    evs = [{"type": "response.created", "event_id": "e1", "response": {"id": "resp_abc123", "status": "in_progress"}}]
    for i, c in enumerate(chunks):
        evs.append({"type": "response.output_audio.delta", "event_id": f"d{i}", "response_id": "resp_abc123",
                    "item_id": "item_1", "output_index": 0, "content_index": 0,
                    "delta": base64.b64encode(c).decode()})
    resp = {"id": "resp_abc123", "status": status}
    if reason:
        resp["status_details"] = {"type": status, "reason": reason}
    if usage:
        resp["usage"] = {"input_tokens": 40, "output_tokens": 130, "total_tokens": 170,
                         "input_token_details": {"text_tokens": 40, "cached_tokens": 0},
                         "output_token_details": {"audio_tokens": 120, "text_tokens": 10}}
    evs.append({"type": "response.done", "event_id": "d", "response": resp})
    return evs


OPEN = [{"type": "session.created", "event_id": "s0", "session": {"type": "realtime", "id": "sess_1"}}]
UPDATED = [{"type": "session.updated", "event_id": "s1", "session": {"type": "realtime", "id": "sess_1"}}]


def run(a, r, timeout_s=5.0, cancel=None):
    return a.execute(r, timeout_s=timeout_s, cancel=cancel or CancelToken())


# ---- happy path through the real SDK connection -----------------------------------------------------------------
def test_realtime_speech_produces_wav_asset_with_audio_usage(ws):
    h = ws({"__open__": OPEN, "session.update": UPDATED, "response.create": audio_events((PCM, PCM))})
    store = MockAssetStore()
    r = run(adapter(store), sreq("Read this script."))
    assert h["urls"][0].startswith("wss://api.example.invalid/v1/realtime") and f"model={MODEL}" in h["urls"][0]
    assert h["options"]["open_timeout"] <= 5 and h["options"]["compression"] is None
    sent = h["ws"].sent
    assert [e["type"] for e in sent] == ["session.update", "response.create"]
    sess = sent[0]["session"]
    assert sess["type"] == "realtime" and sess["output_modalities"] == ["audio"] and sess["max_output_tokens"] == 400
    assert sess["audio"]["output"] == {"voice": "marin", "format": {"type": "audio/pcm", "rate": 24000}}
    assert sess["audio"]["input"]["turn_detection"] is None
    rc = sent[1]["response"]
    assert rc["conversation"] == "none" and rc["max_output_tokens"] == 400 and rc["output_modalities"] == ["audio"]
    # the script is USER content, never an instruction
    assert rc["input"] == [{"type": "message", "role": "user",
                            "content": [{"type": "input_text", "text": "Read this script."}]}]
    assert "Read this script." not in rc["instructions"]
    assert r.asset.kind is MediaKind.AUDIO and r.asset.mime_type == "audio/wav" and r.asset.synthetic is False
    assert r.asset.duration_ms == 100 and r.provider_request_ref == "resp_abc123"
    with wave.open(io.BytesIO(store.reader(r.asset))) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 24000)
    assert (r.usage.input_units, r.usage.output_units, r.usage.audio_output_units) == (40, 130, 120)
    assert FAKE_KEY not in r.model_dump_json() and h["ws"].closed


# ---- failure classification: charge NONE before response.create, POSSIBLE/CONFIRMED after ------------------------
def test_error_before_response_request_is_not_charged_and_retryable(ws):
    h = ws({"__open__": OPEN, "session.update": [{"type": "error", "event_id": "x", "error": {
        "type": "invalid_request_error", "code": "rate_limit_exceeded", "message": "slow"}}]})
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq())
    assert e.value.kind is ErrorKind.RATE_LIMITED and e.value.charge is ChargeStatus.NONE and e.value.retryable
    assert [x["type"] for x in h["ws"].sent] == ["session.update"]


def test_error_after_response_request_is_possible_charge_never_retried(ws):
    ws({"__open__": OPEN, "session.update": UPDATED, "response.create": [
        {"type": "error", "event_id": "x", "error": {"type": "server_error", "message": "boom"}}]})
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq())
    assert e.value.kind is ErrorKind.SERVER_ERROR and e.value.charge is ChargeStatus.POSSIBLE
    assert not e.value.retryable


@pytest.mark.parametrize("status,reason,kind", [
    ("incomplete", "max_output_tokens", ErrorKind.RESPONSE_INVALID),
    ("incomplete", "content_filter", ErrorKind.CONTENT_POLICY),
    ("failed", None, ErrorKind.SERVER_ERROR),
    ("cancelled", "client_cancelled", ErrorKind.CANCELLED)])
def test_unfinished_response_is_confirmed_charge_and_refused(ws, status, reason, kind):
    ws({"__open__": OPEN, "session.update": UPDATED,
        "response.create": audio_events(status=status, reason=reason)})
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq())
    assert e.value.kind is kind and e.value.charge is ChargeStatus.CONFIRMED and not e.value.retryable


def test_done_without_usage_is_possible_charge(ws):
    ws({"__open__": OPEN, "session.update": UPDATED, "response.create": audio_events(status="failed", usage=False)})
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq())
    assert e.value.charge is ChargeStatus.POSSIBLE


def test_completed_without_audio_is_invalid(ws):
    ws({"__open__": OPEN, "session.update": UPDATED, "response.create": audio_events(chunks=())})
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq())
    assert e.value.kind is ErrorKind.RESPONSE_INVALID and e.value.charge is ChargeStatus.CONFIRMED


def test_audio_beyond_the_token_bound_is_aborted(ws):
    big = b"\x00" * (10 * 2400 * 2 + 2)  # max_output_units=10 => at most 10 x 50 ms (x2 slack) of audio
    h = ws({"__open__": OPEN, "session.update": UPDATED, "response.create": audio_events(chunks=(big,))})
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq(max_output_units=10))
    assert e.value.kind is ErrorKind.RESPONSE_INVALID and e.value.charge is ChargeStatus.POSSIBLE
    assert h["ws"].closed


def test_deadline_after_request_is_read_timeout_uncertain(ws):
    h = ws({"__open__": OPEN, "session.update": UPDATED, "response.create": [
        {"type": "response.created", "event_id": "e1", "response": {"id": "resp_slow", "status": "in_progress"}}]})
    t0 = time.monotonic()
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq(), timeout_s=0.3)
    assert time.monotonic() - t0 < 3
    assert e.value.kind is ErrorKind.READ_TIMEOUT and e.value.charge is ChargeStatus.POSSIBLE
    assert e.value.provider_request_ref == "resp_slow" and h["ws"].closed


def test_deadline_before_request_is_connect_timeout_not_charged(ws):
    ws({"__open__": OPEN})  # never acknowledges session.update
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq(), timeout_s=0.2)
    assert e.value.kind is ErrorKind.CONNECT_TIMEOUT and e.value.charge is ChargeStatus.NONE and e.value.retryable


def test_cancel_during_stream_is_uncertain(ws):
    ws({"__open__": OPEN, "session.update": UPDATED, "response.create": [
        {"type": "response.created", "event_id": "e1", "response": {"id": "resp_c", "status": "in_progress"}}]})
    tok = CancelToken()
    threading.Timer(0.15, tok.cancel).start()
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq(), timeout_s=5, cancel=tok)
    assert e.value.kind is ErrorKind.CANCELLED and e.value.charge is ChargeStatus.POSSIBLE


def test_cancelled_before_send_never_connects(ws):
    h = ws({"__open__": OPEN})
    tok = CancelToken()
    tok.cancel()
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq(), cancel=tok)
    assert e.value.kind is ErrorKind.CANCELLED and not h["urls"]


def test_handshake_429_is_rate_limited_with_retry_after(ws):
    from websockets.datastructures import Headers
    from websockets.exceptions import InvalidStatus
    from websockets.http11 import Response

    h = ws(exc=InvalidStatus(Response(429, "Too Many Requests", Headers({"retry-after": "7"}), b"{}")))
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq())
    assert e.value.kind is ErrorKind.RATE_LIMITED and e.value.retry_after_s == 7.0
    assert e.value.charge is ChargeStatus.NONE and e.value.retryable and len(h["urls"]) == 1


@pytest.mark.parametrize("status,kind", [(401, ErrorKind.AUTHENTICATION), (503, ErrorKind.SERVER_ERROR),
                                         (400, ErrorKind.INVALID_REQUEST)])
def test_handshake_status_classification(ws, status, kind):
    from websockets.datastructures import Headers
    from websockets.exceptions import InvalidStatus
    from websockets.http11 import Response

    ws(exc=InvalidStatus(Response(status, "x", Headers(), b"")))
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq())
    assert e.value.kind is kind and e.value.charge is ChargeStatus.NONE


def test_handshake_quota_body_is_not_retryable(ws):
    from websockets.datastructures import Headers
    from websockets.exceptions import InvalidStatus
    from websockets.http11 import Response

    ws(exc=InvalidStatus(Response(429, "x", Headers(), b'{"error":{"code":"insufficient_quota"}}')))
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq())
    assert e.value.kind is ErrorKind.QUOTA_EXHAUSTED and not e.value.retryable


def test_connect_os_error_is_connect_timeout(ws):
    ws(exc=ConnectionRefusedError("refused"))
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq())
    assert e.value.kind is ErrorKind.CONNECT_TIMEOUT and e.value.retryable


# ---- validation before any connection ---------------------------------------------------------------------------
@pytest.mark.parametrize("kw,kind", [
    ({"options": {"voice": "not-a-voice"}}, ErrorKind.INVALID_REQUEST),
    ({"options": {}}, ErrorKind.INVALID_REQUEST),
    ({"options": {"voice": "marin", "response_format": "mp3"}}, ErrorKind.UNSUPPORTED),
    ({"max_output_units": 5000}, ErrorKind.INVALID_REQUEST),
    ({"input_texts": ("x" * 2001,)}, ErrorKind.INVALID_REQUEST),
    ({"input_texts": ("a", "b")}, ErrorKind.INVALID_REQUEST),
    ({"options": {"voice": "marin", "instructions": "x" * 501}}, ErrorKind.INVALID_REQUEST)])
def test_realtime_speech_validation_never_connects(ws, kw, kind):
    h = ws({"__open__": OPEN})
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq(**kw))
    assert e.value.kind is kind and not h["urls"]


def test_disabled_adapter_and_unlisted_model_never_connect(ws, monkeypatch):
    h = ws({"__open__": OPEN})
    with pytest.raises(ProviderError) as e:
        run(adapter(), sreq(model_id="some-other-tts"))
    assert e.value.kind is ErrorKind.UNSUPPORTED and not h["urls"]
    off = oa.OpenAIAdapter(oa.OpenAIAdapterConfig(enabled=False, realtime_speech_models=(MODEL,)))
    with pytest.raises(ProviderError) as e:
        run(off, sreq())
    assert e.value.kind is ErrorKind.PROVIDER_DISABLED and not h["urls"]


def test_adapter_config_from_reads_realtime_keys():
    cfg = oa.adapter_config_from({"providers": {"openai": {"enabled": False, "realtime_speech_models": [MODEL],
                                                           "realtime_max_script_chars": 1500}}})
    assert cfg.realtime_speech_models == (MODEL,) and cfg.realtime_max_script_chars == 1500
    assert cfg.legacy_speech_enabled is False
    for bad in ({"realtime_speech_models": "x"}, {"legacy_speech_enabled": "yes"}, {"realtime_max_script_chars": 0}):
        with pytest.raises(ValueError):
            oa.adapter_config_from({"providers": {"openai": bad}})


def test_sdk_declares_the_realtime_surface_used():
    from openai.resources.realtime.realtime import Realtime
    import inspect
    import typing

    from openai.types.realtime import realtime_response_create_params_param as rcp

    params = inspect.signature(Realtime.connect).parameters
    assert {"model", "max_retries", "websocket_connection_options", "on_reconnecting"} <= set(params)
    hints = typing.get_type_hints(rcp.RealtimeResponseCreateParamsParam)
    assert {"max_output_tokens", "output_modalities", "conversation", "input", "instructions"} <= set(hints)
    assert {"marin", "cedar", "alloy"} <= rt.sdk_voices()


# ---- strict cost bounds -----------------------------------------------------------------------------------------
RT_RATE = RateSnapshot(provider_id="openai", model_id=MODEL, version="t", unit="1k_tokens",
                       input_microcredits_per_unit=600, output_microcredits_per_unit=2400,
                       audio_output_microcredits_per_unit=20000, cached_input_microcredits_per_unit=60,
                       source="OWNER_VERIFIED")


def test_speech_estimate_needs_audio_price_and_uses_the_higher_output_rate():
    r = sreq("x" * 1000, max_output_units=4096)
    no_audio = RT_RATE.model_copy(update={"audio_output_microcredits_per_unit": None})
    assert gp.estimate_cost(r, no_audio) is None  # token-priced speech without an audio price: refuse
    est = gp.estimate_cost(r, RT_RATE)
    # input: 1000 script bytes + 16 framing + 256 speech framing => 2 buckets; output 4096 => 5 buckets at 20,000
    # home lane A (2026-12-21), intentional change: + per-bucket rounding headroom (2 input units, 1 output unit for
    # the separate text/audio buckets), because settlement rounds each bucket up and could exceed the old bound
    assert est == (2 + 2) * 600 + (5 + 1) * 20000
    assert est <= 122_400  # <= USD 0.1224 per speech request at the docs-read prices


def test_actual_cost_prices_audio_and_text_output_separately():
    u = Usage(input_units=40, output_units=130, audio_output_units=120)
    assert actual_cost(u, RT_RATE) == 1 * 600 + 1 * 2400 + 1 * 20000
    assert actual_cost(Usage(input_units=40, output_units=130), RT_RATE) == 600 + 20000  # split unknown => higher
    no_audio = RT_RATE.model_copy(update={"audio_output_microcredits_per_unit": None})
    assert actual_cost(u, no_audio) is None
    assert actual_cost(Usage(input_units=40, output_units=10, audio_output_units=11), RT_RATE) is None


def _text_req(text: str, **kw) -> ProviderRequest:
    return ProviderRequest(idempotency_key="idem-text-00001", correlation_id="c", tenant_id="t", brand_id=None,
                           provider_id="openai", operation=Operation.TEXT, model_id="m", max_output_units=16,
                           messages=(Message(role="user", trusted=True, parts=(ContentPart(kind="text", text=text),)),),
                           **kw)


TOKEN_RATE = RateSnapshot(provider_id="openai", model_id="m", version="t", unit="token",
                          input_microcredits_per_unit=1, output_microcredits_per_unit=5, source="OWNER_VERIFIED")


def test_real_token_estimate_bounds_non_latin_text_by_utf8_bytes():
    text = "数字" * 50 + "1 2 3 4 5 " * 10  # 100 CJK chars (300 bytes) + 100 ASCII
    r = _text_req(text)
    est = gp.estimate_cost(r, TOKEN_RATE)
    assert est == (300 + 100 + 16) * 1 + 16 * 5
    # the synthetic (mock) path keeps its cheaper heuristic; money paths never use it
    assert gp.estimate_cost(r, TOKEN_RATE.model_copy(update={"source": "SYNTHETIC"})) < est


def _img_asset() -> MediaAssetRef:
    return MediaAssetRef(asset_id="asset-1", kind=MediaKind.IMAGE, mime_type="image/png", sha256="0" * 64,
                         byte_size=10, storage_ref="mock://assets/x", synthetic=True)


def test_multimodal_input_needs_an_owner_verified_per_image_bound():
    r = ProviderRequest(idempotency_key="idem-mm-000001", correlation_id="c", tenant_id="t", brand_id=None,
                        provider_id="openai", operation=Operation.STRUCTURED, model_id="m", max_output_units=16,
                        json_schema={"type": "object"}, schema_name="s",
                        messages=(Message(role="user", trusted=False, parts=(
                            ContentPart(kind="text", text="describe"), ContentPart(kind="image_ref",
                                                                                   asset=_img_asset()))),))
    assert gp.estimate_cost(r, TOKEN_RATE) is None  # COST_UNKNOWN without a bound
    bounded = TOKEN_RATE.model_copy(update={"image_input_max_units_per_image": 3000})
    schema_bytes = len(json.dumps({"type": "object"}, sort_keys=True))
    assert gp.estimate_cost(r, bounded) == (8 + schema_bytes + 16 + 3000) * 1 + 16 * 5


def test_image_generation_never_token_estimated_and_real_image_cost_is_ceiling_only():
    img = ProviderRequest(idempotency_key="idem-img-000001", correlation_id="c", tenant_id="t", brand_id=None,
                          provider_id="openai", operation=Operation.IMAGE, model_id="m",
                          messages=(Message(role="user", trusted=False, parts=(ContentPart(kind="text", text="a"),)),),
                          options={"size": "1024x1024", "quality": "low", "n": 1})
    assert gp.estimate_cost(img, TOKEN_RATE) is None
    per_image = RateSnapshot(provider_id="openai", model_id="m", version="t", unit="image",
                             input_microcredits_per_unit=0, output_microcredits_per_unit=40000, source="OWNER_VERIFIED")
    assert gp.estimate_cost(img, per_image) == 40000
    # the provider reports image TOKENS: never multiplied by a per-image price (UNKNOWN => keep the ceiling)
    assert actual_cost(Usage(input_units=50, output_units=1056), per_image) is None


def test_image_ceiling_admits_exactly_one_image():
    ceil = {("openai", "m", "1024x1024", "low"): mr.ImageCeiling("openai", "m", "1024x1024", "low", 30000,
                                                                  "OWNER_VERIFIED")}
    rates = {("openai", "m"): RateSnapshot(provider_id="openai", model_id="m", version="t", unit="image",
                                           input_microcredits_per_unit=0, output_microcredits_per_unit=40000,
                                           source="OWNER_VERIFIED")}

    def img(n):
        return ProviderRequest(idempotency_key="idem-img-000002", correlation_id="c", tenant_id="t", brand_id=None,
                               provider_id="openai", operation=Operation.IMAGE, model_id="m",
                               messages=(Message(role="user", trusted=False,
                                                 parts=(ContentPart(kind="text", text="a"),)),),
                               options={"size": "1024x1024", "quality": "low", "n": n})

    assert mr.image_ceiling_problem(img(1), ceil, rates) is None
    assert mr.image_ceiling_problem(img(2), ceil, rates) == "IMAGE_COUNT_INVALID"


# ---- HTTP path: 429 billing codes and 503 Retry-After (real SDK on an httpx2 MockTransport) ---------------------
def _http_adapter(monkeypatch, status, body, headers=None):
    import httpx2

    monkeypatch.setenv(KEY_ENV, FAKE_KEY)
    sent = []

    def handler(request):
        sent.append(request)
        return httpx2.Response(status, headers=headers or {}, json=body)

    def factory(**kwargs):
        return openai.OpenAI(**kwargs, http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))

    cfg = oa.OpenAIAdapterConfig(enabled=True, api_key_ref=SecretRef(env_var=KEY_ENV),
                                 base_url="https://api.example.invalid/v1")
    return oa.OpenAIAdapter(cfg, client_factory=factory), sent


@pytest.mark.parametrize("code", ["credit_balance_exhausted", "project_spend_limit_exceeded",
                                  "organization_spend_limit_exceeded", "api_key_spend_limit_exceeded",
                                  "organization_usage_limit_exceeded"])
def test_429_billing_codes_are_quota_exhausted_never_retried(monkeypatch, code):
    a, sent = _http_adapter(monkeypatch, 429, {"error": {"message": "m", "type": "insufficient_quota", "code": code}})
    with pytest.raises(ProviderError) as e:
        run(a, _text_req("hi").model_copy(update={"brand_id": "b"}))
    assert e.value.kind is ErrorKind.QUOTA_EXHAUSTED and not e.value.retryable and len(sent) == 1


def test_503_overloaded_honours_retry_after_ms(monkeypatch):
    a, _ = _http_adapter(monkeypatch, 503, {"error": {"message": "m", "type": "server_error",
                                                       "code": "server_is_overloaded"}},
                         headers={"retry-after-ms": "1500"})
    with pytest.raises(ProviderError) as e:
        run(a, _text_req("hi"))
    assert e.value.kind is ErrorKind.SERVER_ERROR and e.value.retry_after_s == 1.5 and e.value.retryable


def test_backoff_uses_retry_after_capped():
    s = gp.GatewaySettings()
    assert gp.backoff_delay(1, s, 0.0, 1.5) == 1.5
    # home lane A (2026-12-21): above the cap the gateway stops instead of retrying before Retry-After elapses
    assert gp.backoff_delay(1, s, 0.0, 10_000) == float("inf")
