"""Rate limiter hardening (Mission 40 recovery, defect B; sandbox, pre-T00).

The M40 limiter gave every presented credential a fresh bucket before authentication, so rotating forged tokens
bypassed it and every forged token added limiter state. These tests pin the corrected behaviour against: multiple
tenants and credentials, anonymous traffic, invalid credentials, concurrency, legitimate polling, resource
exhaustion, credential rotation/revocation and proxy headers. The distributed-deployment limitation (per-process
buckets) is asserted as a documented property, not hidden.
"""

from __future__ import annotations

import secrets
import threading

import pytest
from fastapi.testclient import TestClient

from brain_nexus.core import rate_limit as rl
from brain_nexus.core.rate_limit import RateLimitConfig, RateLimiter, credential_key, peer_key


class Clock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


def _lim(**kw) -> tuple[RateLimiter, Clock]:
    clk = Clock()
    cfg = {"unauthenticated": RateLimitConfig(requests_per_minute=60, burst=5),
           "unverified_global": RateLimitConfig(requests_per_minute=600, burst=50),
           "sandbox_api": RateLimitConfig(requests_per_minute=600, burst=20)}
    cfg.update(kw.pop("configs", {}))
    return RateLimiter(cfg, clock=clk, **kw), clk


def _forged() -> str:
    return credential_key(f"Bearer {secrets.token_urlsafe(32)}", None)  # type: ignore[return-value]


# ---- invalid credentials: no bypass, no state ----------------------------------------------------------------------
def test_rotating_forged_credentials_share_the_peer_bucket():
    lim, _ = _lim()
    decisions = [lim.admit(_forged(), "peer:203.0.113.7", "sandbox_api").allowed for _ in range(50)]
    assert decisions[:5] == [True] * 5 and not any(decisions[5:])  # burst 5, then limited: no fresh buckets


def test_forged_credentials_create_no_state():
    lim, _ = _lim(configs={"unauthenticated": RateLimitConfig(requests_per_minute=10**6, burst=10**6),
                           "unverified_global": RateLimitConfig(requests_per_minute=10**6, burst=10**6)})
    for _ in range(5000):
        cred = _forged()
        assert lim.admit(cred, "peer:203.0.113.7", "sandbox_api").allowed
        lim.record_outcome(cred, authenticated=False, status=401)
    s = lim.stats()
    assert s["active_buckets"] == 2  # one peer bucket + the global ceiling, whatever the number of tokens
    assert s["verified_credentials"] == 0


def test_a_200_on_an_unauthenticated_route_does_not_verify_a_forged_credential():
    lim, _ = _lim()
    cred = _forged()
    lim.admit(cred, "peer:p", "default")
    lim.record_outcome(cred, authenticated=False, status=200)  # e.g. a public route that never checked it
    assert lim.is_verified(cred) is False


def test_distributed_forgery_hits_the_global_ceiling():
    lim, _ = _lim()  # global burst 50, per-peer burst 5
    allowed = sum(lim.admit(_forged(), f"peer:198.51.100.{i}", "sandbox_api").allowed for i in range(200))
    assert allowed == 50
    d = lim.admit(_forged(), "peer:192.0.2.250", "sandbox_api")  # a fresh peer is limited too
    assert not d.allowed and d.bucket == "global" and int(d.headers["Retry-After"]) >= 1


def test_bucket_table_is_bounded_under_a_many_peer_flood():
    lim, _ = _lim(max_buckets=100)
    for i in range(1000):
        lim.admit(None, f"peer:10.{i // 250}.{(i // 5) % 50}.{i % 250}", "default")
    assert lim.stats()["active_buckets"] <= 100 and lim.stats()["bucket_evictions"] > 0


def test_verified_set_is_bounded_and_expires():
    lim, clk = _lim(max_verified=10)
    creds = [_forged() for _ in range(30)]
    for c in creds:
        lim.record_outcome(c, authenticated=True, status=200)
    assert lim.stats()["verified_credentials"] == 10
    assert lim.is_verified(creds[-1]) and not lim.is_verified(creds[0])  # least recently used evicted
    clk.t += rl.VERIFIED_TTL_S + 1
    assert lim.is_verified(creds[-1]) is False  # verification is not forever


def test_idle_buckets_are_swept():
    lim, clk = _lim()
    for i in range(20):
        lim.admit(None, f"peer:10.0.0.{i}", "default")
    clk.t += rl.IDLE_BUCKET_S + rl.CLEANUP_EVERY_S + 1
    lim.admit(None, "peer:10.9.9.9", "default")
    assert lim.stats()["active_buckets"] == 2  # only the new peer and the global ceiling remain


# ---- verified credentials: tenants and credentials are independent ------------------------------------------------
def test_verified_credentials_of_different_tenants_are_independent():
    lim, _ = _lim()
    a, b = _forged(), _forged()  # stand-ins for two tenants' genuine tokens
    for c in (a, b):
        lim.admit(c, "peer:bff", "sandbox_api")
        lim.record_outcome(c, authenticated=True, status=200)
    assert sum(lim.admit(a, "peer:bff", "sandbox_api").allowed for _ in range(25)) == 20  # a exhausted
    assert lim.admit(b, "peer:bff", "sandbox_api").allowed  # b untouched, same peer (BFF) and group


def test_a_401_unverifies_a_previously_verified_credential():
    lim, _ = _lim()
    c = _forged()
    lim.record_outcome(c, authenticated=True, status=200)
    assert lim.is_verified(c)
    lim.record_outcome(c, authenticated=False, status=401)  # revoked / expired / rotated away
    assert not lim.is_verified(c)
    assert lim.admit(c, "peer:p", "sandbox_api").bucket == "peer"


def test_issued_session_is_verified_under_both_presentations():
    lim, _ = _lim()
    tok, mark = rl.bind_auth_mark()
    try:
        rl.note_issued_credential("issued-session-token-value-xyz")
    finally:
        rl.reset_auth_mark(tok)
    assert len(mark.issued) == 2 and all("issued-session-token" not in k for k in mark.issued)
    lim.record_outcome(None, authenticated=False, status=200, issued=mark.issued)
    assert lim.is_verified(credential_key(None, "issued-session-token-value-xyz"))
    assert lim.is_verified(credential_key("Bearer issued-session-token-value-xyz", None))


def test_note_functions_are_noops_outside_a_request():
    rl.note_authenticated()
    rl.note_issued_credential("x" * 40)  # no bound mark: nothing happens, nothing raises


# ---- legitimate use ---------------------------------------------------------------------------------------------------
def test_dashboard_polling_is_never_limited_at_default_rates():
    """One operator's dashboard through the BFF: 18 parallel calls on load, then 15 calls every 5 s, 10 minutes."""
    clk = Clock()
    lim = RateLimiter(rl.configs_from_env({}), clock=clk)
    cred = _forged()
    lim.admit(cred, "peer:127.0.0.1", "sandbox_api")
    lim.record_outcome(cred, authenticated=True, status=200)
    denied = sum(not lim.admit(cred, "peer:127.0.0.1", "sandbox_api").allowed for _ in range(18))
    for _ in range(120):
        clk.t += 5
        denied += sum(not lim.admit(cred, "peer:127.0.0.1", "sandbox_api").allowed for _ in range(15))
    assert denied == 0


def test_concurrent_admission_never_over_admits():
    lim, _ = _lim(configs={"sandbox_api": RateLimitConfig(requests_per_minute=1, burst=40)})
    cred = _forged()
    lim.record_outcome(cred, authenticated=True, status=200)
    allowed: list[bool] = []
    guard = threading.Lock()
    start = threading.Barrier(16)

    def hammer():
        start.wait()
        for _ in range(25):
            ok = lim.admit(cred, "peer:p", "sandbox_api").allowed
            with guard:
                allowed.append(ok)

    ts = [threading.Thread(target=hammer) for _ in range(16)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(allowed) == 400 and sum(allowed) == 40  # exactly the burst, despite 16 racing threads


# ---- peers and proxies ------------------------------------------------------------------------------------------------
def test_ipv6_is_keyed_by_slash_64_and_v4_mapped_by_v4():
    assert peer_key("2001:db8:1:2::1") == peer_key("2001:db8:1:2:ffff::9") == "peer:2001:db8:1:2::/64"
    assert peer_key("2001:db8:1:3::1") != peer_key("2001:db8:1:2::1")
    assert peer_key("::ffff:192.0.2.1") == peer_key("192.0.2.1") == "peer:192.0.2.1"
    assert peer_key("testclient") == "peer:testclient" and peer_key(None) == "peer:unknown"
    assert len(peer_key("x" * 500)) <= 69


def test_forwarded_for_is_ignored_unless_the_peer_is_a_trusted_proxy():
    trusted = rl.trusted_proxies_from_env({"BN_RATE_LIMIT_TRUSTED_PROXIES": "10.0.0.0/8, 127.0.0.1"})
    assert rl.client_host("203.0.113.9", "1.2.3.4", trusted) == "203.0.113.9"  # untrusted peer: header ignored
    assert rl.client_host("10.1.1.1", "198.51.100.4, 10.2.2.2", trusted) == "198.51.100.4"
    assert rl.client_host("10.1.1.1", "spoofed, 198.51.100.4", trusted) == "198.51.100.4"  # right-most untrusted
    assert rl.client_host("10.1.1.1", "not-an-ip", trusted) == "10.1.1.1"  # malformed chain: keep the direct peer
    assert rl.client_host("10.1.1.1", "1.2.3.4", ()) == "10.1.1.1"  # nothing trusted by default
    with pytest.raises(ValueError):
        rl.trusted_proxies_from_env({"BN_RATE_LIMIT_TRUSTED_PROXIES": "not-a-network"})


def test_limiter_scope_is_reported_as_process_local():
    lim, _ = _lim()
    assert lim.stats()["scope"] == "process-local"  # N replicas allow N x the rate: needs an edge/shared limiter


# ---- through the real app (throwaway DB) ------------------------------------------------------------------------------
def _app(monkeypatch, settings, db, **env) -> TestClient:
    from brain_nexus.app import create_app

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return TestClient(create_app(settings=settings, db=db), base_url="https://testserver")


def test_app_forged_token_flood_is_limited_and_leaves_no_state(monkeypatch, settings, db):
    c = _app(monkeypatch, settings, db, BN_RATE_LIMIT_SCALE="0.02")  # peer burst 2, global 12
    codes = [c.get("/sandbox/v1/brands", headers={"Authorization": f"Bearer {secrets.token_urlsafe(32)}"}).status_code
             for _ in range(40)]
    assert codes[:2] == [401, 401] and set(codes[2:]) == {429}
    s = c.app.state.rate_limiter.stats()
    assert s["active_buckets"] == 2 and s["verified_credentials"] == 0
    body = c.get("/sandbox/v1/brands", headers={"Authorization": "Bearer echo-me-not-0123456789abcdef"})
    assert body.status_code == 429 and "echo-me-not" not in body.text


def test_app_genuine_tokens_of_two_tenants_have_their_own_buckets(monkeypatch, settings, db):
    from brain_nexus.tests.conftest import TOKENS

    c = _app(monkeypatch, settings, db, BN_RATE_LIMIT_SCALE="0.02")  # sandbox_api burst 6
    t1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}
    t2 = {"Authorization": f"Bearer {TOKENS['publisher_t2']}"}
    assert c.get("/sandbox/v1/brands", headers=t1).status_code == 200
    assert c.get("/sandbox/v1/brands", headers=t2).status_code == 200
    codes = [c.get("/sandbox/v1/brands", headers=t1).status_code for _ in range(12)]
    assert 429 in codes, codes  # tenant A exhausted its own bucket
    assert c.get("/sandbox/v1/brands", headers=t2).status_code == 200  # tenant B unaffected by tenant A


def test_app_revoked_and_rotated_sessions_fall_back_to_unverified(monkeypatch, settings, db):
    from brain_nexus.core.sessions import SESSION_COOKIE
    from brain_nexus.tests.conftest import principal

    c = _app(monkeypatch, settings, db, BN_RATE_LIMIT_SCALE="0.02")
    store = c.app.state.sandbox.auth_runtime.sessions
    lim = c.app.state.rate_limiter
    tok, _rec = store.create(principal(), auth_method="dev_token")
    jar = TestClient(c.app, base_url="https://testserver", cookies={SESSION_COOKIE: tok})
    assert jar.get("/sandbox/v1/brands").status_code == 200
    assert lim.is_verified(credential_key(None, tok))
    new_tok, _ = store.rotate(tok)  # rotation: the old session stops working
    assert jar.get("/sandbox/v1/brands").status_code == 401
    assert not lim.is_verified(credential_key(None, tok))
    fresh = TestClient(c.app, base_url="https://testserver", cookies={SESSION_COOKIE: new_tok})
    assert fresh.get("/sandbox/v1/brands").status_code == 200 and lim.is_verified(credential_key(None, new_tok))
    assert store.revoke(new_tok) is True  # revocation: rejected at once and unverified
    assert fresh.get("/sandbox/v1/brands").status_code == 401
    assert not lim.is_verified(credential_key(None, new_tok))


# ---- in-process pipeline calls and the scheduler's runner session ------------------------------------------------------
def test_app_in_process_calls_are_never_charged_and_the_marker_cannot_be_forged(monkeypatch, settings, db):
    """The production pipeline chains endpoints in-process (AsgiClient). That fan-out is not network traffic: one
    operator request (or one scheduled fire) must not cost N tokens, and a busy scheduler worker must not throttle
    its own scheduled runs. A network client cannot claim the in-process marker."""
    from brain_nexus.agents.central_brain.production_b9c_dispatch import AsgiClient
    from brain_nexus.tests.conftest import TOKENS

    c = _app(monkeypatch, settings, db, BN_RATE_LIMIT_SCALE="0.02")  # sandbox_api burst 6
    auth = {"Authorization": f"Bearer {TOKENS['publisher']}"}
    internal = AsgiClient(c.app)
    assert {internal.request("GET", "/sandbox/v1/brands", headers=auth).status_code for _ in range(40)} == {200}
    assert c.app.state.rate_limiter.stats()["active_buckets"] == 0  # in-process calls allocate no limiter state
    forged = {**auth, rl.INTERNAL_SCOPE_KEY: "true", "X-BN-Internal-Call": "1"}  # headers never reach the scope key
    codes = [c.get("/sandbox/v1/brands", headers=forged).status_code for _ in range(12)]
    assert 429 in codes, codes


def test_runner_workload_session_is_a_verified_credential(monkeypatch, settings, db):
    """A live in-process runner session authenticates like any genuine credential (it earns its own bucket), and
    its in-process calls stay uncharged even far beyond the burst."""
    from brain_nexus.agents.central_brain.production_b9c_dispatch import AsgiClient
    from brain_nexus.tests.conftest import B1, T1
    from brain_nexus.workflows.automation import runner_identity as RI

    c = _app(monkeypatch, settings, db, BN_RATE_LIMIT_SCALE="0.02")
    svc = c.app.state.sandbox
    p = RI.runner_principal(T1, B1, "00000000-0000-4000-8000-000000000040")
    with RI.runner_session(p) as authz:
        tok, mark = rl.bind_auth_mark()
        try:
            assert svc.principal(authz) is p
        finally:
            rl.reset_auth_mark(tok)
        assert mark.authenticated is True
        api = AsgiClient(c.app)
        codes = {api.request("GET", "/sandbox/v1/brands", headers={"authorization": authz}).status_code
                 for _ in range(30)}
    assert codes == {200}, codes
    assert c.app.state.rate_limiter.stats()["active_buckets"] == 0
