"""Source connector port and gateway (Batch 4 lane E; W02/W03). Pure tests: no network, no DB, no provider.

Real connectors are disabled stubs: construction raises and the gateway refuses them before construction
(no approved provider-gateway entry). Manual and synthetic adapters stay strictly apart; retries are bounded;
a failed/delayed/unavailable fetch reports no records and a null count (never zero)."""

from __future__ import annotations

import pytest

from brain_nexus.connectors import source_connectors as sc
from brain_nexus.connectors.provider_gateway import ProviderSpec

W = ("2026-01-01T00:00:00.000Z", "2026-02-01T00:00:00.000Z")


def _req(connector="synthetic_fixture", method="api", records=(), simulate="ok"):
    return sc.FetchRequest(connector_id=connector, source_id="s1", method=method, window_start_at=W[0],
                           window_end_at=W[1], records=records, simulate=simulate)


def test_real_adapter_construction_raises_and_gateway_refuses_before_construction():
    with pytest.raises(sc.RealConnectorDisabled):
        sc.DisabledRealSourceAdapter("search_trends_api")
    g = sc.SourceConnectorGateway()
    for cid, spec in sc.CONNECTORS.items():
        if spec.kind != "real":
            continue
        res = g.fetch(_req(cid))
        assert res.outcome == "REFUSED" and res.records == () and res.record_count is None
        assert "PROVIDER_NOT_APPROVED" in res.reason and res.attempts == 0
    assert g.real_adapter_constructions == 0


def test_real_connector_stays_disabled_even_with_an_approved_gateway_entry(monkeypatch):
    monkeypatch.setitem(sc.DEFAULT_REGISTRY, "news_feed_api",
                        ProviderSpec("news_feed_api", "real", "APPROVED", "rc-test", 1))
    g = sc.SourceConnectorGateway()
    adm = g.admit("news_feed_api", "api")
    assert not adm.admitted and adm.code == "REAL_CONNECTOR_DISABLED"
    with pytest.raises(sc.RealConnectorDisabled):  # defence in depth: the adapter itself cannot be built
        g._adapter(sc.CONNECTORS["news_feed_api"])


def test_an_approved_connector_with_its_adapter_waits_for_its_record(monkeypatch):
    monkeypatch.setitem(sc.DEFAULT_REGISTRY, "news_feed_api", ProviderSpec("news_feed_api", "real", "APPROVED", "rc-test", 1))
    adapter = {"news_feed_api": sc.SyntheticFixtureAdapter()}
    gate = lambda record: sc.SourceConnectorGateway(real_adapters=adapter, record=record).admit("news_feed_api", "api")  # noqa: E731
    assert gate(None).code == "CONNECTOR_NOT_APPROVED"
    assert gate(lambda key, act: ("CONNECTOR_RECORD_ENDED", f"{key} {act}")).reason == "news_feed_api read"
    assert gate(lambda key, act: None).admitted


def test_scraping_and_rank_checks_are_never_admitted():
    g = sc.SourceConnectorGateway()
    for method in sc.FORBIDDEN_METHODS:
        for cid in ("synthetic_fixture", "manual_import", "serp_rank_api"):
            assert g.admit(cid, method).code == "METHOD_FORBIDDEN"
    assert g.admit("unknown_thing", "api").code == "UNKNOWN_CONNECTOR"
    assert g.admit("manual_import", "api").code == "METHOD_MISMATCH"


def test_manual_and_synthetic_records_stay_apart():
    recs = ({"record_id": "m", "synthetic": False}, {"record_id": "s", "synthetic": True})
    g = sc.SourceConnectorGateway()
    man = g.fetch(_req("manual_import", "export", recs))
    syn = g.fetch(_req("synthetic_fixture", "api", recs))
    assert [r["record_id"] for r in man.records] == ["m"] and man.synthetic is False
    assert [r["record_id"] for r in syn.records] == ["s"] and syn.synthetic is True


@pytest.mark.parametrize("sim,outcome,attempts,backoff", [
    ("ok", "FETCHED", 1, ()), ("transient", "FETCHED", 2, (2,)), ("failed", "FAILED", 3, (2, 4)),
    ("rate_limited", "RATE_LIMITED", 3, (2, 4)), ("delayed", "DELAYED", 1, ()), ("unavailable", "UNAVAILABLE", 1, ())])
def test_bounded_retries_and_failure_is_never_zero(sim, outcome, attempts, backoff):
    res = sc.SourceConnectorGateway().fetch(_req(simulate=sim, records=({"record_id": "s", "synthetic": True},)))
    assert (res.outcome, res.attempts, res.backoff_s) == (outcome, attempts, backoff)
    assert res.attempts <= sc.MAX_ATTEMPTS
    if outcome == "FETCHED":
        assert res.record_count == 1
    else:
        assert res.record_count is None and res.records == ()


def test_max_attempts_is_clamped_and_manifest_is_deterministic():
    g = sc.SourceConnectorGateway()
    assert g.fetch(_req(simulate="failed"), max_attempts=50).attempts == sc.MAX_ATTEMPTS
    assert g.fetch(_req()).manifest_sha256 == g.fetch(_req()).manifest_sha256


def test_readiness_rows_carry_names_only():
    rows = sc.readiness_rows()
    assert {r["connector_id"] for r in rows} == set(sc.CONNECTORS)
    assert all(not r["admitted_now"] for r in rows if r["kind"] == "real")
    assert all(r["paid"] is None for r in rows if r["kind"] == "real")  # paid status unknown, never assumed
    assert all(n.endswith("_REF") for r in rows for n in r["env_var_names"])  # vault reference names, no values
