"""The sealed envelope for provider keys (PROPOSED ADR-0085; beyond RC4, pre-T00). The web backend closes it, one program opens it.

HPKE (RFC 9180: X25519, HKDF-SHA256, AES-256-GCM) from the ``cryptography`` package; nothing is composed here. The public half is a
setting of the backend, the private half stands only in the secrets file of the program that needs the keys: the generation worker the
ones of the AI services, the backend itself and the publisher worker the platform apps (Google, Meta), each with a pair of its own. What an envelope is for
(installation, receiver, provider, version) is bound into it: opened for anything else, it stays closed.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping

PUBLIC_ENV = {"generation": "BN_PROVIDER_KEYBOX_PUBLIC", "web": "BN_WEB_KEYBOX_PUBLIC", "publisher": "BN_PUBLISHER_KEYBOX_PUBLIC"}
SECRET_ENV = {"generation": "BN_PROVIDER_KEYBOX_SECRET", "web": "BN_WEB_KEYBOX_SECRET", "publisher": "BN_PUBLISHER_KEYBOX_SECRET"}
_HEX = re.compile(r"^[0-9a-fA-F]{64}$")


class KeyboxError(Exception):
    """``code`` only; never a value."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _suite():
    from cryptography.hazmat.primitives.hpke import AEAD, KDF, KEM, Suite

    return Suite(KEM.X25519, KDF.HKDF_SHA256, AEAD.AES_256_GCM)


def _half(environ: Mapping[str, str], name: str) -> bytes | None:
    v = (environ.get(name) or "").strip()
    if not v:
        return None
    if not _HEX.fullmatch(v):
        raise KeyboxError("KEYBOX_INVALID")
    return bytes.fromhex(v)


def public_half(environ: Mapping[str, str], receiver: str) -> bytes | None:
    return _half(environ, PUBLIC_ENV[receiver])


def secret_half(environ: Mapping[str, str], receiver: str) -> bytes | None:
    return _half(environ, SECRET_ENV[receiver])


def public_of(secret: bytes) -> bytes:
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    return X25519PrivateKey.from_private_bytes(secret).public_key().public_bytes_raw()


def key_id(public: bytes) -> str:
    return "kb-" + hashlib.sha256(public).hexdigest()[:16]


def installation(settings) -> str:
    """This database of this server. A copy of the envelope in another installation cannot be opened there. A server that began as staging keeps
    that name after its switch to production, or every key that a Super Admin entered would be lost by the switch."""
    from brain_nexus.config.environment import PRODUCTION, installed_as
    from brain_nexus.core.clients import operator_tenant

    env, db = settings.env, settings.db.name
    if env == PRODUCTION and (first := installed_as()) != env:
        env, db = first, db.replace(PRODUCTION, first)
    return f"{env}|{db}|{operator_tenant()}"


def _purpose(where: str, receiver: str, provider: str, version: int) -> bytes:
    return json.dumps(["brain-nexus/provider-key/1", where, receiver, provider, version], separators=(",", ":")).encode()


def seal(public: bytes, values: Mapping[str, str], *, where: str, receiver: str, provider: str, version: int) -> bytes:
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey

    return _suite().encrypt(json.dumps(dict(values), separators=(",", ":")).encode(), X25519PublicKey.from_public_bytes(public),
                            info=_purpose(where, receiver, provider, version))


def unseal(secret: bytes, sealed: bytes, *, where: str, receiver: str, provider: str, version: int) -> dict[str, str]:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    try:
        got = json.loads(_suite().decrypt(bytes(sealed), X25519PrivateKey.from_private_bytes(secret), info=_purpose(where, receiver, provider, version)))
    except (InvalidTag, ValueError):
        raise KeyboxError("KEY_NOT_READABLE") from None
    if not isinstance(got, dict) or not all(isinstance(k, str) and isinstance(v, str) and v for k, v in got.items()):
        raise KeyboxError("KEY_NOT_READABLE")
    return got


__all__ = ["PUBLIC_ENV", "SECRET_ENV", "KeyboxError", "installation", "key_id", "public_half", "public_of", "seal", "secret_half", "unseal"]
