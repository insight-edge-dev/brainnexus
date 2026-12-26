"""WhatsApp gateway bridge configuration (Mission 39 lane WA; EXPERIMENTAL / PROPOSED; sandbox, pre-T00).

Non-secret: ``BN_WHATSAPP_GATEWAY_ENABLED`` (default 0), ``BN_WA_GATEWAY_URL`` (default http://127.0.0.1:47811;
loopback only), ``BN_WA_LEASE_TTL_S`` (default 120). Secret (name only): ``BN_WA_GATEWAY_SECRET`` (shared HMAC key
with the gateway; read on demand, never stored, logged or returned).

Rules (deterministic, never an LLM):

* The experimental engines are **hard-disabled in staging and production**: ``experimental_allowed()`` is False there
  whatever the flags say, and ``check_deployment`` refuses to build the publishing services when
  ``BN_WHATSAPP_GATEWAY_ENABLED=1`` is set in a deployed environment (fail closed).
* The real loopback transport is used only when ``BN_WHATSAPP_GATEWAY_ENABLED=1`` AND ``BN_PROVIDER_REAL_ENABLED=1``
  AND not under test (``BN_ENV=test`` or pytest). Otherwise the in-memory mock gateway (synthetic) is used.
* Even with the real transport, engine-driven sends stay refused: the publish gate runs sandbox-only and records a
  synthetic receipt, so a real WhatsApp message must never be produced through it (``REAL_SEND_REQUIRES_LIVE_GATE``).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

SECRET_NAMES = ("BN_WA_GATEWAY_SECRET",)
NONSECRET_NAMES = ("BN_WHATSAPP_GATEWAY_ENABLED", "BN_WA_GATEWAY_URL", "BN_WA_LEASE_TTL_S")
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
DEPLOYED = frozenset({"staging", "production"})


class WhatsAppConfigError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _default_get() -> Callable[[str], str | None]:
    try:
        from brain_nexus.config.environment import bootstrap_environment

        src = bootstrap_environment()
        return lambda k: src.get(k) or os.environ.get(k) or None
    except Exception:  # noqa: BLE001 - configuration errors surface through load_settings
        return lambda k: os.environ.get(k) or None


def _env(get: Callable[[str], str | None]) -> str:
    from brain_nexus.config.environment import ALIASES

    return ALIASES.get((get("BN_ENV") or "dev").strip().lower(), "invalid")


@dataclass(frozen=True)
class WhatsAppGatewayConfig:
    env: str
    gateway_flag: bool
    gateway_url: str
    lease_ttl_s: int
    _get: Callable[[str], str | None] = field(repr=False, compare=False, default=lambda k: None)

    def secret(self) -> bytes | None:
        v = self._get("BN_WA_GATEWAY_SECRET")
        return v.encode("utf-8") if v else None

    def present(self, name: str) -> bool:
        return bool(self._get(name))

    def experimental_allowed(self) -> tuple[bool, str]:
        if self.env in DEPLOYED:
            return False, f"HARD_DISABLED_IN_{self.env.upper()}"
        return True, "SANDBOX_EXPERIMENTAL"

    def readiness(self, transport_name: str) -> dict:
        allowed, why = self.experimental_allowed()
        return {"status": "EXPERIMENTAL_DISABLED_BY_DEFAULT", "env": self.env, "experimental_allowed": allowed,
                "experimental_reason": why, "gateway_flag": self.gateway_flag, "gateway_url": self.gateway_url,
                "transport": transport_name, "credentials": {n: ("present" if self.present(n) else "absent")
                                                            for n in SECRET_NAMES},
                "default_path": "MANUAL_ADMIN_WORK_ORDER", "live_publishing_enabled": False,
                "engine_real_sends": "REFUSED_UNTIL_LIVE_GATE (T47/T50/T51)",
                "platform_terms": "unofficial clients violate WhatsApp's Terms; see docs/sandbox/WHATSAPP_GATEWAY.md"}


def load_whatsapp_config(get: Callable[[str], str | None] | None = None) -> WhatsAppGatewayConfig:
    g = get or _default_get()
    url = (g("BN_WA_GATEWAY_URL") or "http://127.0.0.1:47811").strip()
    u = urlsplit(url)
    if u.scheme != "http" or (u.hostname or "") not in LOOPBACK_HOSTS or not u.port or u.path not in ("", "/"):
        raise WhatsAppConfigError("GATEWAY_URL_NOT_LOOPBACK", "BN_WA_GATEWAY_URL must be http://<loopback>:<port>")
    raw_ttl = (g("BN_WA_LEASE_TTL_S") or "120").strip()
    if not raw_ttl.isdigit() or not 30 <= int(raw_ttl) <= 3600:
        raise WhatsAppConfigError("CONFIG_INVALID", "BN_WA_LEASE_TTL_S must be 30-3600")
    return WhatsAppGatewayConfig(env=_env(g), gateway_flag=(g("BN_WHATSAPP_GATEWAY_ENABLED") or "0") == "1",
                                 gateway_url=url.rstrip("/"), lease_ttl_s=int(raw_ttl), _get=g)


def check_deployment(cfg: WhatsAppGatewayConfig) -> None:
    """Fail closed: a deployed environment must never even enable the experimental gateway."""
    if cfg.env in DEPLOYED and cfg.gateway_flag:
        raise WhatsAppConfigError("WHATSAPP_GATEWAY_FORBIDDEN_IN_DEPLOYED_ENV",
                                  f"BN_WHATSAPP_GATEWAY_ENABLED=1 is refused in {cfg.env} (experimental, unofficial "
                                  "WhatsApp clients; production HOLD)")


def real_transport_allowed(cfg: WhatsAppGatewayConfig, environ: Mapping[str, str] | None = None) -> tuple[bool, str]:
    env = os.environ if environ is None else environ
    if not cfg.gateway_flag:
        return False, "BN_WHATSAPP_GATEWAY_ENABLED is not 1"
    if env.get("BN_PROVIDER_REAL_ENABLED") != "1":
        return False, "BN_PROVIDER_REAL_ENABLED is not 1"
    if cfg.env in DEPLOYED:
        return False, f"hard-disabled in {cfg.env}"
    if cfg.env == "test" or env.get("BN_ENV", "development") == "test" or "PYTEST_CURRENT_TEST" in env:
        return False, "the real gateway transport is never used under test"
    return True, "allowed"


__all__ = ["WhatsAppGatewayConfig", "WhatsAppConfigError", "load_whatsapp_config", "check_deployment",
           "real_transport_allowed", "SECRET_NAMES", "NONSECRET_NAMES"]
