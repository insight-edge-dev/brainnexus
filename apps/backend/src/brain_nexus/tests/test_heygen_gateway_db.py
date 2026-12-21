"""HeyGen through the single provider gateway, DB-backed (2026-12-21 office HeyGen lane). Disposable test DB only;
the real ``HeyGenAdapter`` runs on an in-process scripted transport (no socket, no SDK, no key, no spend).

Proves: the real path is closed by default; an unverified rate is COST_UNKNOWN; with every gate opened in the test
DB the adapter is constructed once, the reservation is the per-second bound, the result is a VIDEO asset and the cost
settles at the reserved bound (ESTIMATED, to be reconciled); an unfinished render is UNCERTAIN and a duplicate is never
re-sent; the mock path serves Content Studio / pipelines with synthetic video references.
"""

from __future__ import annotations

import socket
from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors import staging_usage as su
from brain_nexus.connectors.adapters.heygen_adapter import HeyGenAdapter, HeyGenAdapterConfig, HeyGenClient
from brain_nexus.connectors.mock_adapter import synthetic_rates
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.connectors.provider_types import MediaKind, Operation, RateSnapshot
from brain_nexus.core.contracts import Decision
from brain_nexus.media import provider_tasks
from brain_nexus.media.video_tasks import AvatarConsent, AvatarVideoTask, prepare_avatar_video
from brain_nexus.tests.conftest import B1, T1, principal
from brain_nexus.tests.test_gateway_db import clean_limits, insert_limit, make_gw, pr_row  # noqa: F401
from brain_nexus.tests.test_heygen_adapter import CREATED, DONE, DOWNLOAD, PROCESSING, Clock, FakeTransport
from brain_nexus.tests.test_staging_usage_db import OWNER

ENGINE = "heygen-avatar-6-turbo"
ENV_ON = {"BN_ENV": "dev", "BN_PROVIDER_REAL_ENABLED": "1", "HEYGEN_API_KEY": "hg-" + "Qx7" * 12}
RATE = RateSnapshot(provider_id="heygen", model_id=ENGINE, version="test-owner-verified", unit="second",
                    input_microcredits_per_unit=0, output_microcredits_per_unit=50_000, source="OWNER_VERIFIED")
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
def heygen_auth(db, settings):
    owner = principal(**OWNER)
    su.authorize(db, settings, owner, provider_id="heygen", allowed_models=[ENGINE],
                 expires_at=datetime.now(timezone.utc) + timedelta(hours=1), evidence_ref="decision-record:test-only")
    yield owner
    su.revoke(db, settings, owner, provider_id="heygen", reason="test teardown")


def consent():
    return {"look_abc": AvatarConsent(avatar_id="look_abc", consent_ref="consent-test-only", subject="self",
                                      recorded_by="Owner Name", brands=(B1,), voice_ids=("voice_xyz",),
                                      expires_on=datetime.now(timezone.utc).date() + timedelta(days=30))}


def prepared(task_id="seg-1", provider="heygen", variant=0):
    # home lane B: the idempotency key is per billable render (script, avatar, voice, settings), not per task id;
    # a test that needs a second, distinct render of the same script names a new variant.
    t = AvatarVideoTask(task_id=task_id, script="Diversification spreads risk. This is education, not advice.",
                        avatar_id="look_abc" if provider != "mock" else "mock-avatar",
                        voice_id="voice_xyz" if provider != "mock" else "mock-voice", aspect_ratio="9:16",
                        variant=variant)
    p = prepare_avatar_video(t, tenant_id=T1, brand_id=B1, correlation_id="corr-heygen", provider_id=provider,
                             consents=consent(), run_id="run-heygen-1")
    assert p.status == "PREPARED", p.reason
    return p


def real_gw(db, settings, routes, rate=RATE):
    gs = gp.GatewaySettings(registry_decision_overrides={"heygen": "APPROVED"})
    gw, _ = make_gw(db, settings, gateway_settings=gs, environ=ENV_ON,
                    rates={**synthetic_rates(), ("heygen", ENGINE): rate})
    transport = FakeTransport(routes)
    built = []
    cfg = HeyGenAdapterConfig(enabled=True, engine_resolutions={ENGINE: "1080p"})

    def factory():
        clk = Clock()
        built.append(HeyGenAdapter(cfg, client=HeyGenClient(cfg, transport=transport, environ=ENV_ON),
                                   sleeper=clk.sleep, clock=clk))
        return built[-1]

    gw.register_adapter_factory("heygen", factory, supported_operations=HeyGenAdapter.supported_operations)
    return gw, transport, built


def routed(p):
    return p.request.model_copy(update={"model_id": ENGINE})


def posts(t):
    return [c for c in t.calls if c["method"] == "POST"]


def test_real_heygen_is_closed_by_default(db, settings):
    gw = ProviderGateway(db, settings)
    p = P()
    out = gw.execute(p, p.scope, routed(prepared()))
    assert out.reason == "PROVIDER_NOT_APPROVED" and gw.real_adapter_constructions == 0 and gw.real_calls == {}


def test_unverified_rate_is_cost_unknown(db, settings, admin_engine, clean_limits, heygen_auth):
    insert_limit(admin_engine, provider_id="heygen", per_request_max_microcredits=5_000_000)
    gw, t, built = real_gw(db, settings, {}, rate=RATE.model_copy(update={"source": "AI_DOCS_READ"}))
    p = P()
    assert gw.execute(p, p.scope, routed(prepared())).reason == "COST_UNKNOWN"
    assert built == [] and t.calls == []


def test_gates_open_renders_once_and_settles_at_the_reserved_bound(db, settings, admin_engine, clean_limits,
                                                                   heygen_auth):
    insert_limit(admin_engine, provider_id="heygen", max_microcredits=20_000_000,
                 per_request_max_microcredits=5_000_000, per_run_max_microcredits=10_000_000,
                 daily_max_microcredits=10_000_000)
    gw, t, built = real_gw(db, settings, {("POST", "/v3/videos"): [CREATED],
                                          ("GET", "/v3/videos/v123"): [PROCESSING, DONE],
                                          ("GET", "files2.heygen.ai"): [DOWNLOAD]})
    p, r = P(), routed(prepared())
    out = gw.execute(p, p.scope, r)
    assert (out.decision, out.reason) == (Decision.ALLOW, "SUCCEEDED"), out.error
    assert len(built) == 1 and gw.real_calls == {"heygen": 1} and len(posts(t)) == 1
    resp = out.response
    assert resp.asset.kind is MediaKind.VIDEO and resp.synthetic is False and resp.provider_request_ref == "v123"
    assert resp.usage.cost_microcredits == 60 * 50_000 and resp.usage.cost_status == "ESTIMATED"
    row = pr_row(admin_engine, r.idempotency_key)
    assert (row["state"], row["charge_status"], row["cost_microcredits"]) == ("SUCCEEDED", "CONFIRMED", 3_000_000)
    # a replay of the same logical request never renders again
    again = gw.execute(p, p.scope, r)
    assert again.reason == "DUPLICATE_SUCCEEDED" and len(posts(t)) == 1
    # the per-request staged limit bounds the clip bound (a long script exceeds it)
    long = prepare_avatar_video(AvatarVideoTask(task_id="seg-long", script="z" * 1400, avatar_id="look_abc",
                                                voice_id="voice_xyz"), tenant_id=T1, brand_id=B1,
                                correlation_id="c", provider_id="heygen", consents=consent(), run_id="run-heygen-1")
    assert long.status == "PREPARED"
    assert gw.execute(p, p.scope, routed(long)).reason == "BUDGET_REQUEST_EXCEEDED" and len(posts(t)) == 1


def test_unfinished_render_is_uncertain_and_never_resent(db, settings, admin_engine, clean_limits, heygen_auth):
    insert_limit(admin_engine, provider_id="heygen", max_microcredits=20_000_000,
                 per_request_max_microcredits=5_000_000, per_run_max_microcredits=10_000_000,
                 daily_max_microcredits=10_000_000)
    gw, t, _ = real_gw(db, settings, {("POST", "/v3/videos"): [CREATED], ("GET", "/v3/videos/v123"): [PROCESSING]})
    p, r = P(), routed(prepared("seg-slow", variant=1))
    out = gw.execute(p, p.scope, r)
    assert out.reason == "UNCERTAIN" and out.decision is Decision.HOLD
    row = pr_row(admin_engine, r.idempotency_key)
    assert row["state"] == "UNCERTAIN" and row["charge_status"] in ("POSSIBLE", "UNKNOWN")
    assert gw.execute(p, p.scope, r).decision is Decision.HOLD and len(posts(t)) == 1


def test_mock_path_serves_pipelines_with_synthetic_video(db, settings, admin_engine):
    gw, _ = make_gw(db, settings)
    p = P()
    summary = provider_tasks.submit(gw, p, prepared("seg-mock", provider="mock", variant=2))
    assert summary["decision"] == "ALLOW" and summary["synthetic"] is True
    assert summary["asset"]["kind"] == "video" and summary["asset"]["synthetic"] is True
    assert gw.real_adapter_constructions == 0
