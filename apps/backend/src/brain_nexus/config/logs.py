"""Structured JSON logs for the backend (Mission 38 lane H, sandbox, pre-T00). Standard library only.

One JSON object per line on stderr::

    {"ts": "2026-12-22T07:00:00.123Z", "level": "INFO", "logger": "brain_nexus.access", "msg": "request",
     "env": "development", "service": "backend", "correlation_id": "...", "tenant_id": "...", "brand_id": "...",
     "event": "http_request", "method": "GET", "path": "/sandbox/v1/...", "status": 200, "duration_ms": 12.3}

Never a secret (defence in depth; callers must still not log secrets):

* every message, exception text and string field passes ``core.redaction.redact`` (key=value secrets, bearer tokens,
  PEM keys, provider key prefixes, JWTs, URL credentials, long mixed-case tokens);
* the exact values of this process's own secrets (environment names that look like passwords, keys, tokens or
  secrets, and the dev-token map's tokens) are replaced wherever they appear, which also covers hex keys that look
  like digests;
* fields whose *name* looks secret (password, token, secret, authorization, cookie, api_key, ...) are dropped to
  ``[REDACTED]``; only allow-listed context fields are emitted;
* the access log records the path without its query string (OIDC codes, signed URLs); uvicorn's own access log is
  switched off while JSON logging is active.

Request context: ``begin_request`` (correlation middleware) creates a per-request holder; ``bind`` (called where the
principal is resolved) adds ``tenant_id`` / ``brand_id``. The holder is a mutable dict in a ContextVar, so values
bound inside a threadpool endpoint are visible to the middleware's access line.

Configuration: ``BN_LOG_FORMAT=json|text`` (default ``json``; ``BN_ENV=test`` installs nothing unless set),
``BN_LOG_LEVEL`` (default ``INFO``). Idempotent: only this module's own handler is replaced; other handlers (pytest's
caplog, a platform agent) are left alone.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import traceback
from collections.abc import Mapping
from contextvars import ContextVar, Token
from datetime import datetime, timezone
from typing import Any
from urllib.parse import unquote

from brain_nexus.core.redaction import REDACTED, redact

_CTX: ContextVar[dict[str, str] | None] = ContextVar("bn_log_context", default=None)
CONTEXT_FIELDS = ("correlation_id", "tenant_id", "brand_id")
# Structured fields a caller may pass with ``extra={...}``. Anything else is ignored (no accidental payload dumps).
EXTRA_FIELDS = frozenset({"event", "method", "path", "status", "duration_ms", "role", "queue", "workflow_id",
                          "task_id", "state", "component", "error_code", "retryable", "attempt", "count"})
SECRET_NAME = re.compile(r"(?i)(pass(word|wd)?|pwd|secret|token|api[_-]?key|hmac|private[_-]?key|authori[sz]ation|"
                         r"cookie|credential|session)")
# every ``*_KEY`` except a public one: token, session, signing and storage keys are hex or base64, so only their exact
# value identifies them in a message (a pattern would also hide content hashes). ``*_KEY_ID`` names are not secrets.
_SECRET_ENV = re.compile(r"(?i)(PASSWORD|PASSWD|SECRET|TOKEN|(?<!PUBLIC)_KEY|CREDENTIALS?)$")
_URL_PASSWORD = re.compile(r"^[a-z][a-z0-9+.-]*://[^/?#\s]*?:([^/?#\s]+)@", re.IGNORECASE)
_MIN_SECRET_LEN = 8
_HANDLER_FLAG = "_bn_structured"
_QUIET_PATHS = frozenset({"/healthz", "/livez", "/readyz"})


# ---- request context -----------------------------------------------------------------------------------------
def begin_request(correlation_id: str) -> Token:
    return _CTX.set({"correlation_id": correlation_id})


def end_request(token: Token) -> None:
    _CTX.reset(token)


def bind(**fields: str | None) -> None:
    """Add context fields (tenant_id, brand_id) to the current request's log context. Unknown names are ignored."""
    ctx = _CTX.get()
    if ctx is None:
        return
    for k, v in fields.items():
        if k in CONTEXT_FIELDS and isinstance(v, str) and v:
            ctx[k] = v[:128]


def context() -> dict[str, str]:
    return dict(_CTX.get() or {})


# ---- secret values known to this process ----------------------------------------------------------------------
def secret_values(environ: Mapping[str, str]) -> frozenset[str]:
    out: set[str] = set()
    for k, v in environ.items():
        if v and len(v) >= _MIN_SECRET_LEN and _SECRET_ENV.search(k):
            out.add(v)
        m = _URL_PASSWORD.match(v or "")  # CLOUDINARY_URL, DATABASE_URL ...: the password inside the URL
        if m and len(m.group(1)) >= _MIN_SECRET_LEN:
            out.update({m.group(1), unquote(m.group(1))})
    raw = environ.get("BN_PROTO_DEV_TOKENS") or ""
    if raw:
        try:
            tokens = json.loads(raw)
        except ValueError:
            tokens = {}
        if isinstance(tokens, dict):
            out.update(t for t in tokens if isinstance(t, str) and len(t) >= _MIN_SECRET_LEN)
    return frozenset(out)


class JsonFormatter(logging.Formatter):
    def __init__(self, *, env: str = "", service: str = "backend", secrets: frozenset[str] = frozenset()):
        super().__init__()
        self.env, self.service = env, service
        # Longest first, so a secret that contains another is replaced whole.
        self._secrets = tuple(sorted(secrets, key=len, reverse=True))

    def hide(self, value: str) -> None:
        """A secret this process learned after its start (a provider key set on the page, PROPOSED ADR-0085)."""
        if len(value) >= _MIN_SECRET_LEN and value not in self._secrets:
            self._secrets = tuple(sorted({*self._secrets, value}, key=len, reverse=True))

    def scrub(self, text: str) -> str:
        for s in self._secrets:
            if s in text:
                text = text.replace(s, REDACTED)
        return redact(text)

    def _value(self, name: str, v: Any) -> Any:
        if SECRET_NAME.search(name):
            return REDACTED
        if isinstance(v, bool) or v is None or isinstance(v, (int, float)):
            return v
        return self.scrub(str(v))[:2000]

    def format(self, record: logging.LogRecord) -> str:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001 - a broken format string must not break logging
            msg = str(record.msg)
        out: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname, "logger": record.name, "msg": self.scrub(msg)[:4000],
            "env": self.env, "service": self.service,
        }
        out.update({k: self.scrub(v) for k, v in context().items()})
        for k in EXTRA_FIELDS:
            if k in record.__dict__:
                out[k] = self._value(k, record.__dict__[k])
        for k in CONTEXT_FIELDS:  # explicit extra= context (e.g. worker logs outside a request)
            if k in record.__dict__ and k not in out:
                out[k] = self._value(k, record.__dict__[k])
        if record.exc_info and record.exc_info[0] is not None:
            et, ev, tb = record.exc_info
            out["exc_type"] = et.__name__
            out["exc"] = self.scrub(str(ev))[:2000]
            out["stack"] = self.scrub("".join(traceback.format_tb(tb)))[-4000:]
        return json.dumps(out, ensure_ascii=False, separators=(",", ":"), default=str)


def hide_secret(value: str) -> None:
    for h in logging.getLogger().handlers:
        if isinstance(h.formatter, JsonFormatter):
            h.formatter.hide(value)


def configure_logging(environ: Mapping[str, str] | None = None, *, stream: Any = None,
                      env_name: str | None = None, service: str = "backend") -> logging.Handler | None:
    """Install (or refresh) the JSON handler on the root logger. Returns it, or None when not installed."""
    env = os.environ if environ is None else environ
    from brain_nexus.config.environment import canonical_env

    env_c = canonical_env(env_name if env_name is not None else env.get("BN_ENV"))
    fmt = (env.get("BN_LOG_FORMAT") or "").strip().lower()
    if fmt not in {"", "json", "text"}:
        from brain_nexus.config.environment import ConfigError

        raise ConfigError("BN_LOG_FORMAT must be json or text")
    if fmt == "text" or (fmt == "" and env_c == "test"):
        return None
    level_name = (env.get("BN_LOG_LEVEL") or "INFO").strip().upper()
    level = logging.getLevelName(level_name)
    if not isinstance(level, int):
        from brain_nexus.config.environment import ConfigError

        raise ConfigError("BN_LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL")
    handler = logging.StreamHandler(stream or sys.stderr)
    setattr(handler, _HANDLER_FLAG, True)
    handler.setFormatter(JsonFormatter(env=env_c, service=service, secrets=secret_values(env)))
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, _HANDLER_FLAG, False):
            root.removeHandler(h)
    root.addHandler(handler)
    root.setLevel(level)
    # uvicorn installs its own text handlers before the app factory runs: route its server log through JSON and
    # switch its access log off (ours, without query strings, replaces it).
    for name in ("uvicorn", "uvicorn.error"):
        lg = logging.getLogger(name)
        lg.handlers = [h for h in lg.handlers if getattr(h, _HANDLER_FLAG, False)]
        lg.propagate = True
    access = logging.getLogger("uvicorn.access")
    access.handlers, access.propagate, access.disabled = [], False, True
    return handler


ACCESS_LOG = logging.getLogger("brain_nexus.access")


def log_request(method: str, path: str, status: int, duration_ms: float) -> None:
    level = logging.DEBUG if path in _QUIET_PATHS else (logging.WARNING if status >= 500 else logging.INFO)
    ACCESS_LOG.log(level, "request", extra={"event": "http_request", "method": method, "path": path.split("?", 1)[0],
                                            "status": status, "duration_ms": round(duration_ms, 1)})


__all__ = ["begin_request", "end_request", "bind", "context", "secret_values", "hide_secret", "JsonFormatter", "configure_logging",
           "log_request"]


def _main(argv: list[str] | None = None) -> int:  # pragma: no cover - manual check helper
    configure_logging()
    logging.getLogger("brain_nexus.logs").info("structured logging check", extra={"event": "log_check"})
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(_main())
