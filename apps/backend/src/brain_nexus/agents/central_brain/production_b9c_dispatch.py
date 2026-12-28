"""In-process dispatch of the production run onto the existing sandbox API (Batch 9 lane 3; sandbox, pre-T00).

The Central Brain production coordinator chains EXISTING endpoints (W02/W03, calendar + W06/W08/W09/W10 generation,
memory, creative/media, approvals, W14, W16, W18). It calls them in-process through the application's own ASGI stack
**with exactly the caller's credentials** (the ``Authorization`` header, or the session ``Cookie`` + ``Origin``), so
every stage passes the same authentication, client-principal refusal, tenant/brand/property scope, role checks,
idempotency and gates as a direct API call. The coordinator holds no privilege of its own and never mints a token.

No network: the ASGI app is called directly (``asyncio.run`` in the request's worker thread); no HTTP client library
is needed at runtime. Credentials are held only in memory and never logged or written to a run record.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import json
import logging
import threading
import uuid
from typing import Any
from urllib.parse import urlencode

from brain_nexus.core.rate_limit import INTERNAL_SCOPE_KEY
from brain_nexus.scenarios.api import Api

# Mission 44: the stage whose requests are being made (set by the coordinator in the stage's own context)
STAGE: contextvars.ContextVar[str] = contextvars.ContextVar("bn_production_stage", default="-")
FORWARDED = ("authorization", "cookie", "origin")


def forwarded_headers(headers: Any) -> dict[str, str]:
    """The caller's own credential headers (only these are forwarded)."""
    return {k: headers[k] for k in FORWARDED if headers.get(k)}


class _Response:
    def __init__(self, status: int, body: bytes):
        self.status_code, self._body = status, body

    @property
    def text(self) -> str:
        return self._body.decode("utf-8", "replace")

    def json(self) -> Any:
        try:
            return json.loads(self._body or b"null")
        except json.JSONDecodeError as e:
            raise ValueError("not JSON") from e


class AsgiClient:
    """Minimal synchronous in-process ASGI caller (``request(method, path, headers=, json=, params=)``)."""

    def __init__(self, app: Any):
        self.app = app

    def request(self, method: str, path: str, *, headers: dict[str, str] | None = None, json: Any = None,
                params: dict[str, Any] | None = None) -> _Response:
        import json as _json

        body = b"" if json is None else _json.dumps(json, default=str).encode("utf-8")
        hdrs = [(k.lower().encode("latin-1"), str(v).encode("latin-1")) for k, v in (headers or {}).items()]
        hdrs.append((b"host", b"internal.brain-nexus"))
        if json is not None:
            hdrs += [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        q = urlencode({k: v for k, v in (params or {}).items() if v is not None}, doseq=True)
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
                 "method": method.upper(), "scheme": "http", "path": path, "raw_path": path.encode(),
                 "query_string": q.encode(), "root_path": "", "headers": hdrs, "client": ("127.0.0.1", 0),
                 "server": ("internal.brain-nexus", 80),
                 # Mission 40 recovery: an in-process call, never charged by the API rate limiter (an HTTP server
                 # builds its own scope, so no network client can set this key).
                 INTERNAL_SCOPE_KEY: True}
        out: dict[str, Any] = {"status": 500, "chunks": []}

        async def go() -> None:
            sent = False

            async def receive() -> dict[str, Any]:
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": body, "more_body": False}
                await asyncio.sleep(3600)  # no disconnect while the request is being served
                return {"type": "http.disconnect"}

            async def send(msg: dict[str, Any]) -> None:
                if msg["type"] == "http.response.start":
                    out["status"] = msg["status"]
                    out["started"] = True
                elif msg["type"] == "http.response.body":
                    out["chunks"].append(msg.get("body", b""))

            try:
                await self.app(scope, receive, send)
            except Exception:  # noqa: BLE001 - a server error after the 500 was sent stays a 500 response
                logging.getLogger(__name__).exception("in-process request failed: %s %s", method, path.split("?", 1)[0])  # else nobody learns why
                if not out.get("started"):
                    out["status"] = 500
                    out["chunks"] = [b'{"error_code":"INTERNAL","message":"internal error in a production stage"}']

        asyncio.run(go())
        return _Response(out["status"], b"".join(out["chunks"]))


class CallerApi(Api):
    """The scenario ``Api`` acting with the caller's forwarded credentials (``who`` identities are ignored).

    Mission 44: a request that changes something carries an idempotency key derived from the run, the pass (``attempt``),
    the stage, the request itself and how often the stage made it. A worker that takes over an interrupted pass therefore
    repeats the same keys: what was done already is answered from the record instead of being done twice."""

    def __init__(self, http: Any, forward: dict[str, str], *, run_id: str, attempt: int | None = None):
        super().__init__(http, correlation_prefix=f"prod-{run_id[:8]}")
        self._forward = dict(forward)
        self._run, self._attempt = run_id, attempt
        self._made: dict[str, int] = {}
        self._lock = threading.Lock()

    def _key(self, method: str, path: str, body: Any, params: Any) -> str:
        raw = json.dumps([self._run, self._attempt, STAGE.get(), method, path, params, body], sort_keys=True, default=str)
        sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        with self._lock:
            n = self._made[sha] = self._made.get(sha, 0) + 1
        return f"{sha[:40]}-{n}"

    def _do(self, method: str, path: str, who: Any, *, json: Any = None, params: dict | None = None, idem: bool = False,
            headers: dict[str, str] | None = None) -> tuple[int, Any]:
        if idem and self._attempt is not None:
            key = self._key(method, path, json, params)
            headers = {"X-Correlation-ID": f"{self.prefix}-{key}", "Idempotency-Key": f"{self.prefix}-{key}",
                       **(headers or {})}
        return super()._do(method, path, who, json=json, params=params, idem=idem, headers=headers)

    def _headers(self, who: Any, *, idem: bool) -> dict[str, str]:  # noqa: ARG002 - always the caller
        h = {"X-Correlation-ID": f"{self.prefix}-{uuid.uuid4().hex[:16]}", **self._forward}
        if idem:
            h["Idempotency-Key"] = f"{self.prefix}-{uuid.uuid4()}"
        return h


__all__ = ["AsgiClient", "CallerApi", "FORWARDED", "STAGE", "forwarded_headers"]
