"""Mission 45 (V4C04, V4TEST04; PROPOSED): a second engine for pictures and moving scenes behind the same gateway, off until a
person opens it. ElevenLabs is a stand-in at its network edge here: nothing is called and nothing is bought."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors import provider_setup
from brain_nexus.connectors.adapters import elevenlabs_adapter as el
from brain_nexus.connectors.adapters import elevenlabs_flows as flows
from brain_nexus.connectors.adapters.heygen_adapter import HttpResponse, TransportError
from brain_nexus.connectors.provider_types import CancelToken, ChargeStatus, ErrorKind, MediaKind, Operation, ProviderError
from brain_nexus.media import clip_tasks as ct
from brain_nexus.media import provider_accounts as pa
from brain_nexus.media import provider_hold as ph
from brain_nexus.media import provider_tasks as pt
from brain_nexus.media.provider_pipeline import ProviderPipeline
from brain_nexus.media.provider_routing import Ask, choose
from brain_nexus.tests.media_b6_fixtures import mp4_bytes

PICTURE, CLIP = "gemini-3-pro-image", "bytedance-seedance-v2.5"
KEY = "not-a-key-only-a-test"
ABOUT = {"tenant_id": "t1", "brand_id": "b1", "correlation_id": "c1", "run_id": None}


def png(n: int = 1) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1024, 1536), (20 * n % 255, 90, 40)).save(buf, "PNG")
    return buf.getvalue()


class Edge:
    """What ElevenLabs would answer: an order, twice "not yet", the address of the file, the file."""

    def __init__(self, *, file: bytes | None = None, end: dict | None = None, order: object = None, load: object = None):
        self.file, self.end, self.order, self.load = file, end, order, load
        self.seen: list[tuple[str, str, dict, dict | None]] = []
        self.asked: dict[str, int] = {}

    @property
    def orders(self) -> list[dict]:
        return [b for m, _u, _h, b in self.seen if m == "POST"]

    def request(self, method, url, *, headers, body, connect_timeout_s, read_timeout_s, max_bytes):
        self.seen.append((method, url, dict(headers), json.loads(body) if body else None))
        say = lambda x, code=200: HttpResponse(code, {"content-type": "application/json"}, json.dumps(x).encode())  # noqa: E731
        if method == "POST":
            if isinstance(self.order, Exception):
                raise self.order
            return say(*self.order) if self.order else say({"id": f"gen{len(self.orders)}", "status": "pending"})
        if "/v1/flows/" not in url:
            if isinstance(self.load, Exception):
                raise self.load
            return HttpResponse(200, {}, self.file if self.file is not None else png(len(self.orders)))
        gen = url.rsplit("/", 1)[1]
        self.asked[gen] = self.asked.get(gen, 0) + 1
        if self.asked[gen] < 3:
            return say({"id": gen, "status": ("pending", "generating")[self.asked[gen] - 1]})
        return say({"id": gen, "status": "completed", "content_url": f"https://storage.googleapis.com/made/{gen}?signed=1",
                    "content_mime_type": "image/png", **(self.end or {})})


def adapter(edge: Edge, timeout: float = 0) -> el.ElevenLabsAdapter:
    cfg = el.elevenlabs_config_from({"providers": {"elevenlabs": {"enabled": True}}}, environ={})
    now = [0.0]
    return el.ElevenLabsAdapter(cfg, client=el.ElevenLabsClient(cfg, transport=edge, environ={"ELEVENLABS_API_KEY": KEY}),
                                clock=lambda: now[0], sleeper=lambda s: now.__setitem__(0, now[0] + s))


def picture(model: str = PICTURE, **options):
    r = pt.prepare_image(pt.ImageTask(task_id="art", brief="A calm desk in soft morning light", width=1024, height=1536, quality="high"),
                         provider_id="elevenlabs", **ABOUT).request
    return r.model_copy(update={"model_id": model, "options": {**r.options, **options}})


def clip(model: str = CLIP, seconds: int = 6, **options):
    p, _ = ct.prepare_clip(ct.ClipNeed(need_id="roll:desk", role="b_roll", text="A quiet desk at sunrise", seconds=seconds),
                           increment=1, provider_id="elevenlabs", **ABOUT)
    return p.request.model_copy(update={"model_id": model, "options": {**p.request.options, **options}})


def run(edge: Edge, r, timeout_s: float = 600):
    return adapter(edge).execute(r, timeout_s=timeout_s, cancel=CancelToken())


def refused(edge: Edge, r, timeout_s: float = 600) -> ProviderError:
    with pytest.raises(ProviderError) as e:
        run(edge, r, timeout_s)
    assert KEY not in str(e.value)
    return e.value


# ---- the adapter ------------------------------------------------------------------------------------------------------
def test_a_picture_is_ordered_once_waited_for_and_loaded_without_the_key():
    edge = Edge()
    got = run(edge, picture())
    assert got.asset.kind is MediaKind.IMAGE and got.asset.mime_type == "image/png" and got.provider_request_ref == "gen1"
    assert (got.usage.output_units, got.synthetic, got.asset.synthetic) == (1, False, False)
    (order,) = edge.orders
    assert order["model_id"] == PICTURE and (order["aspect_ratio"], order["resolution"]) == ("2:3", "2K") and "calm desk" in order["prompt"]
    assert set(order) == {"model_id", "prompt", "aspect_ratio", "resolution"}  # the provider refuses a field it does not know
    assert [m for m, *_ in edge.seen] == ["POST", "GET", "GET", "GET", "GET"]
    assert all(h.get("xi-api-key") == KEY for _m, u, h, _b in edge.seen if "elevenlabs" in u)
    (_m, _u, head, _b) = edge.seen[-1]
    assert KEY not in json.dumps(head)  # the file lies at another company's address


def test_a_clip_is_silent_and_paid_by_its_real_length():
    edge = Edge(file=mp4_bytes(360, 640, 6000))
    got = run(edge, clip())
    assert got.asset.kind is MediaKind.VIDEO and got.asset.duration_ms and got.usage.output_units in (6, 7)
    (order,) = edge.orders
    assert (order["duration_secs"], order["generate_audio"], order["aspect_ratio"]) == (6, False, "9:16") and edge.seen[0][1].endswith("/v1/flows/video")
    long = refused(Edge(file=mp4_bytes(360, 640, 12000)), clip())
    assert (long.kind, long.charge) == (ErrorKind.BUDGET_EXCEEDED, ChargeStatus.CONFIRMED)


@pytest.mark.parametrize("why,kind", [("moderated", ErrorKind.CONTENT_POLICY), ("charging_failed", ErrorKind.QUOTA_EXHAUSTED),
                                      ("other", ErrorKind.RESPONSE_INVALID)])
def test_what_the_provider_could_not_make_is_not_charged(why, kind):
    edge = Edge(end={"status": "failed", "failure_reason": why, "content_url": None})
    e = refused(edge, picture())
    assert (e.kind, e.charge) == (kind, ChargeStatus.NONE) and len(edge.orders) == 1


def test_an_unclear_order_is_never_called_free_and_never_sent_again():
    lost = Edge(order=TransportError("read", "no answer"))
    assert refused(lost, picture()).charge is not ChargeStatus.NONE and len(lost.orders) == 1
    nameless = Edge(order=({"status": "pending"},))
    assert refused(nameless, picture()).charge is ChargeStatus.POSSIBLE and len(nameless.orders) == 1
    slow = Edge()
    e = refused(slow, picture(), timeout_s=4)
    assert (e.kind, e.charge, e.provider_request_ref, len(slow.orders)) == (ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE, "gen1", 1)


@pytest.mark.parametrize("edge", [Edge(end={"content_url": "https://storage.googleapis.com.example.org/x"}),
                                  Edge(end={"content_url": "http://storage.googleapis.com/x"}), Edge(file=b"<html>no</html>"),
                                  Edge(load=TransportError("read", "gone"))])
def test_a_finished_order_whose_file_cannot_be_used_is_still_paid(edge):
    e = refused(edge, picture())
    assert e.charge is ChargeStatus.CONFIRMED and e.provider_request_ref == "gen1"


def test_the_plan_that_does_not_include_it_is_named_and_costs_nothing():
    e = refused(Edge(order=({"detail": {"status": "payment_required", "message": "upgrade"}}, 402)), picture())
    assert e.charge is ChargeStatus.NONE


@pytest.mark.parametrize("bad", [picture("gpt-image-2"), picture("eleven_v3"), clip(PICTURE), picture(CLIP), picture(size="1080x1920"),
                                 picture(n=2), clip(seconds=6, clip_kind="composition"), clip(aspect_ratio="5:4")])
def test_what_it_cannot_make_is_refused_before_anything_is_sent(bad):
    edge = Edge()
    assert refused(edge, bad).kind is ErrorKind.INVALID_REQUEST and edge.seen == []


def test_the_gateway_asks_the_same_question_before_it_reserves_money():
    assert gp.request_problem(picture()) is None and gp.request_problem(clip()) is None
    for bad in (picture(size="1080x1920"), clip(seconds=6, clip_kind="composition"), clip(max_duration_s=3)):
        assert gp.request_problem(bad)[0] == "REQUEST_INVALID"


# ---- off as shipped ---------------------------------------------------------------------------------------------------
class _Gateway:
    def __init__(self):
        self.rates, self.route_resolver = {}, None

    def register_adapter_factory(self, *_a, **_kw):
        pass


@pytest.mark.parametrize("speech", [False, True])
def test_the_shipped_settings_name_no_model_and_no_price_for_it(tmp_path, speech):
    data = json.loads((Path(__file__).resolve().parents[3] / "config" / "providers.example.json").read_text(encoding="utf-8"))
    if speech:  # an installation that speaks with ElevenLabs has not opened its pictures by that
        data["routes"].append({"provider_id": "elevenlabs", "operation": "speech", "complexity": "standard", "model_id": "eleven_multilingual_v2",
                               "source": "OWNER_VERIFIED", "verified_at": "2026-12-27"})
    (tmp_path / "providers.json").write_text(json.dumps(data), encoding="utf-8")
    gw = provider_setup.configure_gateway(_Gateway(), environ={"BN_ENV": "dev", "BN_PROVIDER_CONFIG": str(tmp_path / "providers.json"),
                                                              "BN_PROVIDER_GATEWAY_CONFIG": str(tmp_path / "none.json")})
    for r in (picture(None), clip(None)):
        if speech:
            with pytest.raises(ProviderError) as e:
                gw.route_resolver(r)
            assert e.value.kind in (ErrorKind.NOT_AUTHORIZED, ErrorKind.UNSUPPORTED)
        else:
            assert gw.route_resolver(r).model_id is None  # no model, so no price and no order
    assert not [k for k in gw.rates if k[0] == "elevenlabs" and k[1] in flows.PICTURE_MODELS | flows.CLIP_MODELS]


def test_only_a_named_choice_uses_it():
    assert ProviderPipeline(text="openai").artwork == "openai"
    auto = ProviderPipeline(text="openai", broll="auto")
    assert choose(Ask("b_roll", seconds=8), auto).engine.key == "video_1"
    assert choose(Ask("b_roll", seconds=8), auto, ready=lambda e: "off" if e.key == "video_1" else None).engine.key == "picture"
    named = ProviderPipeline(text="openai", pictures="elevenlabs_image", broll="elevenlabs_clip")
    assert named.artwork == "elevenlabs" and choose(Ask("artwork"), named).engine.key == "elevenlabs_image"
    assert choose(Ask("b_roll", seconds=8), named).engine.key == "elevenlabs_clip"
    assert ProviderPipeline(text="mock", pictures="elevenlabs_image").artwork == "mock"  # a practice run stays one


@pytest.mark.parametrize("role,provider,engine,setting", [("artwork", "openai", "elevenlabs_image", {"pictures": "elevenlabs_image"}),
                                                          ("b_roll", "heygen", "elevenlabs_clip", {"broll": "elevenlabs_clip"})])
def test_a_person_is_offered_the_other_engine_when_the_first_is_away(role, provider, engine, setting):
    found = {"role": role, "provider_id": provider}
    assert [e.key for e in ph._others(found)] == [engine]
    assert ph.piece({"objective": {"brand_id": "b", "topic": "x"}}, engine, role)["studio"]["preferences"] == setting


@pytest.mark.parametrize("plan,small", [("creator", True), ("starter", True), ("pro", False), ("scale", False), (None, False)])
def test_the_account_needs_the_plan_that_includes_pictures(plan, small):
    from datetime import datetime, timezone

    facts = pa.AccountFacts(read_at=datetime.now(timezone.utc), elevenlabs=pa.SpeechAccount(plan=plan, status="active"))
    got = pa.too_small_for_pictures(facts)
    assert (got is not None) is small and (got is None or got[0] == "PLAN_WITHOUT_PICTURES")


def test_the_same_picture_at_another_engine_is_another_order():
    first = pt.prepare_image(pt.ImageTask(task_id="art", brief="A calm desk in soft morning light", width=1024, height=1536, quality="high"),
                             provider_id="openai", **ABOUT).request
    assert first.idempotency_key != picture().idempotency_key and picture().operation is Operation.IMAGE


def test_the_most_a_piece_costs_counts_the_second_engine_by_its_own_rules():
    from types import SimpleNamespace

    from brain_nexus.media.benchmark.costs import PRICES
    from brain_nexus.media.client_spending import ClientSpending
    from brain_nexus.media.piece_limits import MOST

    seen, most = [], MOST["hybrid_short"]
    me = SimpleNamespace(_prices=lambda _gw: (dict.fromkeys(PRICES, 1), 60), _provider=ClientSpending._provider,
                         _drawn=lambda _gw, engine, seconds: seen.append((engine, seconds)) or 1_000)
    gw = SimpleNamespace(provider_config_sha256="x")
    before, _ = ClientSpending.highest(me, gw, "hybrid_short")
    after, missing = ClientSpending.highest(me, gw, "hybrid_short", "elevenlabs", {"openai_image": "elevenlabs_image", "video_1": "elevenlabs_clip"})
    assert not missing and dict(seen)["elevenlabs_clip"] == most.scene_seconds // most.scenes <= 15  # not HeyGen's minute
    assert after["elevenlabs"] - before["elevenlabs"] == 1_000 * (most.pictures + most.scenes) and after["openai"] == before["openai"] - most.pictures
    me._drawn = lambda *_a: None  # nobody confirmed a price
    assert ClientSpending.highest(me, gw, "hybrid_short", "elevenlabs", {"openai_image": "elevenlabs_image"})[1] == ["CLIENT_PRICES_NOT_CONFIRMED:elevenlabs"]
