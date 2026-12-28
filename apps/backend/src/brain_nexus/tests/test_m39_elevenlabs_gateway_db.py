"""Mission 39 lane E: ElevenLabs through the single provider gateway, DB-backed. Disposable test DB only; the real
``ElevenLabsAdapter`` runs on the in-process mock transport (no socket, no SDK, no key, no spend).

Proves: the real path is closed by default; an unverified rate is COST_UNKNOWN; with every gate opened in the test DB
the budget is RESERVED BEFORE the call, the result is an AUDIO asset and the cost settles KNOWN from the reported
``character-cost``; a duplicate is replayed, never re-sent; an uncertain result is HELD and never re-sent; the circuit
breaker opens; a duplicate narration is reused from the cache with no request; a revoked consent refuses with no
request; the per-request limit bounds a long segment.
"""

from __future__ import annotations

import socket
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors import staging_usage as su
from brain_nexus.connectors.adapters import elevenlabs_adapter as el
from brain_nexus.connectors.adapters.heygen_adapter import HttpResponse, TransportError
from brain_nexus.connectors.mock_adapter import synthetic_rates
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.connectors.provider_types import MediaKind, RateSnapshot
from brain_nexus.core.contracts import Decision
from brain_nexus.media import voice_tasks as vo
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.tests.conftest import B1, T1, principal
from brain_nexus.tests.test_gateway_db import clean_limits, insert_limit, make_gw, pr_row  # noqa: F401
from brain_nexus.tests.test_m39_elevenlabs_adapter import ENV as KEY_ENV
from brain_nexus.tests.test_m39_elevenlabs_adapter import MockElevenLabsTransport
from brain_nexus.tests.test_staging_usage_db import OWNER

MODEL = "eleven_multilingual_v2"
ENV_ON = {"BN_ENV": "dev", "BN_PROVIDER_REAL_ENABLED": "1", **KEY_ENV}
RATE = RateSnapshot(provider_id="elevenlabs", model_id=MODEL, version="test-owner-verified", unit="character",
                    input_microcredits_per_unit=80, output_microcredits_per_unit=0, source="OWNER_VERIFIED")
EN = "testVoiceEn"
P = principal


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    real = socket.socket.connect

    def only_loopback(self, address, *a, **k):
        if isinstance(address, tuple) and address[0] in ("127.0.0.1", "localhost", "::1"):
            return real(self, address, *a, **k)  # the disposable test Postgres only
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", only_loopback)


@pytest.fixture
def el_auth(db, settings):
    owner = principal(**OWNER)
    su.authorize(db, settings, owner, provider_id="elevenlabs", allowed_models=[MODEL],
                 expires_at=datetime.now(timezone.utc) + timedelta(hours=1), evidence_ref="decision-record:test-only")
    yield owner
    su.revoke(db, settings, owner, provider_id="elevenlabs", reason="test teardown")


def limits(admin_engine, **kw):
    base = dict(provider_id="elevenlabs", max_microcredits=5_000_000, per_request_max_microcredits=200_000,
                per_run_max_microcredits=1_000_000, daily_max_microcredits=1_000_000)
    base.update(kw)
    insert_limit(admin_engine, **base)


CFG = el.elevenlabs_config_from({"providers": {"elevenlabs": {"enabled": True, "output_format": "wav_22050",
                                                                "voice_ids": {"en": EN}}}},
                                environ={})


def consents(**kw):
    base = dict(voice_id=EN, consent_ref="consent-test-only", subject="provider_library", recorded_by="Owner Name",
                brands=(B1,), languages=("en", "hi"), allowed_uses=("narration",),
                expires_on=date.today() + timedelta(days=30))
    base.update(kw)
    return {EN: vo.VoiceConsent(**base)}


def prepared(script="Diversification spreads risk. This is education, not advice.", variant=0, cons=None):
    out = vo.prepare_narration(vo.NarrationTask(task_id="nar-1", script=script, variant=variant), tenant_id=T1,
                               brand_id=B1, correlation_id="corr-el", config=CFG,
                               consents=cons if cons is not None else consents(), run_id="run-el-1")
    assert out[0].status == "PREPARED", out[0].reason
    return out[0]


def routed(p):
    return p.request.model_copy(update={"model_id": MODEL})


def prep_routed(**kw):
    p = prepared(**kw)
    return p.model_copy(update={"request": routed(p)})


def credits(used=0, allowed=131_000):
    """The account as a person read it a moment ago."""
    from brain_nexus.media import provider_accounts as pa

    return pa.AccountFacts(read_at=datetime.now(timezone.utc), elevenlabs=pa.SpeechAccount(
        plan="creator", status="active", credits_used=used, credits_allowed=allowed))


def real_gw(db, settings, transport, rate=RATE, gs=None, facts=credits):
    gs = gs or gp.GatewaySettings(registry_decision_overrides={"elevenlabs": "APPROVED"})
    gw, _ = make_gw(db, settings, gateway_settings=gs, environ=ENV_ON,
                    rates={**synthetic_rates(), ("elevenlabs", MODEL): rate})
    built = []

    def factory():
        built.append(el.ElevenLabsAdapter(CFG, client=el.ElevenLabsClient(CFG, transport=transport, environ=ENV_ON)))
        return built[-1]

    gw.register_adapter_factory("elevenlabs", factory, supported_operations=el.ElevenLabsAdapter.supported_operations)
    gw.account_facts = facts
    return gw, built


def test_credits_are_reserved_compared_with_the_balance_and_reconciled(db, settings, admin_engine, clean_limits, el_auth):
    limits(admin_engine)
    with admin_engine.begin() as c:  # earlier tests of this file
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE provider_requests SET credits_reserved=NULL, credits_used=NULL"))
    p, n = P(), len(prepared().request.input_texts[0])
    row = lambda r: tuple(admin_engine.connect().execute(text(  # noqa: E731
        "SELECT state, credits_reserved, credits_used FROM provider_requests WHERE idempotency_key=:k"),
        {"k": r.idempotency_key}).first() or ())
    # nobody read the balance: a real order is refused, nothing is sent
    t = MockElevenLabsTransport()
    gw, _ = real_gw(db, settings, t, facts=lambda: None)
    r = routed(prepared(variant=20))
    assert gw.execute(p, p.scope, r).reason == "CREDITS_NOT_KNOWN" and t.calls == [] and row(r) == ()
    # the balance does not cover it: refused, although the money would be there
    gw, _ = real_gw(db, settings, t, facts=lambda f=credits(used=1000, allowed=1000 + n - 1): f)
    assert gw.execute(p, p.scope, r).reason == "CREDITS_EXCEEDED" and t.calls == [] and row(r) == ()
    # room for one and a half: the first is settled with the credits the provider named, the second no longer fits
    facts = credits(used=1000, allowed=1000 + n + n // 2)
    gw, _ = real_gw(db, settings, t, facts=lambda: facts)
    assert gw.execute(p, p.scope, r).reason == "SUCCEEDED" and row(r) == ("SUCCEEDED", n, n)
    second = routed(prepared(variant=21))
    assert gw.execute(p, p.scope, second).reason == "CREDITS_EXCEEDED" and len(t.calls) == 1
    # a newer reading already contains the first one, and counts for every client
    facts = credits(used=1000 + n, allowed=1000 + 3 * n).model_copy(update={"read_at": datetime.now(timezone.utc) + timedelta(minutes=2)})
    # an unclear answer keeps its credits reserved
    t2 = MockElevenLabsTransport(script=[TransportError("read", "timeout after send")])
    gw2, _ = real_gw(db, settings, t2, facts=lambda: facts)
    assert gw2.execute(p, p.scope, second).reason == "UNCERTAIN" and row(second) == ("UNCERTAIN", n, None)
    with db.scoped("another-client") as conn:
        from brain_nexus.connectors import speech_credits as sc

        b = sc.balance(conn, facts)
        assert (b.held, b.spent, b.left) == (n, 0, n)
        assert conn.execute(text("SELECT count(*) FROM provider_requests")).scalar() == 0  # sums only, no rows


def test_real_elevenlabs_is_closed_by_default(db, settings):
    gw = ProviderGateway(db, settings)
    p = P()
    out = gw.execute(p, p.scope, routed(prepared()))
    assert out.reason == "PROVIDER_NOT_APPROVED" and gw.real_adapter_constructions == 0 and gw.real_calls == {}
    health = {h["provider_id"]: h for h in gw.health_report()}
    assert health["elevenlabs"]["enabled"] is False and health["elevenlabs"]["decision"] == "SCOPE_AFTER_APPROVAL"


def test_real_execution_flag_off_refuses(db, settings, admin_engine, clean_limits, el_auth):
    limits(admin_engine)
    t = MockElevenLabsTransport()
    gw, built = real_gw(db, settings, t)
    gw.environ = {**ENV_ON, "BN_PROVIDER_REAL_ENABLED": "0"}
    p = P()
    out = gw.execute(p, p.scope, routed(prepared()))
    assert out.reason == "REAL_EXECUTION_DISABLED" and built == [] and t.calls == []


def test_unverified_rate_is_cost_unknown(db, settings, admin_engine, clean_limits, el_auth):
    limits(admin_engine)
    t = MockElevenLabsTransport()
    gw, built = real_gw(db, settings, t, rate=RATE.model_copy(update={"source": "AI_DOCS_READ"}))
    p = P()
    assert gw.execute(p, p.scope, routed(prepared())).reason == "COST_UNKNOWN"
    assert built == [] and t.calls == []


def test_budget_is_reserved_before_the_call_and_settles_known(db, settings, admin_engine, clean_limits, el_auth):
    limits(admin_engine)
    r = routed(prepared())
    seen: list[tuple[str, int]] = []

    class Spy(MockElevenLabsTransport):
        def request(self, *a, **k):
            with admin_engine.connect() as c:  # the reservation must already exist when the provider is called
                seen.extend(c.execute(text(
                    "SELECT r.state, r.amount_microcredits FROM spend_reservations r JOIN provider_requests q"
                    " ON q.reservation_id = r.reservation_id WHERE q.idempotency_key = :k"),
                    {"k": r.idempotency_key}).all())
            return super().request(*a, **k)

    t = Spy()
    gw, built = real_gw(db, settings, t)
    p = P()
    out = gw.execute(p, p.scope, r)
    assert (out.decision, out.reason) == (Decision.ALLOW, "SUCCEEDED"), out.error
    chars = len(r.input_texts[0])
    assert seen == [("RESERVED", 80 * chars)]
    resp = out.response
    assert resp.asset.kind is MediaKind.AUDIO and resp.synthetic is False and resp.provider_request_ref == "req0001"
    assert (resp.usage.cost_microcredits, resp.usage.cost_status) == (80 * chars, "KNOWN")
    row = pr_row(admin_engine, r.idempotency_key)
    assert (row["state"], row["charge_status"], row["cost_microcredits"]) == ("SUCCEEDED", "CONFIRMED", 80 * chars)
    assert len(built) == 1 and gw.real_calls == {"elevenlabs": 1}
    again = gw.execute(p, p.scope, r)  # duplicate replayed, never re-sent
    assert again.reason == "DUPLICATE_SUCCEEDED" and len(t.calls) == 1


def test_per_request_limit_bounds_a_long_segment(db, settings, admin_engine, clean_limits, el_auth):
    limits(admin_engine, per_request_max_microcredits=80 * 100)
    t = MockElevenLabsTransport()
    gw, _ = real_gw(db, settings, t)
    p = P()
    out = gw.execute(p, p.scope, routed(prepared(script="word " * 60)))
    assert out.reason == "BUDGET_REQUEST_EXCEEDED" and t.calls == []


def test_uncertain_result_is_held_and_never_resent(db, settings, admin_engine, clean_limits, el_auth):
    limits(admin_engine)
    t = MockElevenLabsTransport(script=[TransportError("read", "timeout after send")])
    gw, _ = real_gw(db, settings, t)
    p, r = P(), routed(prepared(variant=1))
    out = gw.execute(p, p.scope, r)
    assert (out.decision, out.reason) == (Decision.HOLD, "UNCERTAIN")
    row = pr_row(admin_engine, r.idempotency_key)
    assert row["state"] == "UNCERTAIN" and row["charge_status"] == "POSSIBLE" and row["attempts"] == 1
    assert gw.execute(p, p.scope, r).decision is Decision.HOLD and len(t.calls) == 1
    # a 5xx after send is uncertain as well (no documented idempotency key): one attempt, no retry
    t5 = MockElevenLabsTransport(script=[HttpResponse(503, {}, b"{}")])
    gw5, _ = real_gw(db, settings, t5)
    r5 = routed(prepared(variant=2))
    assert gw5.execute(p, p.scope, r5).reason == "UNCERTAIN" and len(t5.calls) == 1


def test_circuit_breaker_opens_after_consecutive_failures(db, settings, admin_engine, clean_limits, el_auth):
    limits(admin_engine)
    gs = gp.GatewaySettings(registry_decision_overrides={"elevenlabs": "APPROVED"}, max_attempts=1,
                            circuit_failure_threshold=2, circuit_cooldown_s=600)
    t = MockElevenLabsTransport(script=[TransportError("connect", "refused")] * 2)
    gw, _ = real_gw(db, settings, t, gs=gs)
    p = P()
    for v in (3, 4):
        assert gw.execute(p, p.scope, routed(prepared(variant=v))).reason in ("PROVIDER_FAILED", "RETRIES_EXHAUSTED")
    out = gw.execute(p, p.scope, routed(prepared(variant=5)))
    assert out.reason == "CIRCUIT_OPEN" and len(t.calls) == 2 and gw.breaker("elevenlabs").state == "OPEN"


def test_duplicate_narration_is_reused_from_the_cache_without_a_request(db, settings, admin_engine, clean_limits,
                                                                         el_auth, tmp_path):
    limits(admin_engine)
    t = MockElevenLabsTransport()
    gw, _ = real_gw(db, settings, t)
    p = P()
    store, cache = LocalAssetStore(tmp_path / "store"), vo.VoiceCache(tmp_path / "cache")
    first = vo.run_narration(gw, p, prep_routed(variant=6), store=store, tenant_id=T1, brand_id=B1, cache=cache,
                             consents=consents())
    assert first["decision"] == "ALLOW" and first["cached"] is False and first.get("stored_sha256")
    assert store.head(T1, B1, first["stored_sha256"]).provenance.provider_id == "elevenlabs"
    # a second task with the same text/voice/model/settings: served from the cache, no provider request, no reservation
    second = vo.run_narration(gw, p, prep_routed(variant=6), store=store, tenant_id=T1, brand_id=B1, cache=cache,
                              consents=consents())
    assert second["cached"] is True and second["reason"].startswith("CACHE_REUSED") and len(t.calls) == 1
    assert second["asset"]["sha256"] == first["stored_sha256"]
    reader = vo.store_reader(store, T1, B1)
    from brain_nexus.connectors.provider_types import MediaAssetRef

    assert reader(MediaAssetRef.model_validate(second["asset"])) == t.audio
    # revoked consent: no reuse and no request
    revoked = consents(revoked_on=date.today(), revoked_reason="withdrawn")
    third = vo.run_narration(gw, p, prep_routed(variant=6), store=store, tenant_id=T1, brand_id=B1, cache=cache,
                             consents=revoked)
    assert third["decision"] == "HOLD" and third["reason"].startswith("VOICE_CONSENT_REVOKED") and len(t.calls) == 1


def test_voiceover_pipeline_with_elevenlabs_ingests_concatenates_and_reuses(db, settings, admin_engine, clean_limits,
                                                                            el_auth, tmp_path, monkeypatch):
    """The existing voiceover render path (``production.prepare_voiceover``) with provider ``elevenlabs``: segments
    within the configured limit, one gateway request each, provider voice decoded/measured/concatenated by the
    existing ingest; a second identical render reuses every segment from the cache (no request)."""
    import json as _json

    from brain_nexus.media import subtitles
    from brain_nexus.media.render import pipelines as P
    from brain_nexus.media.render import production
    from brain_nexus.media.render.engine import ffmpeg_path

    limits(admin_engine)
    cfg_file = tmp_path / "providers.json"
    cfg_file.write_text(_json.dumps({"providers": {"elevenlabs": {"enabled": True, "output_format": "wav_22050",
                                                                  "voice_ids": {"en": EN},
                                                                  "max_chars_per_request": 80}}}), encoding="utf-8")
    voices = tmp_path / "voices.json"
    voices.write_text(_json.dumps({"voices": [{**consents()[EN].model_dump(mode="json")}]}), encoding="utf-8")
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(cfg_file))
    monkeypatch.setenv("BN_ELEVENLABS_VOICES", str(voices))
    monkeypatch.setenv("BN_VOICE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("BN_PROVIDER_PIPELINES", str(tmp_path / "absent-pipelines.json"))
    t = MockElevenLabsTransport()
    gw, _ = real_gw(db, settings, t)
    gw.route_resolver = lambda r: r.model_copy(update={"model_id": MODEL}) if r.provider_id == "elevenlabs" else r
    segs = [subtitles.ScriptSegment(text="Diversification spreads risk across many holdings."),
            subtitles.ScriptSegment(text="This is education, not personal advice. Review before you act.")]
    store = LocalAssetStore(tmp_path / "store")

    def render():
        ctx = P.RenderContext(store=store, tenant_id=T1, brand_id=B1, as_of=date.today().isoformat() + "T00:00:00Z",
                              gateway=gw, principal=P_(), correlation_id="corr-vo")
        return production.prepare_voiceover(ctx, segments=segs, workflow_id="W09", task_id="vo-1",
                                            provider_id="elevenlabs", language="en")

    P_ = principal
    b1 = render()
    chunks = b1.checks["speech_chunks"]
    assert len(chunks) == 2 and all(c["decision"] == "ALLOW" and not c["synthetic"] for c in chunks), [(r.get("reason"), r.get("error_kind")) for r in b1.provider_tasks]
    assert len(t.calls) == 2 and all(c["chars"] <= 80 for c in chunks)
    if ffmpeg_path() is not None:
        assert b1.status in ("RENDERED", "RENDERED_WITH_ISSUES") and b1.checks["voice_generated"] is True
        assert b1.checks["narration_provider"] == "elevenlabs" and b1.synthetic is False
    b2 = render()
    assert len(t.calls) == 2, "an identical narration must not be regenerated"
    assert all(c["cached"] for c in b2.checks["speech_chunks"])
    # without consent the render keeps the labelled placeholder and sends nothing
    voices.write_text(_json.dumps({"voices": []}), encoding="utf-8")
    b3 = render()
    assert b3.checks.get("placeholder") is True and len(t.calls) == 2
    assert all(c["decision"] == "HOLD" for c in b3.checks["speech_chunks"])
