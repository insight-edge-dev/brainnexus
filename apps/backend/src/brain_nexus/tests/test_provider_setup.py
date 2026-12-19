"""Batch 5 integration: provider_setup wires routes/rates/factory but never authorizes a real call (DB-free)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.connectors.provider_setup import configure_gateway
from brain_nexus.connectors.provider_types import Operation, ProviderError, ProviderRequest

EXAMPLE = Path(__file__).resolve().parents[3] / "config" / "providers.example.json"


def _gw() -> ProviderGateway:
    return ProviderGateway(db=None, settings=None)  # type: ignore[arg-type]  (no DB needed for wiring)


def _req(provider: str) -> ProviderRequest:
    return ProviderRequest(idempotency_key="k-setup-0001", correlation_id="c", tenant_id="t", brand_id="b",
                           provider_id=provider, operation=Operation.TEXT)


def test_noop_under_test_env():
    gw = _gw()
    configure_gateway(gw, environ={"BN_ENV": "test", "BN_PROVIDER_CONFIG": str(EXAMPLE)})
    assert gw.route_resolver is None and "openai" not in gw._factories


def test_missing_config_keeps_mock_only(tmp_path):
    gw = _gw()
    configure_gateway(gw, environ={"BN_ENV": "dev", "BN_PROVIDER_CONFIG": str(tmp_path / "absent.json"),
                                   "BN_PROVIDER_GATEWAY_CONFIG": str(tmp_path / "absent-gw.json")})
    assert gw.route_resolver is None and "openai" not in gw._factories


def test_pending_template_registers_factory_but_refuses_routes(tmp_path):
    cfg = tmp_path / "providers.json"
    shutil.copy(EXAMPLE, cfg)
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert all(r.get("model_id") is None for r in data.get("routes", [])), "template must stay PENDING_OWNER"
    gw = _gw()
    configure_gateway(gw, environ={"BN_ENV": "dev", "BN_PROVIDER_CONFIG": str(cfg),
                                   "BN_PROVIDER_GATEWAY_CONFIG": str(tmp_path / "absent-gw.json")})
    assert "openai" in gw._factories          # registered...
    assert gw.real_adapter_constructions == 0  # ...never constructed
    assert gw._real_adapters == {}
    assert gw.route_resolver(_req("mock")).model_id is None  # mock untouched
    with pytest.raises(ProviderError) as e:
        gw.route_resolver(_req("openai"))
    assert e.value.kind.value in {"not_authorized", "unsupported"}
