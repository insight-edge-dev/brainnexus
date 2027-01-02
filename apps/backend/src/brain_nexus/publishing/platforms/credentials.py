"""Credential REFERENCE handling for platform connectors (Final mission fm-5-connectors; sandbox, pre-T00).

Only vault reference *names* are ever stored or returned (``vault://<path>``); a value that looks like a credential
is refused before it reaches the database or a log. Resolution goes through a ``CredentialResolver``; the only
resolver shipped is ``NoVaultResolver``, which resolves nothing, so every real use fails closed with
``CREDENTIAL_MISSING``.
"""

from __future__ import annotations

import re
from typing import Literal, Protocol

VAULT_REF = re.compile(r"^vault://[a-z0-9][a-z0-9_./-]{2,199}$")
# Shapes that are credentials, not reference names (never stored; the value is not echoed in the error).
_SECRET_SHAPES = (
    re.compile(r"ya29\.", re.I), re.compile(r"^1//"), re.compile(r"\bEAA[A-Za-z0-9]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{10,}"), re.compile(r"GOCSPX-"), re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"-----BEGIN"), re.compile(r"[A-Za-z0-9+/=_-]{40,}"),
)
CredentialKind = Literal["oauth_client_id", "oauth_client_secret", "refresh_token", "channel_admin_account"]  # Telegram and Facebook keep no names of references here: their keys stand in the vault (``channel_store``)
REQUIRED: dict[str, tuple[CredentialKind, ...]] = {
    "youtube": ("oauth_client_id", "oauth_client_secret", "refresh_token"),
    "whatsapp": ("channel_admin_account",),
}


class CredentialRefError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def validate_ref(ref: str) -> str:
    """Return the reference unchanged, or raise. The offending value is never included in the message."""
    if not isinstance(ref, str) or any(rx.search(ref) for rx in _SECRET_SHAPES) and not VAULT_REF.match(ref):
        raise CredentialRefError("SECRET_VALUE_REFUSED",
                                 "a credential value was supplied; store only a vault reference name (vault://...)")
    if not VAULT_REF.match(ref):
        raise CredentialRefError("INVALID_CREDENTIAL_REF", "a credential reference is vault://<lowercase path>")
    if any(rx.search(ref.removeprefix("vault://")) for rx in _SECRET_SHAPES[:-1]):
        raise CredentialRefError("SECRET_VALUE_REFUSED", "a credential value was supplied inside a reference name")
    return ref


def validate_refs(platform: str, refs: dict[str, str]) -> dict[str, str]:
    allowed = set(REQUIRED.get(platform, ()))
    extra = set(refs) - allowed
    if extra:
        raise CredentialRefError("UNKNOWN_CREDENTIAL_KIND", f"unknown credential kind(s) {sorted(extra)} for {platform}")
    return {k: validate_ref(v) for k, v in sorted(refs.items())}


class CredentialResolver(Protocol):
    name: str

    def resolve(self, ref: str) -> str | None: ...


class NoVaultResolver:
    """The default: no vault is connected in the sandbox; nothing resolves (fail closed)."""

    name = "none"

    def resolve(self, ref: str) -> str | None:
        return None


def ref_status(platform: str, refs: dict[str, str], resolver: CredentialResolver) -> list[dict[str, str]]:
    """Per required kind: NOT_CONFIGURED (no reference) | UNRESOLVED (reference, value absent) | RESOLVABLE.
    The resolved value is discarded immediately and never returned."""
    out = []
    for kind in REQUIRED.get(platform, ()):
        ref = refs.get(kind)
        if ref is None:
            st = "NOT_CONFIGURED"
        else:
            st = "RESOLVABLE" if resolver.resolve(ref) is not None else "UNRESOLVED"
        out.append({"kind": kind, "ref": ref or "", "status": st})
    return out


def require_credentials(platform: str, refs: dict[str, str], resolver: CredentialResolver) -> None:
    missing = [s["kind"] for s in ref_status(platform, refs, resolver) if s["status"] != "RESOLVABLE"]
    if missing:
        raise CredentialRefError("CREDENTIAL_MISSING", f"credential(s) not available: {missing}")


__all__ = ["validate_ref", "validate_refs", "CredentialRefError", "CredentialResolver", "NoVaultResolver",
           "ref_status", "require_credentials", "REQUIRED"]
