"""Mission 39 lane WA: unit tests without a database (config gates, signing vector, transports, capability copy).

No network: the real transport is exercised only for its refusals (it never opens a socket under test).
"""

from __future__ import annotations

import json

import pytest

from brain_nexus.publishing.whatsapp import config as wc
from brain_nexus.publishing.whatsapp.mock_transport import MATRIX, MockGatewayTransport, content_sha
from brain_nexus.publishing.whatsapp.signing import canonical, sign, signed_headers
from brain_nexus.publishing.whatsapp.transport import GatewayCallError, RealGatewayTransport


def cfg(**env: str) -> wc.WhatsAppGatewayConfig:
    return wc.load_whatsapp_config({"BN_ENV": "test", **env}.get)


def test_signing_matches_the_gateway_vector():
    # identical vector in apps/whatsapp-gateway/test/auth.test.ts
    secret = b"test-secret-0123456789abcdef0123456789abcdef"
    body = b'{"a":1}'
    assert canonical("post", "/v1/send", "1766400000000", "nonce-0123456789abcdef", body) == (
        "bn-wa-v1\nPOST\n/v1/send\n1766400000000\nnonce-0123456789abcdef\n"
        "015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862")
    assert sign(secret, "POST", "/v1/send", "1766400000000", "nonce-0123456789abcdef", body) == \
        "899dc170f463b66bfdf0f7886d0b27c1f3dd9198b52809189a3d1ae843aa03c1"
    h = signed_headers(secret, "POST", "/v1/send", body)
    assert 16 <= len(h["x-bn-nonce"]) <= 64 and h["x-bn-timestamp"].isdigit() and len(h["x-bn-signature"]) == 64


def test_gateway_url_must_be_loopback_and_ttl_bounded():
    assert cfg().gateway_url == "http://127.0.0.1:47811"
    for bad in ("http://10.0.0.5:47811", "https://127.0.0.1:47811", "http://example.com:1", "http://127.0.0.1",
                "http://127.0.0.1:47811/x"):
        with pytest.raises(wc.WhatsAppConfigError) as e:
            cfg(BN_WA_GATEWAY_URL=bad)
        assert e.value.code == "GATEWAY_URL_NOT_LOOPBACK"
    with pytest.raises(wc.WhatsAppConfigError):
        cfg(BN_WA_LEASE_TTL_S="5")


@pytest.mark.parametrize("env", ["staging", "production"])
def test_hard_disabled_in_staging_and_production(env):
    c = wc.load_whatsapp_config({"BN_ENV": env}.get)
    assert c.experimental_allowed() == (False, f"HARD_DISABLED_IN_{env.upper()}")
    wc.check_deployment(c)  # flag off: services still build (manual path only)
    on = wc.load_whatsapp_config({"BN_ENV": env, "BN_WHATSAPP_GATEWAY_ENABLED": "1"}.get)
    with pytest.raises(wc.WhatsAppConfigError) as e:
        wc.check_deployment(on)
    assert e.value.code == "WHATSAPP_GATEWAY_FORBIDDEN_IN_DEPLOYED_ENV"
    assert wc.real_transport_allowed(on, {"BN_PROVIDER_REAL_ENABLED": "1"})[0] is False


def test_real_transport_needs_both_flags_and_is_refused_under_test():
    assert wc.real_transport_allowed(cfg(), {})[1] == "BN_WHATSAPP_GATEWAY_ENABLED is not 1"
    on = cfg(BN_WHATSAPP_GATEWAY_ENABLED="1")
    assert wc.real_transport_allowed(on, {})[1] == "BN_PROVIDER_REAL_ENABLED is not 1"
    assert wc.real_transport_allowed(on, {"BN_PROVIDER_REAL_ENABLED": "1"})[0] is False  # BN_ENV=test
    dev = wc.load_whatsapp_config({"BN_ENV": "dev", "BN_WHATSAPP_GATEWAY_ENABLED": "1"}.get)
    assert wc.real_transport_allowed(dev, {"BN_PROVIDER_REAL_ENABLED": "1", "PYTEST_CURRENT_TEST": "x"})[0] is False
    assert wc.real_transport_allowed(dev, {"BN_PROVIDER_REAL_ENABLED": "1"})[0] is True  # only outside tests
    with pytest.raises(GatewayCallError) as e:  # under pytest the real transport refuses before any socket
        RealGatewayTransport(dev).call("GET", "/v1/health")
    assert e.value.code == "TRANSPORT_DISABLED"


def test_readiness_reports_presence_only():
    c = cfg(BN_WA_GATEWAY_SECRET="s" * 40)
    r = c.readiness("mock")
    assert r["credentials"] == {"BN_WA_GATEWAY_SECRET": "present"}
    assert "s" * 40 not in json.dumps(r)
    assert r["default_path"] == "MANUAL_ADMIN_WORK_ORDER" and r["live_publishing_enabled"] is False


def test_capability_copy_matches_the_gateway_source_and_nothing_is_supported():
    # the copy is pinned to apps/whatsapp-gateway/src/capabilities.ts by the gateway's drift test; here: invariants
    assert len(MATRIX) == 32
    assert all(c["status"] in ("UNSUPPORTED", "UNVERIFIED") for c in MATRIX)
    assert all(c["evidence"] for c in MATRIX)
    assert {c["status"] for c in MATRIX if c["destination_type"] == "direct"} == {"UNSUPPORTED"}
    assert {c["policy"] for c in MATRIX if c["destination_type"] == "direct"} == {"REFUSED_BY_POLICY"}


def test_mock_gateway_contract_order():
    m = MockGatewayTransport()
    with pytest.raises(GatewayCallError) as e:
        m.call("POST", "/v1/accounts/connect", {"tenant_id": "t", "account_id": "a", "engine": "baileys"})
    assert e.value.code == "LEASE_NOT_HELD"
    m.call("POST", "/v1/lease/observe", {"tenant_id": "t", "account_id": "a", "engine": "baileys", "fence": 2})
    with pytest.raises(GatewayCallError) as e:
        m.call("POST", "/v1/lease/observe", {"tenant_id": "t", "account_id": "a", "engine": "baileys", "fence": 1})
    assert e.value.code == "FENCE_STALE"
    assert m.call("POST", "/v1/accounts/connect", {"tenant_id": "t", "account_id": "a", "engine": "baileys",
                                                   "test_account": True})["state"] == "qr_pending"
    m.pair("t", "a")
    dest = {"id": "120363000000000001@newsletter", "type": "channel"}
    req = {"tenant_id": "t", "account_id": "a", "engine": "baileys", "fence": 2, "idempotency_key": "wa:j:1",
           "destination": dest, "kind": "text", "text": "hi"}
    r1 = m.call("POST", "/v1/send", req)
    assert r1["receipt"]["status"] == "SENT" and r1["receipt"]["synthetic"] is True
    assert m.call("POST", "/v1/send", req)["duplicate"] is True
    with pytest.raises(GatewayCallError) as e:
        m.call("POST", "/v1/send", {**req, "idempotency_key": "wa:j:2"})
    assert e.value.code == "DUPLICATE_CONTENT"
    with pytest.raises(GatewayCallError) as e:
        m.call("POST", "/v1/send", {**req, "destination": {"id": "49@c.us", "type": "direct"}, "idempotency_key": "x" * 9})
    assert e.value.code == "DESTINATION_REFUSED_BY_POLICY"
    assert len(m.sent) == 1
    assert content_sha(dest, "text", "hi", None) == r1["receipt"]["content_sha256"]
