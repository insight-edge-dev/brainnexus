"""The provider keys inside the generation worker (PROPOSED ADR-0085; beyond RC4, pre-T00). No other program opens a stored key.

At its start the worker has the keys of its settings file. The ring puts the key that counts (``core.provider_keys.standing``) under the
name the adapters read, takes a withdrawn one away, and puts the file's key back when a person chooses it. It looks before every real
order and every few seconds; when the database does not answer, nothing changes and no order could be made either.

A version that cannot be opened (another installation, a new key box) closes the provider: the file is never used in its place silently.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Mapping, MutableMapping
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.connectors import key_check, keybox
from brain_nexus.connectors.app_secrets import open_box
from brain_nexus.core import provider_keys as pk

_LOG = logging.getLogger(__name__)
LOOK_S = 5.0
AGAIN_AFTER = timedelta(minutes=10)  # a waiting key whose provider did not answer
ACTOR = "system-provider-keys"
CLOSED, SAYS = "PROVIDER_KEY_WITHDRAWN", "the key of this provider was withdrawn; set a new one on the page Providers"
NOT_READABLE = "KEY_NOT_READABLE"


class KeyRing:
    """``check``: how a key is checked; ``None``: the real free question, which an AI or test session never sends."""

    def __init__(self, db: Any, settings: Any, environ: MutableMapping[str, str], *, check: Callable[..., key_check.Checked] | None = None):
        from brain_nexus.media.account_reading import config

        self.db, self.settings, self.environ, self._check = db, settings, environ, check
        self._secret = keybox.secret_half(environ, "generation")
        cfg = config(environ)
        part = cfg.get("providers") or {}
        self.names = {p: (part.get(p) or {}).get("api_key_env") or n for p, n in pk.ENV_NAME.items()}
        self.needed = {p: sorted({r["model_id"] for r in cfg.get("rates") or [] if r.get("provider_id") == p and isinstance(r.get("model_id"), str)}) for p in self.names}
        self._file = {p: environ.get(n) or "" for p, n in self.names.items()}
        self._lock = threading.RLock()
        self._now: dict[str, tuple[str, int | None]] = {p: ("file", None) for p in self.names}  # what the environment holds
        self._opened: dict[int, str | None] = {}  # version record -> key; None: cannot be opened

    # ---- what the adapters read ------------------------------------------------------------------------------------------------
    def mark(self, provider: str) -> tuple[str, int | None] | None:
        """Changes when another key counts: an adapter made with the one before is then made again."""
        return self._now.get(provider)

    def closed(self, provider: str) -> bool:
        return self._now.get(provider, ("file", None))[0] == "closed"

    def refresh(self) -> pk.Records:
        from brain_nexus.core.clients import operator_tenant

        with self._lock:
            with self.db.scoped(operator_tenant()) as conn:
                rec = pk.read(conn)
                for p in self.names:
                    s = pk.standing(p, rec)
                    key = self._open(conn, p, s.use) if s.use else None
                    self._put(p, "closed" if s.source == "page" and key is None else s.source, s.use["seq"] if s.use else None, key)
        return rec

    def _put(self, p: str, source: str, seq: int | None, key: str | None) -> None:
        from brain_nexus.config.logs import hide_secret

        if self._now[p] == (source, seq):
            return
        value = {"page": key, "file": self._file[p]}.get(source) or ""
        if value:
            hide_secret(value)
            self.environ[self.names[p]] = value
        else:
            self.environ.pop(self.names[p], None)
        self._now[p] = (source, seq)
        _LOG.info("another provider key counts now", extra={"event": "provider_key", "component": p, "state": source})

    def _open(self, conn: Any, provider: str, v: Mapping[str, Any]) -> str | None:
        if v["seq"] not in self._opened:
            sealed = conn.execute(text("SELECT sealed FROM provider_credentials WHERE seq = :s"), {"s": v["seq"]}).scalar_one()
            got = open_box(self._secret, sealed, settings=self.settings, receiver="generation", provider=provider, version=v["version"])
            key = (got or {}).get(pk.ENV_NAME[provider])
            self._opened = {**{s: k for s, k in self._opened.items() if len(self._opened) < 20}, v["seq"]: key}
        return self._opened[v["seq"]]

    # ---- checks ----------------------------------------------------------------------------------------------------------------
    def look(self, now: datetime | None = None) -> int:
        """Say whether the file has keys, and answer what waits: a new version, or a person's question. How many were answered."""
        rec, done = self.refresh(), 0
        now = now or datetime.now(timezone.utc)
        for p, value in self._file.items():
            if p not in rec.files or rec.files[p]["ok"] != bool(value):
                self._record(p, None, "FILE", bool(value))
        for p in self.names:
            what = pk.target(p, rec)
            if what is None:
                continue
            last = rec.results.get((p, what[1]))
            new = what[1] is not None and what[1] not in rec.passed and (
                last is None or last["code"] in key_check.AGAIN and now - last["created_at"] > AGAIN_AFTER)
            shut = self.closed(p) and what[1] in rec.passed and (last is None or last["ok"])  # it passed once and cannot be opened here: say so
            if new or shut or pk.asked(p, rec) is not None:
                self._answer(p, what[1], rec)
                done += 1
        if done:
            self.refresh()
        return done

    def _answer(self, p: str, seq: int | None, rec: pk.Records) -> None:
        from brain_nexus.core.clients import operator_tenant
        from brain_nexus.core.human_session import is_agent_session

        if seq is None:
            key = self._file[p]
        else:
            with self.db.scoped(operator_tenant()) as conn:
                key = self._open(conn, p, next(v for v in rec.versions[p] if v["seq"] == seq))
        if not key:
            out = key_check.Checked(False, "NO_KEY" if seq is None else NOT_READABLE)
        elif self._check is None and is_agent_session(os.environ):
            out = key_check.Checked(False, "AGENT_OR_CI_SESSION")
        else:
            out = (self._check or key_check.check)(p, key, needed=self.needed[p])
        self._record(p, seq, "RESULT", out.ok, out.code, out.facts)

    def _record(self, p: str, seq: int | None, kind: str, ok: bool, code: str | None = None, facts: Mapping[str, Any] | None = None) -> None:
        import json

        from brain_nexus.core.clients import ClientStore, operator_tenant

        op, clients = operator_tenant(), ClientStore(self.db, self.settings)
        clients.ensure_operator()
        with self.db.scoped(op) as conn:
            conn.execute(text("INSERT INTO provider_credential_checks (tenant_id, provider_id, kind, credential_seq, ok, code, facts, actor_id)"
                              " VALUES (:t, :p, :k, :s, :o, :c, CAST(:f AS jsonb), :a)"),
                         {"t": op, "p": p, "k": kind, "s": seq, "o": ok, "c": code, "f": json.dumps(dict(facts or {})), "a": ACTOR})
            if kind == "RESULT":
                clients._audit(conn, op, ACTOR, "provider_key.checked", p, {"provider": p, "record": seq, "ok": ok, "code": code}, ok=ok)


_RING: KeyRing | None = None


def install(ring: KeyRing | None) -> None:
    """Only ``workflows.worker_main`` of the generation role (and a test) does this."""
    global _RING
    _RING = ring


def mark(provider: str) -> tuple[str, int | None] | None:
    return _RING.mark(provider) if _RING is not None else None


def gone(provider: str) -> bool:
    """Asked before every real order and before every try of it. Without a ring (every other program) nothing is managed here."""
    if _RING is None or provider not in _RING.names:
        return False
    _RING.refresh()
    return _RING.closed(provider)


def start(db: Any, settings: Any, environ: MutableMapping[str, str], stop: threading.Event, check: Any = None, look_s: float = LOOK_S) -> threading.Thread:
    """Before the worker takes work: the keys that count are in place. Then a small loop."""
    ring = KeyRing(db, settings, environ, check=check)
    ring.refresh()
    install(ring)

    def run() -> None:
        while not stop.is_set():
            try:
                ring.look()
            except Exception as e:  # noqa: BLE001 - the worker goes on; every order asks again
                _LOG.warning("the provider keys could not be looked at", extra={"event": "provider_key", "error_code": type(e).__name__})
            stop.wait(look_s)

    t = threading.Thread(target=run, name="provider-keys", daemon=True)
    t.start()
    return t


__all__ = ["CLOSED", "KeyRing", "SAYS", "gone", "install", "mark", "start"]
