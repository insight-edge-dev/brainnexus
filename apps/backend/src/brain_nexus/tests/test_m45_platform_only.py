"""Mission 45: which AI services the platform uses is not for the people of a client (no database)."""

from __future__ import annotations

import pytest

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import is_client_person, operator_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.sandbox import watchdog_router
from brain_nexus.sandbox.providers_router import build_providers_router
from brain_nexus.sandbox.service import SandboxError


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


def test_an_administrator_and_a_development_token_still_read_them():
    for p in (person(operator_tenant(), "s", "platform_admin"), person("client-a", None)):
        assert routes(p)["/sandbox/v1/providers"](authorization=None)["real_execution"] == "DISABLED"
    assert is_client_person(person("client-a")) and not is_client_person(person("client-a", None))
    assert not is_client_person(person(operator_tenant()))
