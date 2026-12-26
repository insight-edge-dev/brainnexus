"""Mission 41 Lane E (operator-approved beyond RC4, DB): the LIVE path of the benchmark on fake transports only.

Throwaway database (``./dev.sh test backend``). Every "real" adapter is an in-process fake (``synthetic = False`` only
to exercise the real-provider path): no SDK, no socket (a non-loopback connect fails the test), no key, no spend. The
gateway is wired as ``provider_setup.configure_gateway`` wires it (activation records required, the owner config
hash, routes, OWNER_VERIFIED test rates, adapter factories); the activation records are written through the same
functions as the human CLI (append-only; every test ends with a REVOKE ALL). Each test has its own tenant and brand.
Test rates and limits are fixtures of this file, never prices.

Covers: refusal without records (every code, ``network_calls: 0``, nothing reserved, no adapter built); refusal on an
exhausted budget (and the gateway's own stop when the preflight is bypassed); a replay never submits twice (the same
run and a later run: the gateway answers from its record, the stored bytes are reused); kill switch, emergency
shutdown and revoke; an UNCERTAIN charge halts the run for reconciliation and is never retried (a later run is refused
before anything is sent, also after the reconciliation); the API refuses a live run with every code (409) and replays
the refusal.
"""

from __future__ import annotations

import hashlib
import io
import json
import secrets
import socket
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.connectors import activation_b91 as act
from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors import staging_usage as su
from brain_nexus.connectors.mock_adapter import synthetic_rates
from brain_nexus.connectors.provider_types import (
    ChargeStatus,
    ErrorKind,
    MediaAssetRef,
    MediaKind,
    Operation,
    ProviderError,
    ProviderResponse,
    RateSnapshot,
    Usage,
)
from brain_nexus.core.contracts import format_utc, utc_now_ms
from brain_nexus.media import media_jobs as mj
from brain_nexus.media import provider_accounts as pa
from brain_nexus.media import video_tasks as vt
from brain_nexus.media import voice_tasks as vo
from brain_nexus.media.benchmark import costs
from brain_nexus.media.benchmark import live as L
from brain_nexus.media.render.pipelines import RenderContext
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.tests.conftest import TOKEN_TABLE, principal
from brain_nexus.tests.media_b6_fixtures import mp4_bytes, wav_bytes
from brain_nexus.tests.test_gateway_db import make_gw

SHA = "c" * 64
EVIDENCE = "decision:m41-le-test"
PROVIDERS = ("openai", "elevenlabs", "heygen")
MODELS = {"openai": "gpt-image-m41le-test", "elevenlabs": "eleven_multilingual_v2", "heygen": "heygen-m41le-test",
          "cloudinary": "cloudinary-media-store"}
RATES = {  # OWNER_VERIFIED in this test only (fixtures, never prices)
    ("openai", MODELS["openai"]): RateSnapshot(provider_id="openai", model_id=MODELS["openai"], version="t",
                                              unit="image", input_microcredits_per_unit=0,
                                              output_microcredits_per_unit=40_000, source="OWNER_VERIFIED"),
    ("elevenlabs", MODELS["elevenlabs"]): RateSnapshot(provider_id="elevenlabs", model_id=MODELS["elevenlabs"],
                                                      version="t", unit="character", input_microcredits_per_unit=80,
                                                      output_microcredits_per_unit=0, source="OWNER_VERIFIED"),
    ("heygen", MODELS["heygen"]): RateSnapshot(provider_id="heygen", model_id=MODELS["heygen"], version="t",
                                              unit="second", input_microcredits_per_unit=0,
                                              output_microcredits_per_unit=500, source="OWNER_VERIFIED"),
}
ENV_ON = {"BN_ENV": "dev", "BN_PROVIDER_REAL_ENABLED": "1"}
PROVS = {"text": "openai", "narration": "elevenlabs", "presenter": "heygen", "presenter_audio": "provider_tts"}
AVATAR, PVOICE, NVOICE = "look_m41le", "voice_m41le_presenter", "voice_m41le_narration"
OP_NAME = "Opal Operator"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch, tmp_path):
    real = socket.socket.connect

    def only_loopback(self, address, *a, **k):
        if isinstance(address, tuple) and address[0] in ("127.0.0.1", "localhost", "::1"):
            return real(self, address, *a, **k)  # the disposable test Postgres only
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", only_loopback)
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(tmp_path / "absent-provider-config.json"))  # adapter defaults


def _in(**kw) -> datetime:
    return datetime.now(timezone.utc) + timedelta(**kw)


def people(tn: str) -> dict:
    owner = principal(actor=f"owner-{tn}", roles=("account_owner",), tenant=tn, brand=None, prop=None, human=True)
    billing = principal(actor=f"billing-{tn}", roles=("billing_approver",), tenant=tn, brand=None, prop=None,
                        human=True)
    return {"owner": owner, "h_owner": act.Human(owner.actor_id, "Olga Owner", "account_owner", "TTY_TYPED_PHRASE"),
            "billing": billing, "h_bill": act.Human(billing.actor_id, "Bill Approver", "billing_approver",
                                                    "TTY_TYPED_PHRASE"), "op_id": f"operator-{tn}"}


def operator(tn: str, b: str, *, human: bool = True):
    return principal(actor=f"operator-{tn}", roles=("publisher", "brand_editor"), tenant=tn, brand=b, prop=None,
                     human=human)


@pytest.fixture
def scope(admin_engine, db, settings):
    made: list[str] = []

    def make(tag: str) -> tuple[str, str]:
        tn, b = f"tenant-m41le-{tag}-{secrets.token_hex(3)}", f"brand-m41le-{tag}-{secrets.token_hex(3)}"
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO tenants VALUES (:t, :n)"), {"t": tn, "n": f"Tenant M41 LE {tag}"})
            c.execute(text("INSERT INTO brands VALUES (:b, :t, :n)"), {"b": b, "t": tn, "n": f"Brand M41 LE {tag}"})
        made.append(tn)
        return tn, b

    yield make
    for tn in made:
        for prov in (*PROVIDERS, "cloudinary"):
            act.revoke(db, settings, people(tn)["owner"], provider_id=prov, what="ALL", reason="test teardown")


def activate(db, settings, tn: str, prov: str, *, per_request=50_000, per_run=200_000, total=500_000, daily=500_000,
             go_requests=5, go_max=150_000) -> None:
    w = people(tn)
    act.owner_verify(db, settings, w["owner"], w["h_owner"], provider_id=prov, config_sha256=SHA, models=[MODELS[prov]],
                     expires_at=_in(days=1), evidence_ref=EVIDENCE)
    act.provider_approve(db, settings, w["owner"], w["h_owner"], provider_id=prov, allowed_models=[MODELS[prov]],
                         expires_at=_in(days=1), evidence_ref=EVIDENCE)
    act.billing_approve(db, settings, w["billing"], w["h_bill"], provider_id=prov, operator_actor_id=w["op_id"],
                        operator_name=OP_NAME, max_microcredits=total, per_request_max_microcredits=per_request,
                        per_run_max_microcredits=per_run, daily_max_microcredits=daily, expires_at=_in(days=1),
                        evidence_ref=EVIDENCE)
    act.go(db, settings, w["owner"], w["h_owner"], provider_id=prov, operator_actor_id=w["op_id"],
           max_requests=go_requests, max_microcredits=go_max, expires_at=_in(hours=2), evidence_ref=EVIDENCE)


class FakeMedia:
    """In-process stand-in for a real media adapter (no SDK, no network). Answers one asset per call."""

    synthetic = False

    def __init__(self, provider_id: str, op: Operation, kind: MediaKind, mime: str, data: bytes, *,
                 duration_ms: int | None = None, script=()):
        self.provider_id, self.supported_operations = provider_id, frozenset({op})
        self.kind, self.mime, self.data, self.duration_ms = kind, mime, data, duration_ms
        self.script = list(script)
        self.calls: list[str] = []
        self._blobs: dict[str, bytes] = {}

    def execute(self, request, *, timeout_s, cancel):
        self.calls.append(request.idempotency_key)
        step = self.script.pop(0) if self.script else None
        if isinstance(step, ProviderError):
            raise step
        sha = hashlib.sha256(self.data).hexdigest()
        rid = f"fake-{self.provider_id}-{len(self.calls)}"
        self._blobs[sha] = self.data
        asset = MediaAssetRef(asset_id=f"fake-{sha[:24]}", kind=self.kind, mime_type=self.mime, sha256=sha,
                              byte_size=len(self.data), storage_ref=f"mock://fake/{sha[:24]}",
                              duration_ms=self.duration_ms, provider_id=self.provider_id, model_id=request.model_id,
                              request_id=rid, synthetic=False)
        if request.operation is Operation.IMAGE:
            units = (0, 1)
        elif request.operation is Operation.SPEECH:
            units = (len(request.input_texts[0]), 0)
        else:
            units = (0, int(request.options["max_duration_s"]))
        return ProviderResponse(idempotency_key=request.idempotency_key, provider_id=self.provider_id,
                                model_id=request.model_id, operation=request.operation, asset=asset,
                                usage=Usage(input_units=units[0], output_units=units[1]), provider_request_ref=rid,
                                synthetic=False)

    def asset_reader(self, asset) -> bytes:
        return self._blobs[asset.sha256]

    def health(self) -> dict:
        return {}


def _png() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1024, 1024), (24, 64, 112)).save(buf, "PNG")
    return buf.getvalue()


def fakes(**scripts) -> dict[str, FakeMedia]:
    return {"openai": FakeMedia("openai", Operation.IMAGE, MediaKind.IMAGE, "image/png", _png(),
                                script=scripts.get("openai", ())),
            "elevenlabs": FakeMedia("elevenlabs", Operation.SPEECH, MediaKind.AUDIO, "audio/wav", wav_bytes(1.5),
                                    duration_ms=1500, script=scripts.get("elevenlabs", ())),
            "heygen": FakeMedia("heygen", Operation.VIDEO, MediaKind.VIDEO, "video/mp4", mp4_bytes(360, 640, 2000),
                                duration_ms=2000, script=scripts.get("heygen", ()))}


def live_gw(db, settings, adapters: dict[str, FakeMedia]):
    gs = gp.GatewaySettings(registry_decision_overrides={p: "APPROVED" for p in PROVIDERS})
    gw, _ = make_gw(db, settings, gateway_settings=gs, environ=ENV_ON, rates={**synthetic_rates(), **RATES})
    for prov, a in adapters.items():
        gw.register_adapter_factory(prov, (lambda a=a: a), supported_operations=a.supported_operations)
    gw.activation_required, gw.provider_config_sha256 = True, SHA
    gw.route_resolver = lambda r: r.model_copy(update={"model_id": MODELS[r.provider_id]}) \
        if r.provider_id in MODELS else r
    # what a person would have read from the two accounts (Mission 44): paid, and these voices exist
    gw.account_facts = lambda: pa.AccountFacts(
        read_at=datetime.now(timezone.utc), heygen=pa.VideoAccount(billing="wallet", balance=50),
        elevenlabs=pa.SpeechAccount(plan="creator", status="active", credits_used=0, credits_allowed=10_000_000, voices={
            NVOICE: pa.VoiceFacts(voice_id=NVOICE)}))
    return gw


def inputs(b: str) -> L.SampleInputs:
    exp = date.today() + timedelta(days=30)
    return L.SampleInputs(
        avatar_id=AVATAR, presenter_voice_id=PVOICE, narration_voice_id=NVOICE,
        avatar_consents={AVATAR: vt.AvatarConsent(avatar_id=AVATAR, consent_ref="consent:m41le-avatar-test",
                                                  subject="self", recorded_by="Olga Owner", brands=(b,),
                                                  voice_ids=(PVOICE,), expires_on=exp,
                                                  allowed_uses=("short_presenter",))},
        voice_consents={NVOICE: vo.VoiceConsent(voice_id=NVOICE, consent_ref="consent:m41le-voice-test",
                                                subject="provider_library", recorded_by="Olga Owner", brands=(b,),
                                                languages=("en",), allowed_uses=("narration", "short_narration"),
                                                expires_on=exp)})


def prepare(tn: str, b: str, run: str, providers=None) -> dict[str, L.PreparedSample]:
    return L.prepare_samples(tenant_id=tn, brand_id=b, correlation_id=f"corr-{run[:8]}", gateway_run_id=L.run_key(run),
                             providers=providers or PROVS, inputs=inputs(b))


def preflight(gw, op, prepared, **kw):
    base = dict(stage="smoke", confirm_spend=True, max_microcredits=200_000, media_backend="cloudinary")
    return L.preflight(gw, op, prepared, **{**base, **kw})


def execute(gw, db, op, prepared, run: str, store: LocalAssetStore, ceilings: dict) -> dict:
    t, b = op.scope.tenant_id, op.scope.brand_id
    return L.execute_samples(
        gw, op, prepared, gateway_run_id=L.run_key(run), ceilings=ceilings, store=store,
        ctx_factory=lambda: RenderContext(store=store, tenant_id=t, brand_id=b, as_of=format_utc(utc_now_ms()),
                                          recorded_by=op.actor_id, correlation_id="bm41-test"),
        register=lambda shas: mj.register_outputs(db, store, t, b, list(shas), actor_id=op.actor_id,
                                                  actor_human=True))


def calls(adapters) -> dict[str, int]:
    return {k: len(v.calls) for k, v in adapters.items()}


def rows(admin_engine, sql: str, **params) -> list[tuple]:
    with admin_engine.connect() as c:
        return [tuple(r) for r in c.execute(text(sql), params)]


def by_provider(pre: dict, code: str) -> set:
    return {p["provider_id"] for p in pre["problems"] if p["code"] == code}


# ---- refusal ---------------------------------------------------------------------------------------------------------
def test_refused_without_records_with_every_code_and_nothing_sent(db, settings, admin_engine, scope):
    tn, b = scope("norec")
    adapters = fakes()
    gw = live_gw(db, settings, adapters)
    run = str(uuid.uuid4())
    prepared = prepare(tn, b, run)
    assert {k: v.status for k, v in prepared.items()} == {"L1": "PREPARED", "L2": "PREPARED", "L3": "PREPARED"}
    assert prepared["L3"].request.options["max_duration_s"] == 60  # one 60 s increment: the bounded presenter script
    pre = preflight(gw, operator(tn, b), prepared)
    assert pre["ok"] is False and pre["network_calls"] == 0 and pre["reserved"] == 0
    assert pre["reservation_microcredits"] == {} and pre["handle_ceilings_microcredits"] == {}
    for code in ("OWNER_VERIFICATION_PENDING", "PROVIDER_APPROVAL_MISSING", "BILLING_APPROVAL_MISSING",
                 "HUMAN_GO_MISSING"):
        assert by_provider(pre, code) == set(PROVIDERS), code  # every provider, every missing record
    assert gw.real_adapter_constructions == 0 and gw.real_calls == {} and calls(adapters) == dict.fromkeys(PROVIDERS, 0)
    assert rows(admin_engine, "SELECT 1 FROM provider_requests WHERE tenant_id=:t", t=tn) == []
    # the other live pre-conditions are all reported at once (never only the first)
    pre = preflight(gw, operator(tn, b, human=False), prepared, stage="full", confirm_spend=False,
                    max_microcredits=None, media_backend="local")
    assert {"HUMAN_OPERATOR_REQUIRED", "CONFIRM_SPEND_REQUIRED", "MAX_MICROCREDITS_REQUIRED",
            "CLOUDINARY_NOT_SELECTED"} <= set(pre["codes"])
    # the brand's pipeline is never overridden: an OpenAI narration is a mismatch (and HELD without a voice)
    other = prepare(tn, b, run, providers={**PROVS, "narration": "openai"})
    assert other["L2"].status == "HELD" and other["L2"].reason.startswith("VOICE_PENDING_OWNER")
    assert by_provider(preflight(gw, operator(tn, b), other), "PIPELINE_PROVIDER_MISMATCH") == {"openai"}
    # a mock step in live mode is refused too
    mock = prepare(tn, b, run, providers={**PROVS, "text": "mock"})
    assert "MOCK_PROVIDER_IN_LIVE_MODE" in preflight(gw, operator(tn, b), mock)["codes"]
    assert calls(adapters) == dict.fromkeys(PROVIDERS, 0)


# ---- the happy path and replays --------------------------------------------------------------------------------------
def test_reserves_the_stage_executes_once_and_a_replay_never_submits_twice(db, settings, admin_engine, scope,
                                                                          tmp_path):
    tn, b = scope("ok")
    for prov in PROVIDERS:
        activate(db, settings, tn, prov)
    adapters = fakes()
    gw = live_gw(db, settings, adapters)
    op, store, run = operator(tn, b), LocalAssetStore(tmp_path / "store"), str(uuid.uuid4())
    prepared = prepare(tn, b, run)
    pre = preflight(gw, op, prepared)
    assert pre["ok"] is True, pre["problems"]
    l2 = len(prepared["L2"].request.input_texts[0])
    want = {"openai": 40_000, "elevenlabs": 80 * l2, "heygen": 500 * 60}
    assert pre["reservation_microcredits"] == want and pre["stage_estimate_microcredits"] == sum(want.values())
    assert pre["network_calls"] == 0 and pre["replays"] == [] and calls(adapters) == dict.fromkeys(PROVIDERS, 0)

    res = execute(gw, db, op, prepared, run, store, pre["handle_ceilings_microcredits"])
    assert res["halted"] is None and res["network_calls"] == 3 and res["calls_by_provider"] == dict.fromkeys(PROVIDERS,
                                                                                                              1)
    for sid in ("L1", "L2", "L3"):
        rec = res["samples"][sid]
        assert rec["status"] == "SUCCEEDED" and rec["synthetic"] is False and rec["duplicate"] is False
        assert rec["provider_request_ref"].startswith("fake-") and rec["request_id"]
        assert [a["synthetic"] for a in rec["assets"]] == [False] and rec["assets"][0]["provider_generated"] is True
    assert {a["role"] for s in res["samples"].values() for a in s["assets"]} == {
        "provider_artwork_image", "provider_narration", "provider_presenter_video"}
    reg = rows(admin_engine, "SELECT synthetic FROM media_assets WHERE tenant_id=:t AND brand_id=:b", t=tn, b=b)
    assert sorted(reg) == [(False,), (False,), (False,)]  # registered with provider provenance (rights UNKNOWN)
    usage = rows(admin_engine, "SELECT provider_id, kind FROM staging_usage_records WHERE tenant_id=:t ORDER BY seq",
                 t=tn)
    assert sorted(usage) == sorted([(p, k) for p in PROVIDERS for k in ("RESERVED", "SETTLED")])
    assert calls(adapters) == dict.fromkeys(PROVIDERS, 1)

    # the paid picture is usable in the finished graphic of its own deliverable (recorded request, same brand)
    from brain_nexus.media.creative import provider_media as pm

    pic = res["samples"]["L1"]["assets"][0]["sha256"]
    assert [a["asset_sha256"] for a in pm.available(db, store, tn, b) if a["role"] == "artwork"] == [pic]
    got = pm.authorize(db, store, tn, b, [("artwork", None, pic)])
    assert got[0].provider_id == "openai" and got[0].receipt == res["samples"]["L1"]["request_id"]

    # the same run again: every request is answered from the gateway's record (no second submission)
    again = execute(gw, db, op, prepared, run, store, pre["handle_ceilings_microcredits"])
    assert again["halted"] is None and again["network_calls"] == 0
    assert all(again["samples"][s]["duplicate"] is True for s in ("L1", "L2", "L3"))
    assert calls(adapters) == dict.fromkeys(PROVIDERS, 1)

    # a later run of the same samples: the preflight knows they are replays (no new spend, no GO request) and the
    # stored provider bytes are reused (the fresh gateway has no adapter: nothing is read from a provider)
    gw2 = live_gw(db, settings, adapters)
    run2 = str(uuid.uuid4())
    p2 = prepare(tn, b, run2)
    pre2 = preflight(gw2, op, p2)
    assert pre2["ok"] is True and pre2["replays"] == ["L1", "L2", "L3"]
    assert pre2["reservation_microcredits"] == dict.fromkeys(PROVIDERS, 0)
    res2 = execute(gw2, db, op, p2, run2, store, pre2["handle_ceilings_microcredits"])
    assert res2["halted"] is None and res2["network_calls"] == 0 and gw2.real_adapter_constructions == 0
    assert all(res2["samples"][s]["assets"][0].get("reused") is True for s in ("L1", "L2", "L3"))
    assert calls(adapters) == dict.fromkeys(PROVIDERS, 1)
    usage2 = rows(admin_engine, "SELECT count(*) FROM staging_usage_records WHERE tenant_id=:t", t=tn)
    assert usage2 == [(6,)]  # nothing reserved again


# ---- budgets ---------------------------------------------------------------------------------------------------------
def test_an_exhausted_budget_is_refused_before_anything_is_sent(db, settings, admin_engine, scope, tmp_path):
    tn, b = scope("budget")
    activate(db, settings, tn, "openai", per_request=45_000, per_run=50_000, total=50_000, daily=50_000, go_requests=3,
             go_max=50_000)
    activate(db, settings, tn, "elevenlabs", per_request=10_000, per_run=50_000, total=100_000, daily=100_000,
             go_max=50_000)
    activate(db, settings, tn, "heygen")
    adapters = fakes()
    gw = live_gw(db, settings, adapters)
    op = operator(tn, b)
    # earlier approved spend: another image request of the brand through the same gateway (40,000 of 50,000)
    from brain_nexus.media import provider_tasks as pt

    other = pt.prepare_image(pt.ImageTask(task_id="m41le-other", brief="Calm abstract teal shapes, no text.",
                                          width=1024, height=1024, quality="low", purpose="feed_visual"),
                             tenant_id=tn, brand_id=b, correlation_id="corr-other", provider_id="openai",
                             run_id="m41le-other-run")
    assert gw.execute(op, op.scope, other.request).reason == "SUCCEEDED" and calls(adapters)["openai"] == 1
    run = str(uuid.uuid4())
    prepared = prepare(tn, b, run)
    pre = preflight(gw, op, prepared, max_microcredits=60_000)
    assert pre["ok"] is False and pre["network_calls"] == 0 and pre["reserved"] == 0
    assert {"openai"} <= by_provider(pre, "TOTAL_BUDGET_EXHAUSTED") & by_provider(pre, "DAILY_BUDGET_EXHAUSTED")
    assert "openai" in by_provider(pre, "GO_BUDGET_EXHAUSTED")  # the GO's microcredit ceiling too
    assert {(p["provider_id"], p["sample_id"]) for p in pre["problems"]
            if p["code"] == "STAGE_ABOVE_PER_REQUEST_LIMIT"} == {("elevenlabs", "L2")}
    assert "STAGE_CEILING_BELOW_ESTIMATE" in pre["codes"]  # 40,000 + L2 + 30,000 > the operator's 60,000
    assert calls(adapters) == {"openai": 1, "elevenlabs": 0, "heygen": 0}  # nothing was sent for the stage
    # defence in depth: with the preflight bypassed the gateway itself stops at the first refusal (nothing sent)
    res = execute(gw, db, op, prepared, run, LocalAssetStore(tmp_path / "store"), {})
    assert res["samples"]["L1"]["status"] == "REFUSED" and res["halted"]["sample_id"] == "L1"
    assert [res["samples"][s]["status"] for s in ("L2", "L3")] == ["NOT_SENT", "NOT_SENT"]
    assert res["network_calls"] == 0 and calls(adapters) == {"openai": 1, "elevenlabs": 0, "heygen": 0}


# ---- kill switch, shutdown, revoke -----------------------------------------------------------------------------------
def test_kill_switch_shutdown_and_revoke_stop_everything(db, settings, admin_engine, scope, kill_switch, tmp_path):
    tn, b = scope("kill")
    for prov in PROVIDERS:
        activate(db, settings, tn, prov)
    adapters = fakes()
    gw = live_gw(db, settings, adapters)
    op, run = operator(tn, b), str(uuid.uuid4())
    prepared = prepare(tn, b, run)
    assert preflight(gw, op, prepared)["ok"] is True
    with kill_switch("tenant", tn):
        pre = preflight(gw, op, prepared)
        assert by_provider(pre, "KILL_SWITCH_ACTIVE") == set(PROVIDERS) and pre["network_calls"] == 0
        res = execute(gw, db, op, prepared, run, LocalAssetStore(tmp_path / "s1"), {})
        assert (res["samples"]["L1"]["status"], res["samples"]["L1"]["reason"]) == ("REFUSED", "KILL_SWITCH")
        assert res["samples"]["L2"]["status"] == "NOT_SENT" and res["network_calls"] == 0
    w = people(tn)
    su.shutdown(db, settings, op, reason="m41le emergency stop test")
    try:
        assert by_provider(preflight(gw, op, prepared), "STAGING_SHUTDOWN") == set(PROVIDERS)
        res = execute(gw, db, op, prepared, run, LocalAssetStore(tmp_path / "s2"), {})
        assert res["samples"]["L1"]["reason"] == "STAGING_SHUTDOWN" and res["network_calls"] == 0
    finally:
        su.resume(db, settings, w["billing"], reason="m41le test resume")
    assert preflight(gw, op, prepared)["ok"] is True
    act.revoke(db, settings, op, provider_id="heygen", what="GO", reason="m41le stop the presenter")
    act.revoke(db, settings, op, provider_id="openai", what="ALL", reason="m41le stop openai")
    pre = preflight(gw, op, prepared)
    assert by_provider(pre, "HUMAN_GO_MISSING") == {"heygen", "openai"}
    assert {"OWNER_VERIFICATION_PENDING", "PROVIDER_APPROVAL_MISSING", "BILLING_APPROVAL_MISSING"} <= {
        p["code"] for p in pre["problems"] if p["provider_id"] == "openai"}
    assert calls(adapters) == dict.fromkeys(PROVIDERS, 0)


# ---- the media store -------------------------------------------------------------------------------------------------
def test_the_cloudinary_go_must_cover_every_upload_before_anything_is_sent(db, settings, admin_engine, scope):
    tn, b = scope("store")
    for prov in PROVIDERS:
        activate(db, settings, tn, prov)
    adapters = fakes()
    gw = live_gw(db, settings, adapters)
    op, run = operator(tn, b), str(uuid.uuid4())
    prepared = prepare(tn, b, run)
    assert preflight(gw, op, prepared)["store"] is None  # no planned upload count: nothing to check
    pre = preflight(gw, op, prepared, store_uploads=5)
    assert pre["ok"] is False and by_provider(pre, "CLOUDINARY_GO_MISSING") == {"cloudinary"}
    assert pre["network_calls"] == 0 and pre["reserved"] == 0 and pre["reservation_microcredits"] == {}
    activate(db, settings, tn, "cloudinary", go_requests=3)
    pre = preflight(gw, op, prepared, store_uploads=5)
    assert pre["ok"] is False and by_provider(pre, "CLOUDINARY_GO_UPLOADS_INSUFFICIENT") == {"cloudinary"}
    assert pre["store"] == {"planned_uploads": 5, "go_max_requests": 3, "go_requests_left": 3}
    ok = preflight(gw, op, prepared, store_uploads=3)
    assert ok["ok"] is True, ok["problems"]
    # an upload reserved since the GO (the row cloudinary_ops.DbGovernor.begin_upload writes) leaves 2 requests
    with db.scoped(tn) as conn:
        su.record(conn, tn, su.UsageEvent(kind="RESERVED", request_key=f"cld:up:{uuid.uuid4().hex}",
                                          provider_id="cloudinary", actor_id="system:cloudinary-media-store",
                                          synthetic=False, brand_id=b, model_id="cloudinary:upload",
                                          input_units=1024))
    pre = preflight(gw, op, prepared, store_uploads=3)
    assert by_provider(pre, "CLOUDINARY_GO_UPLOADS_INSUFFICIENT") == {"cloudinary"}
    assert pre["store"]["go_requests_left"] == 2 and pre["network_calls"] == 0
    # only finished files are uploaded (Mission 43, D5): both stages fit one GO, whose ceiling is a code limit
    assert act.GO_MAX_REQUESTS == 60 and all(costs.store_uploads(x, "cloudinary")["fits_one_go"] for x in ("smoke", "full"))
    with pytest.raises(act.ActivationError, match="GO_INVALID"):
        activate(db, settings, tn, "cloudinary", go_requests=act.GO_MAX_REQUESTS + 1)
    assert calls(adapters) == dict.fromkeys(PROVIDERS, 0) and gw.real_adapter_constructions == 0


# ---- uncertain charge ------------------------------------------------------------------------------------------------
def test_an_uncertain_charge_halts_for_reconciliation_and_is_never_retried(db, settings, admin_engine, scope,
                                                                          tmp_path):
    tn, b = scope("unc")
    for prov in PROVIDERS:
        activate(db, settings, tn, prov)
    adapters = fakes(heygen=[ProviderError(ErrorKind.READ_TIMEOUT, "read timed out after the render was submitted",
                                           charge=ChargeStatus.UNKNOWN)])
    gw = live_gw(db, settings, adapters)
    op, store, run = operator(tn, b), LocalAssetStore(tmp_path / "store"), str(uuid.uuid4())
    prepared = prepare(tn, b, run)
    pre = preflight(gw, op, prepared)
    assert pre["ok"] is True
    res = execute(gw, db, op, prepared, run, store, pre["handle_ceilings_microcredits"])
    assert [res["samples"][s]["status"] for s in ("L1", "L2", "L3")] == ["SUCCEEDED", "SUCCEEDED", "UNCERTAIN"]
    assert res["halted"] == {"code": "RECONCILIATION_REQUIRED", "sample_id": "L3"}
    key = prepared["L3"].request.idempotency_key
    assert key in res["samples"]["L3"]["reconciliation"] and "never retried" in res["samples"]["L3"]["reconciliation"]
    assert calls(adapters)["heygen"] == 1
    # the same run again: the uncertain request is held by the gateway, never re-sent
    again = execute(gw, db, op, prepared, run, store, pre["handle_ceilings_microcredits"])
    assert again["samples"]["L3"]["status"] == "UNCERTAIN" and calls(adapters)["heygen"] == 1
    # a later run is refused BEFORE anything is sent, with the reconciliation step named
    pre2 = preflight(gw, op, prepare(tn, b, str(uuid.uuid4())))
    probs = [p for p in pre2["problems"] if p["code"] == "RECONCILIATION_REQUIRED"]
    assert pre2["ok"] is False and [(p["provider_id"], p["sample_id"]) for p in probs] == [("heygen", "L3")]
    assert "reconcile --request-key" in probs[0]["detail"] and pre2["network_calls"] == 0
    # the independent billing approver reconciles with evidence; the request is still never sent again
    w = people(tn)
    billing = principal(actor=w["billing"].actor_id, roles=("billing_approver",), tenant=tn, brand=b, prop=None,
                        human=True)
    assert gw.reconcile(op, key, actual_cost_microcredits=30_000, evidence_ref="usage-export:m41le-test",
                        actor=billing).reason == "RECONCILED"
    pre3 = preflight(gw, op, prepare(tn, b, str(uuid.uuid4())))
    assert "PRIOR_REQUEST_FINAL" in pre3["codes"] and calls(adapters)["heygen"] == 1


# ---- the API ---------------------------------------------------------------------------------------------------------
def test_api_refuses_a_live_run_with_every_code_and_replays_the_refusal(db, settings, admin_engine, scope, monkeypatch,
                                                                        tmp_path):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app
    from brain_nexus.connectors import provider_setup
    from brain_nexus.core.authz import DevTokenAuthenticator

    tn, b = scope("api")
    adapters = fakes()
    gw = live_gw(db, settings, adapters)
    monkeypatch.setattr(provider_setup, "configure_gateway", lambda _g, **_k: gw)  # the activation-wired test gateway
    monkeypatch.setenv("BN_MEDIA_STORE_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("BN_MEDIA_SCRATCH_DIR", str(tmp_path / "scratch"))
    pipelines = tmp_path / "pipelines.json"
    pipelines.write_text(json.dumps({"brands": {b: {"narration": "elevenlabs", "presenter": "heygen",
                                                    "presenter_audio": "provider_tts"}}}), encoding="utf-8")
    monkeypatch.setenv("BN_PROVIDER_PIPELINES", str(pipelines))
    tok, bot = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    table = {**TOKEN_TABLE,
             tok: {"actor_id": f"operator-{tn}", "roles": ["publisher", "brand_editor"], "tenant_id": tn,
                   "brand_id": b, "property_id": None, "human": True},
             bot: {"actor_id": f"bot-{tn}", "roles": ["publisher", "brand_editor"], "tenant_id": tn, "brand_id": b,
                   "property_id": None, "human": False}}
    api = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(table)))
    body = {"brand_id": b, "stage": "first", "mode": "live", "confirm_spend": True, "max_microcredits": 200_000,
            "avatar_id": AVATAR, "presenter_voice_id": PVOICE, "narration_voice_id": NVOICE}
    h = {"Authorization": f"Bearer {tok}", "Idempotency-Key": f"m41le-live-{uuid.uuid4().hex[:8]}"}
    r = api.post("/sandbox/v1/benchmark/runs", headers=h, json=body)
    assert r.status_code == 409, r.text
    v = r.json()
    assert v["status"] == "DENIED" and v["mode"] == "live" and v["human_acceptance"] == "PENDING"
    f = v["failure"]
    assert f["code"] == "LIVE_PREFLIGHT_REFUSED" and f["network_calls"] == 0 and f["reserved"] == 0
    assert {"OWNER_VERIFICATION_PENDING", "PROVIDER_APPROVAL_MISSING", "BILLING_APPROVAL_MISSING", "HUMAN_GO_MISSING",
            "CLOUDINARY_NOT_SELECTED"} <= set(f["codes"])
    # the owner files hold no consent for these ids (none is assumed): the samples are held, never sent
    held = {(p["sample_id"], p["code"]) for p in f["problems"] if p["sample_id"]}
    codes = {(i.split(" ")[0], code) for i, code in held}  # the pieces of the small real stage (Mission 44)
    assert {("D09", "VOICE_CONSENT_MISSING"), ("D10", "AVATAR_CONSENT_MISSING")} <= codes, sorted(held)
    assert "PIPELINE_PROVIDER_MISMATCH" not in f["codes"]  # the brand's pipeline selects ElevenLabs + HeyGen
    assert v["samples"] == [] and v["deliverables"] == [] and v["plan"]["preflight"]["network_calls"] == 0
    assert calls(adapters) == dict.fromkeys(PROVIDERS, 0) and gw.real_adapter_constructions == 0
    assert rows(admin_engine, "SELECT 1 FROM provider_requests WHERE tenant_id=:t", t=tn) == []
    # replay: the same run (no second execution), still refused
    r2 = api.post("/sandbox/v1/benchmark/runs", headers=h, json=body)
    assert r2.status_code == 409 and r2.json()["run_id"] == v["run_id"]
    assert rows(admin_engine, "SELECT count(*) FROM brain_executions WHERE tenant_id=:t", t=tn) == [(1,)]
    # the same key with another body is a conflict; a live subset is refused; a bot is not a human operator
    assert api.post("/sandbox/v1/benchmark/runs", headers=h, json={**body, "max_microcredits": 100_000}
                    ).json()["error_code"] == "IDEMPOTENCY_CONFLICT"
    sub = api.post("/sandbox/v1/benchmark/runs", headers={**h, "Idempotency-Key": "m41le-sub"},
                   json={**body, "deliverables": ["D01"]})
    assert sub.status_code == 422 and sub.json()["error_code"] == "LIVE_STAGE_IS_WHOLE"
    rb = api.post("/sandbox/v1/benchmark/runs",
                  headers={"Authorization": f"Bearer {bot}", "Idempotency-Key": "m41le-b"}, json=body)
    assert rb.status_code == 409 and "HUMAN_OPERATOR_REQUIRED" in rb.json()["failure"]["codes"]
    full = api.post("/sandbox/v1/benchmark/runs", headers={**h, "Idempotency-Key": "m41le-full"},
                    json={**body, "stage": "full"})
    assert full.status_code == 409 and full.json()["stage"] == "full" and full.json()["failure"]["network_calls"] == 0
    assert {"OWNER_VERIFICATION_PENDING", "HUMAN_GO_MISSING"} <= set(full.json()["failure"]["codes"])
    ev = api.get(f"/sandbox/v1/benchmark/runs/{v['run_id']}/evidence", headers={"Authorization": f"Bearer {tok}"})
    assert ev.status_code == 200 and ev.json()["human_acceptance"] == "PENDING"
    assert calls(adapters) == dict.fromkeys(PROVIDERS, 0)
