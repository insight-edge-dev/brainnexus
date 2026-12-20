"""/sandbox/v1/providers: read-only provider gateway health (batch 5, lane A; sandbox).

Static, in-process state of the single provider gateway: registry decision, whether real execution is enabled
(``BN_PROVIDER_REAL_ENABLED``; always DISABLED under tests), circuit state, last error kind, supported operations,
the tenant's approved cap (0 today for every real provider) and the count of real calls made by this process.
Nothing is called, reserved or written. ``configured`` only says a credential *reference* exists; no value is
read or returned. Internal principals only (a client principal is refused).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Header

from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.core.contracts import format_utc, utc_now_ms
from brain_nexus.sandbox.models import ProviderHealthList
from brain_nexus.sandbox.service import SandboxService


def build_providers_router(svc: SandboxService,
                           gateway: Callable[[], ProviderGateway] | None = None) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/providers")

    def _gw() -> ProviderGateway:
        if gateway is not None:
            return gateway()
        return svc.brain.gateway  # the gateway the Central Brain really uses

    @r.get("", response_model=ProviderHealthList)
    def providers(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)  # internal principals only (a client principal is refused)
        gw = _gw()
        return {"items": gw.health_report(p.scope.tenant_id),
                "real_execution": "ENABLED" if gw.real_execution_enabled() else "DISABLED",
                "checked_at": format_utc(utc_now_ms()), "synthetic": True}

    return r


__all__ = ["build_providers_router"]
