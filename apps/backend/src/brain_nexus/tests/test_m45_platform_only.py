"""Mission 45: which AI services the platform uses is not for the people of a client (no database)."""

from __future__ import annotations

import pytest

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import is_client_person, operator_tenant, sees_supplier_costs
from brain_nexus.core.content_items import _costs_visible
from brain_nexus.core.contracts import Scope
from brain_nexus.core.work_map import WorkMap
from brain_nexus.sandbox import watchdog_router
from brain_nexus.sandbox.benchmark_router import build_benchmark_router, without_prices
from brain_nexus.sandbox.content_router import portal_view
from brain_nexus.sandbox.generation_router import without_costs
from brain_nexus.sandbox.providers_router import build_providers_router
from brain_nexus.sandbox.service import SandboxError
from brain_nexus.workflows.executions import _sees_costs


def person(tenant: str, session: str | None = "s", *roles: str) -> Principal:
    return Principal("somebody", frozenset(roles or ("tenant_admin",)), Scope(tenant_id=tenant, brand_id=None, property_id=None), human=True, session_id=session)


class Gateway:
    asked: list[str] = []

    def health_report(self, tenant: str) -> list:
        self.asked.append(tenant)
        return []

    def real_execution_enabled(self) -> bool:
        return False


class Service:
    def __init__(self, p: Principal):
        self.p = p

    def principal(self, _authorization):
        return self.p


def routes(p: Principal) -> dict:
    return {r.path: r.endpoint for r in build_providers_router(Service(p), gateway=Gateway).routes}


@pytest.mark.parametrize("path", ["/sandbox/v1/providers", "/sandbox/v1/providers/elevenlabs/readiness"])
@pytest.mark.parametrize("role", ["tenant_admin", "publisher", "sandbox_approver"])
def test_nobody_signed_in_for_a_client_reads_the_services(path, role):
    Gateway.asked.clear()
    with pytest.raises(SandboxError) as e:
        routes(person("client-a", "s", role))[path](authorization=None)
    assert (e.value.status, e.value.error_code) == (403, "PLATFORM_ONLY")
    assert Gateway.asked == []  # refused before anything is read


def test_nobody_of_the_platform_but_an_administrator_reads_them():
    with pytest.raises(SandboxError) as e:
        routes(person(operator_tenant(), "s", "operator"))["/sandbox/v1/providers"](authorization=None)
    assert (e.value.status, e.value.error_code) == (403, "PLATFORM_ONLY")


@pytest.mark.parametrize("role", ["tenant_admin", "billing_approver", "account_owner", "publisher"])
def test_nobody_signed_in_for_a_client_sees_what_the_suppliers_cost(role):
    mine, ours = person("client-a", "s", role), person(operator_tenant(), "s", "platform_admin")
    for may in (sees_supplier_costs, _costs_visible, _sees_costs, WorkMap._sees_costs):  # the content page, a run, the map: one rule
        assert may(mine) is False and may(ours) is True
    order = {"kind": "picture", "status": "completed", "reserved_microcredits": 5, "cost_microcredits": 4}
    seen = without_costs({"items": [order], "by_provider": [{"provider_id": "openai", "cost_microcredits": 4}], "cost_microcredits": 4, "unsettled": 0, "note": "n"})
    assert seen == {"items": [{**order, "reserved_microcredits": None, "cost_microcredits": None}], "by_provider": [], "cost_microcredits": None, "unsettled": 0, "note": "n"}
    assert "costs.supplier" not in portal_view(mine)["permissions"] and "costs.supplier" in portal_view(ours)["permissions"]


@pytest.mark.parametrize("role", ["tenant_admin", "publisher", "sandbox_approver"])
def test_nobody_signed_in_for_a_client_reads_the_state_of_the_servers(role, monkeypatch):
    monkeypatch.setattr(watchdog_router, "read_watchdog_state", lambda _path: {"status": "MISSING"})

    def state(p: Principal):
        return next(r.endpoint for r in watchdog_router.build_watchdog_router(Service(p)).routes)(authorization=None)

    with pytest.raises(SandboxError) as e:
        state(person("client-a", "s", role))
    assert (e.value.status, e.value.error_code) == (403, "PLATFORM_ONLY")
    assert state(person(operator_tenant(), "s", "platform_admin")) == {"status": "MISSING"}
    with pytest.raises(SandboxError):  # nor a development token of a client: no tool needs it
        state(person("client-a", None))


@pytest.mark.parametrize("role", ["tenant_admin", "publisher", "brand_editor", "sandbox_approver"])
def test_nobody_signed_in_for_a_client_reads_what_a_service_costs(role):
    def plan(p: Principal, gateway=lambda: pytest.fail("read before the refusal")):
        found = {r.path: r.endpoint for r in build_benchmark_router(Service(p), gateway=gateway).routes}
        return found["/sandbox/v1/benchmark/plan"](stage="full", mode="live", brand_id=None, authorization=None)

    with pytest.raises(SandboxError) as e:
        plan(person("client-a", "s", role))
    assert (e.value.status, e.value.error_code) == (403, "PLATFORM_ONLY")


def test_a_client_reads_its_own_test_run_without_our_prices():
    run = {"run_id": "r", "plan": {"stage": "full", "costs": {"lines": [{"max_microcredits": 5}], "stage_maximum": "USD 5"}},
           "samples": [{"sample_id": "S1", "status": "PRODUCED", "max_usd": "5", "cost": {"cost_microcredits": 5}}],
           "failure": {"code": "CAP_EXCEEDED", "message": "needs USD 5 more", "budget": {"left": 5}, "network_calls": 0},
           "items": [{"item_id": "D01", "ledger": [{"x": 5}], "reconciled_cost": 5, "usage": {"seconds": 8}, "verdict": "PASS"}]}
    assert without_prices(run) == {
        "run_id": "r", "plan": {"stage": "full"}, "samples": [{"sample_id": "S1", "status": "PRODUCED"}],
        "failure": {"code": "CAP_EXCEEDED", "message": "not shown here", "network_calls": 0},
        "items": [{"item_id": "D01", "usage": {"seconds": 8}, "verdict": "PASS"}]}


def test_an_administrator_and_a_development_token_still_read_them():
    for p in (person(operator_tenant(), "s", "platform_admin"), person("client-a", None)):
        assert routes(p)["/sandbox/v1/providers"](authorization=None)["real_execution"] == "DISABLED"
    assert is_client_person(person("client-a")) and not is_client_person(person("client-a", None))
    assert not is_client_person(person(operator_tenant()))
