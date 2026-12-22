"""Encrypted, tenant-scoped credential vault (migration 0032 ``platform_token_vault``; Mission 39 lane YT).

Credential material (OAuth refresh/access tokens, resumable-upload session URIs) is stored only here, addressed by a
``vault://`` reference that other tables carry. AES-256-GCM with a 96-bit random nonce; the AAD binds the tenant,
the reference and the kind, so a ciphertext copied to another row or tenant does not decrypt. The key comes from
settings (``BN_YOUTUBE_TOKEN_KEY``), never from the database. Plaintext is returned only to the in-process caller
that needs it for a single transport call; no API view, log line or audit detail ever contains it.

Revocation *destroys* the entry (ciphertext emptied, ``destroyed_at`` set); rows are never deleted.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import Connection, text

REF = re.compile(r"^vault://[a-z0-9][a-z0-9_./-]{2,199}$")
KINDS = frozenset({"refresh_token", "access_token", "upload_session"})


class VaultError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def make_ref(tenant_id: str, kind: str, object_id: str) -> str:
    t = re.sub(r"[^a-z0-9_.-]", "-", tenant_id.lower())[:60]
    ref = f"vault://bn/{t}/youtube/{kind.replace('_', '-')}/{object_id.lower()}"
    if not REF.match(ref):
        raise VaultError("VAULT_REF_INVALID", "could not build a valid vault reference")
    return ref


@dataclass(frozen=True)
class TokenVault:
    key: bytes
    key_id: str

    def _aad(self, tenant_id: str, ref: str, kind: str) -> bytes:
        return f"bn-vault-v1\x1f{tenant_id}\x1f{ref}\x1f{kind}".encode()

    def put(self, conn: Connection, *, tenant_id: str, brand_id: str, ref: str, kind: str, secret: str,
            expires_at: datetime | None = None) -> str:
        if kind not in KINDS or not REF.match(ref):
            raise VaultError("VAULT_REF_INVALID", "unknown kind or invalid reference")
        nonce = os.urandom(12)
        ct = AESGCM(self.key).encrypt(nonce, secret.encode("utf-8"), self._aad(tenant_id, ref, kind))
        conn.execute(text(
            "INSERT INTO platform_token_vault (ref, tenant_id, brand_id, kind, ciphertext, nonce, key_id, expires_at)"
            " VALUES (:r, :t, :b, :k, :c, :n, :kid, :e) ON CONFLICT (ref) DO UPDATE SET ciphertext=EXCLUDED.ciphertext,"
            " nonce=EXCLUDED.nonce, key_id=EXCLUDED.key_id, expires_at=EXCLUDED.expires_at,"
            " version=platform_token_vault.version+1, destroyed_at=NULL, updated_at=now()"),
            {"r": ref, "t": tenant_id, "b": brand_id, "k": kind, "c": ct, "n": nonce, "kid": self.key_id,
             "e": expires_at})
        return ref

    def get(self, conn: Connection, *, tenant_id: str, ref: str) -> tuple[str, datetime | None]:
        row = conn.execute(text("SELECT kind, ciphertext, nonce, expires_at, destroyed_at FROM platform_token_vault"
                                " WHERE ref=:r AND tenant_id=:t"), {"r": ref, "t": tenant_id}).first()
        if row is None or row[4] is not None:
            raise VaultError("CREDENTIAL_MISSING", "credential reference does not resolve (absent or destroyed)")
        try:
            pt = AESGCM(self.key).decrypt(bytes(row[2]), bytes(row[1]), self._aad(tenant_id, ref, row[0]))
        except Exception:  # noqa: BLE001 - wrong key / tampered row: never say more
            raise VaultError("CREDENTIAL_UNDECRYPTABLE", "credential could not be decrypted (key mismatch)") from None
        return pt.decode("utf-8"), row[3]

    @staticmethod
    def destroy(conn: Connection, *, tenant_id: str, ref: str | None) -> bool:
        if not ref:
            return False
        return conn.execute(text(
            "UPDATE platform_token_vault SET ciphertext='\\x'::bytea, destroyed_at=now(), version=version+1,"
            " updated_at=now() WHERE ref=:r AND tenant_id=:t AND destroyed_at IS NULL"),
            {"r": ref, "t": tenant_id}).rowcount == 1


__all__ = ["TokenVault", "VaultError", "make_ref", "KINDS"]
