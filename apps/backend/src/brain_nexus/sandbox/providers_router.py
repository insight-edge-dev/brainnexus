"""/sandbox/v1/providers: read-only provider gateway health (batch 5, lane A; sandbox).

Static, in-process state of the single provider gateway: registry decision, whether real execution is enabled
(``BN_PROVIDER_REAL_ENABLED``; always DISABLED under tests), circuit state, last error kind, supported operations,
the tenant's approved cap (0 today for every real provider) and the count of real calls made by this process.
Nothing is called, reserved or written. ``configured`` only says a credential *reference* exists; no value is
read or returned. For the administrators of the platform only: everybody else who is signed in is refused (Mission 45).
A development token is not a person and is refused outside development.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Header

from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import is_platform_admin
from brain_nexus.core.contracts import format_utc, utc_now_ms
from brain_nexus.connectors.elevenlabs_readiness import local_readiness
from brain_nexus.sandbox.models import ElevenLabsReadiness, ProviderHealthList
from brain_nexus.sandbox.service import PLATFORM_ONLY, SandboxError, SandboxService


def build_providers_router(svc: SandboxService,
                           gateway: Callable[[], ProviderGateway] | None = None) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/providers")

    def _gw() -> ProviderGateway:
        if gateway is not None:
            return gateway()
        return svc.brain.gateway  # the gateway the Central Brain really uses

    def _internal(authorization: str | None) -> Principal:
        p = svc.principal(authorization)  # a client principal is refused here
        if p.session_id is not None and not is_platform_admin(p):
            raise SandboxError(403, PLATFORM_ONLY, "the AI services of the platform are managed by the platform team")
        return p

    @r.get("", response_model=ProviderHealthList)
    def providers(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _internal(authorization)
        gw = _gw()
        return {"items": gw.health_report(p.scope.tenant_id),
                "real_execution": "ENABLED" if gw.real_execution_enabled() else "DISABLED",
                "checked_at": format_utc(utc_now_ms()), "synthetic": True}

    @r.get("/elevenlabs/readiness", response_model=ElevenLabsReadiness)
    def elevenlabs_readiness(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Mission 39: what is still missing before one bounded ElevenLabs narration. Local files only (provider
        config, voice consent registry, human voice-check marker); activation records are NOT_CHECKED here (CLI
        ``./dev.sh elevenlabs readiness --db``). Zero network; the key is reported as present/absent only."""
        _internal(authorization)
        out = local_readiness()
        keep = ("ready", "checks", "missing", "voices", "model_id", "next_actions")
        return {k: out[k] for k in keep} | {
            "provider": "elevenlabs", "network_calls": 0,
            "real_execution": "ENABLED" if _gw().real_execution_enabled() else "DISABLED",
            "checked_at": format_utc(utc_now_ms()), "synthetic": True}

    return r


__all__ = ["build_providers_router"]
