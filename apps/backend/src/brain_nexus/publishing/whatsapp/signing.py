"""HMAC request signing for the loopback gateway (must match apps/whatsapp-gateway/src/auth.ts byte for byte).

canonical = "bn-wa-v1\\n" + METHOD + "\\n" + PATH(+query) + "\\n" + timestamp_ms + "\\n" + nonce + "\\n" + sha256hex(body)
signature = hex(HMAC-SHA256(secret, canonical)). A shared test vector pins both implementations.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time


def canonical(method: str, path: str, timestamp: str, nonce: str, body: bytes) -> str:
    return "\n".join(["bn-wa-v1", method.upper(), path, timestamp, nonce, hashlib.sha256(body).hexdigest()])


def sign(secret: bytes, method: str, path: str, timestamp: str, nonce: str, body: bytes) -> str:
    return hmac.new(secret, canonical(method, path, timestamp, nonce, body).encode("utf-8"), hashlib.sha256).hexdigest()


def signed_headers(secret: bytes, method: str, path: str, body: bytes) -> dict[str, str]:
    ts = str(int(time.time() * 1000))
    nonce = secrets.token_urlsafe(18)
    return {"x-bn-timestamp": ts, "x-bn-nonce": nonce, "x-bn-signature": sign(secret, method, path, ts, nonce, body),
            "content-type": "application/json"}


__all__ = ["canonical", "sign", "signed_headers"]
