"""Transport between the backend and the loopback WhatsApp gateway (Mission 39 lane WA; EXPERIMENTAL / PROPOSED).

``GatewayTransport.call(method, path, body)`` is the only way the backend talks to the gateway. Implementations:

* ``MockGatewayTransport`` (``mock_transport.py``): in-memory simulation of the gateway contract (the same rules as
  ``apps/whatsapp-gateway/src/gateway.ts``). Default everywhere; every receipt it produces is ``synthetic``.
* ``RealGatewayTransport`` (here): stdlib ``urllib`` to the **loopback** gateway only, HMAC-signed
  (``signing.py``). Refuses (``TRANSPORT_DISABLED``) unless ``config.real_transport_allowed`` holds at call time.
  Never logs bodies, headers, QR payloads or the secret.

Errors: ``GatewayCallError`` = the gateway answered with a refusal (nothing was sent by that call);
``GatewayUnavailable`` = network failure (for a send: the outcome is UNKNOWN -> AMBIGUOUS, never retried blindly).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Protocol
from urllib.parse import urlsplit

from brain_nexus.publishing.whatsapp.config import LOOPBACK_HOSTS, WhatsAppGatewayConfig, real_transport_allowed
from brain_nexus.publishing.whatsapp.signing import signed_headers


class GatewayCallError(RuntimeError):
    def __init__(self, status: int, code: str, message: str = "", details: dict[str, Any] | None = None):
        super().__init__(message or code)
        self.status, self.code, self.message, self.details = status, code, message or code, details or {}


class GatewayUnavailable(RuntimeError):
    code = "GATEWAY_UNREACHABLE"


class GatewayTransport(Protocol):
    name: str
    synthetic: bool

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]: ...


class RealGatewayTransport:
    """Loopback HTTP to apps/whatsapp-gateway. Disabled unless explicitly allowed (see module doc)."""

    name = "real"
    synthetic = False

    def __init__(self, cfg: WhatsAppGatewayConfig, timeout_s: float = 60.0):
        self.cfg, self.timeout_s = cfg, timeout_s

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        ok, why = real_transport_allowed(self.cfg)
        if not ok:
            raise GatewayCallError(503, "TRANSPORT_DISABLED", f"real gateway transport disabled: {why}")
        secret = self.cfg.secret()
        if not secret or len(secret) < 32:
            raise GatewayCallError(503, "GATEWAY_SECRET_MISSING", "BN_WA_GATEWAY_SECRET is not configured")
        url = self.cfg.gateway_url + path
        if (urlsplit(url).hostname or "") not in LOOPBACK_HOSTS:  # defence in depth (config already checks)
            raise GatewayCallError(503, "GATEWAY_URL_NOT_LOOPBACK", "the gateway must be on loopback")
        data = b"" if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        req = urllib.request.Request(url, data=data or None, method=method,
                                     headers=signed_headers(secret, method, path, data))
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:  # noqa: S310 - loopback only
                return json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            try:
                j = json.loads(e.read().decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                j = {}
            raise GatewayCallError(e.code, str(j.get("code") or f"HTTP_{e.code}"), str(j.get("message") or ""),
                                   j.get("details") or {}) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            raise GatewayUnavailable("the gateway did not answer") from None


__all__ = ["GatewayTransport", "RealGatewayTransport", "GatewayCallError", "GatewayUnavailable"]
