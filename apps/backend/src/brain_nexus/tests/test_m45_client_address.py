"""Mission 45: signed-out visitors no longer share one rate limit, and nobody chooses their own address (throwaway DB)."""

from __future__ import annotations

import ipaddress

import yaml
from fastapi.testclient import TestClient

from brain_nexus.tests.test_m39i_deploy_templates import DEPLOY

EDGE = "172.30.240.0/24"


def _app(monkeypatch, settings, db, peer: str, trusted: str = EDGE) -> TestClient:
    from brain_nexus.app import create_app

    monkeypatch.setenv("BN_RATE_LIMIT_SCALE", "0.02")  # two calls per address, twelve for everybody together
    monkeypatch.setenv("BN_RATE_LIMIT_TRUSTED_PROXIES", trusted)
    return TestClient(create_app(settings=settings, db=db), base_url="https://testserver", client=(peer, 40000))


def _calls(c: TestClient, n: int, forwarded: str | None) -> list[int]:
    h = {"X-Forwarded-For": forwarded} if forwarded else {}
    return [c.get("/sandbox/v1/brands", headers=h).status_code for _ in range(n)]


def test_two_visitors_behind_the_frontend_have_their_own_allowance(monkeypatch, settings, db):
    c = _app(monkeypatch, settings, db, "172.30.240.4")
    assert _calls(c, 4, "198.51.100.7") == [401, 401, 429, 429]
    assert _calls(c, 1, "203.0.113.20") == [401]  # another visitor is not locked out by the first
    assert _calls(c, 1, "198.51.100.7") == [429]


def test_without_the_address_all_still_share_the_frontends(monkeypatch, settings, db):
    assert _calls(_app(monkeypatch, settings, db, "172.30.240.4"), 3, None) == [401, 401, 429]


def test_a_visitor_who_reaches_the_api_directly_cannot_choose_an_address(monkeypatch, settings, db):
    c = _app(monkeypatch, settings, db, "198.51.100.7")
    codes = [c.get("/sandbox/v1/brands", headers={"X-Forwarded-For": f"203.0.113.{i}"}).status_code for i in range(5)]
    assert codes == [401, 401, 429, 429, 429]


def test_the_deployment_trusts_its_own_network_and_nothing_else():
    c = yaml.safe_load((DEPLOY / "compose.yml").read_text(encoding="utf-8"))
    subnet = c["networks"]["edge"]["ipam"]["config"][0]["subnet"]
    assert c["services"]["backend"]["environment"]["BN_RATE_LIMIT_TRUSTED_PROXIES"] == subnet == "${BN_EDGE_SUBNET:-" + EDGE + "}"
    assert ipaddress.ip_network(EDGE).is_private
    front = c["services"]["frontend"]
    assert front["environment"]["BN_TRUST_PROXY_CLIENT_ADDRESS"] == "1"
    assert front["networks"] == ["edge"] and all(p.startswith("127.0.0.1:") for p in front["ports"])  # why it may
    caddy = (DEPLOY / "proxy" / "Caddyfile.example").read_text(encoding="utf-8")
    assert "header_up X-Forwarded-For {remote_host}" in caddy
    image = (DEPLOY.parents[1] / "apps/backend/Dockerfile").read_text(encoding="utf-8")
    assert '"--no-proxy-headers"' in image and "forwarded-allow-ips" not in image  # no second, looser judge before ours
