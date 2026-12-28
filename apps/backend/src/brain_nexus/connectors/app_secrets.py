"""The platform's own app at Google and Meta and its account at Cloudinary: the functions that read them (PROPOSED ADR-0085; beyond RC4, pre-T00).

``value(name, fallback)`` is asked at the moment of use and its answer is never kept: what a Super Admin enters on the page Providers counts
without a restart, and what they withdraw is gone at once. Each program with a half of its own opens what is sealed for it: the web backend (it
connects an account and stores finished media), the publisher worker (it renews the access and posts) and the generation worker (it stores
finished media). In every other program only the settings file is read.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from typing import Any

from sqlalchemy import text

from brain_nexus.connectors import keybox
from brain_nexus.core import provider_keys as pk

_LOG = logging.getLogger(__name__)


def open_box(secret: bytes | None, sealed: Mapping[str, Any], *, settings: Any, receiver: str, provider: str, version: int) -> dict[str, str] | None:
    """``None``: this program has no half, or it is not the one it was sealed for."""
    from brain_nexus.config.logs import hide_secret

    if secret is None or receiver not in sealed:
        return None
    try:
        got = keybox.unseal(secret, bytes.fromhex(sealed[receiver]["box"]), where=keybox.installation(settings), receiver=receiver, provider=provider, version=version)
    except keybox.KeyboxError:
        _LOG.warning("what is stored for a provider cannot be opened here", extra={"event": "provider_key", "component": provider, "error_code": "KEY_NOT_READABLE"})
        return None
    for v in got.values():
        hide_secret(v)
    return got


class AppSecrets:
    def __init__(self, db: Any, settings: Any, receiver: str, environ: Mapping[str, str]):
        self.db, self.settings, self.receiver = db, settings, receiver
        self._secret = keybox.secret_half(environ, receiver)
        self._opened: dict[str, tuple[int, dict[str, str] | None]] = {}
        self._lock = threading.Lock()

    def current(self, provider: str) -> dict[str, str] | None:
        """What was entered on the page and counts now; ``{}``: withdrawn or not to be opened; ``None``: the settings file counts."""
        from brain_nexus.core.clients import operator_tenant

        with self.db.scoped(operator_tenant()) as conn:
            s = pk.standing(provider, pk.read(conn))
            if s.source == "file":
                return None
            if s.use is None:
                return {}
            with self._lock:
                have = self._opened.get(provider)
            if have is None or have[0] != s.use["seq"]:
                sealed = conn.execute(text("SELECT sealed FROM provider_credentials WHERE seq = :s"), {"s": s.use["seq"]}).scalar_one()
                have = (s.use["seq"], open_box(self._secret, sealed, settings=self.settings, receiver=self.receiver, provider=provider, version=s.use["version"]))
                with self._lock:
                    self._opened[provider] = have
        return have[1] or {}


_READER: AppSecrets | None = None


def install(reader: AppSecrets | None) -> None:
    """``create_app`` and ``worker_main`` of the publisher and the generation role (and a test) do this."""
    global _READER
    _READER = reader


def value(name: str, fallback: Callable[[], str | None] | None = None) -> str | None:
    if _READER is not None and name in pk.APP_FIELDS and (got := _READER.current(pk.APP_FIELDS[name])) is not None:
        return got.get(name)
    return (fallback() if fallback is not None else None) or None


def values(provider: str, names: tuple[str, ...], env: Mapping[str, str]) -> dict[str, str]:
    """All of ``names`` in one look: from the page, or all of them from the settings file, never mixed. Withdrawn: all empty."""
    got = _READER.current(provider) if _READER is not None else None
    return {n: ((env if got is None else got).get(n) or "").strip() for n in names}


__all__ = ["AppSecrets", "install", "open_box", "value", "values"]
