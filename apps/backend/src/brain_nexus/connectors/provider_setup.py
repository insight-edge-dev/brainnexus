"""Wire the OpenAI adapter and config-driven model routing into a ProviderGateway (batch 5 integration, main session).

This only *registers* things. It never authorizes a call: ``ProviderGateway._real_gate`` still refuses every real
request unless ALL hold (registry decision APPROVED via the ignored local override, ``BN_PROVIDER_REAL_ENABLED=1``,
``BN_ENV != test``, an independently approved ``spend_limits`` row with staged limits and
``purpose='staging_evaluation'``, an OWNER_VERIFIED rate and a routed model). With the default (absent) local files the
gateway is exactly the zero-spend mock gateway.

Read (git-ignored, owner-filled, never committed):
* ``.local/provider_gateway.json`` (or ``BN_PROVIDER_GATEWAY_CONFIG``): timeouts, retries, decision overrides.
* ``.local/providers.json`` (or ``BN_PROVIDER_CONFIG``): routes (model ids) + rate snapshots. Template:
  ``apps/backend/config/providers.example.json`` (every model id and rate is null = PENDING_OWNER).
The API key itself is read only by the adapter, at construction, from the env var *named* in the config.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from brain_nexus.config.environment import REPO_ROOT
from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors import model_routing
from brain_nexus.connectors.provider_types import ProviderRequest

PROVIDER_CONFIG_ENV = "BN_PROVIDER_CONFIG"
DEFAULT_PROVIDER_CONFIG = ".local/providers.json"


def _resolve_path(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else REPO_ROOT / p


def provider_config_path(environ: Mapping[str, str] | None = None) -> Path:
    """The provider routing/pricing file (non-secret): ``BN_PROVIDER_CONFIG``, default ``.local/providers.json``,
    relative paths resolved against the repository root. The one place this path is computed."""
    env = os.environ if environ is None else environ
    return _resolve_path(env.get(PROVIDER_CONFIG_ENV) or DEFAULT_PROVIDER_CONFIG)


def paid_files_dir(env: Mapping[str, str] | None = None) -> Path:
    """Where the files lie that suppliers answered with and were paid for (``PaidFileStore``): beside the provider configuration."""
    return provider_config_path(env).parent / "paid-media"


def in_force(gw):
    """``gw``, or a new one when a person changed the prices or models since it was made (Mission 45): a program that runs for weeks would
    otherwise refuse every order as "prices changed", also after the budget was approved again. A file that cannot be read changes
    nothing: the old gateway keeps the old prices, and no approval of the new ones fits it."""
    import hashlib

    if os.environ.get("BN_ENV", "dev") == "test":
        return gw
    try:
        now = hashlib.sha256(provider_config_path().read_bytes()).hexdigest()
        if now == gw.provider_config_sha256:
            return gw
        return configure_gateway(type(gw)(gw.db, gw.settings, worker_id=gw.worker_id))
    except (OSError, ValueError):  # a file that is gone, or not (yet) a valid one
        return gw


def configure_gateway(gw, environ: Mapping[str, str] | None = None, *, audio_source=None):
    """Apply local settings, routes, rates and the OpenAI factory to ``gw``. Returns ``gw``. Never under BN_ENV=test.
    ``audio_source`` (sha256 -> bytes, MIME type): the brand's stored narration an avatar clip may be lip-synced to."""
    env = os.environ if environ is None else environ
    if env.get("BN_ENV", "dev") == "test":
        return gw
    gw.gateway_settings = gp.load_gateway_settings(environ=env)
    cfg = provider_config_path(env)
    if not cfg.is_file():
        return gw  # no owner config: mock only (every real route PENDING_OWNER)
    data = model_routing.load_config(cfg)
    routes = model_routing.routes_from(data)
    rates = model_routing.rates_from(data)
    purpose_routes = model_routing.purpose_routes_from(data)  # Batch 8 lane A
    gw.rates = {**gw.rates, **rates}
    gw.model_ends = model_routing.model_ends(data)
    # Batch 9 lane 1: the real path also needs the named-human activation records (owner verification of THIS
    # config file, provider approval, GO) and bounds image requests by the configured per-image ceilings.
    import hashlib

    gw.activation_required = True
    gw.provider_config_sha256 = hashlib.sha256(cfg.read_bytes()).hexdigest()
    ceilings = model_routing.image_ceilings_from(data)
    real_providers = {r.provider_id for r in routes} | {p.provider_id for p in purpose_routes}

    def resolver(request: ProviderRequest) -> ProviderRequest:
        if request.provider_id not in real_providers:
            return request
        # Batch 8 lane A: options["purpose"] routes to an OWNER_VERIFIED purpose route (budget-aware), else the
        # generic (operation, complexity) rule; the purpose option never reaches an adapter.
        routed = model_routing.resolve_purpose(request, purpose_routes, routes, rates)
        if (why := model_routing.image_ceiling_problem(routed, ceilings, rates)) is not None:  # Batch 9 lane 1
            from brain_nexus.connectors.provider_types import ErrorKind, ProviderError

            raise ProviderError(ErrorKind.NOT_AUTHORIZED, why)
        return routed

    gw.route_resolver = resolver
    from brain_nexus.connectors.adapters.mock_media import PaidFileStore

    files = gw.paid_files = PaidFileStore(paid_files_dir(env))  # D-56: on disk before anything else happens to it
    if "openai" in real_providers:
        from brain_nexus.connectors.adapters.openai_adapter import OpenAIAdapter, adapter_config_from

        config = adapter_config_from(data)
        gw.register_adapter_factory("openai", lambda: OpenAIAdapter(config, asset_store=files),
                                    supported_operations=OpenAIAdapter.supported_operations)
    if "heygen" in real_providers:  # 2026-12-21 office HeyGen lane: P06, ships disabled (providers.heygen.enabled)
        from brain_nexus.connectors.adapters.heygen_adapter import HeyGenAdapter, heygen_config_from

        hcfg = heygen_config_from(data)
        gw.register_adapter_factory("heygen", lambda: HeyGenAdapter(hcfg, audio_source=audio_source, asset_store=files),
                                    supported_operations=HeyGenAdapter.supported_operations)
    if "elevenlabs" in real_providers:  # Mission 39 lane E: P07, ships disabled (providers.elevenlabs.enabled)
        from brain_nexus.connectors.adapters.elevenlabs_adapter import ElevenLabsAdapter, elevenlabs_config_from

        ecfg = elevenlabs_config_from(data, environ=env)
        gw.register_adapter_factory("elevenlabs", lambda: ElevenLabsAdapter(ecfg, asset_store=files),
                                    supported_operations=ElevenLabsAdapter.supported_operations)
    return gw
