"""A thin client over the sandbox API for the scenario runner (Batch 7 lane H).

Works with a FastAPI ``TestClient`` (in-process, disposable DB) or an ``httpx.Client`` with a ``base_url``. Tokens
are held only in memory and never logged or written to a report; reports record actor ids, not tokens.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Identity:
    """A sandbox principal: ``token`` is the dev bearer token (never written anywhere)."""

    name: str
    token: str

    def __repr__(self) -> str:  # never print a token
        return f"Identity({self.name!r}, token=<redacted>)"


class ApiError(RuntimeError):
    pass


class Api:
    def __init__(self, http: Any, *, correlation_prefix: str = "b7h-scenario"):
        self.http = http  # TestClient or httpx.Client(base_url=...)
        self.prefix = correlation_prefix
        self.calls: list[dict[str, Any]] = []  # method, path, status (no headers, no bodies)

    def _headers(self, who: Identity | None, *, idem: bool) -> dict[str, str]:
        h = {"X-Correlation-ID": f"{self.prefix}-{uuid.uuid4().hex[:16]}"}
        if who is not None:
            h["Authorization"] = f"Bearer {who.token}"
        if idem:
            h["Idempotency-Key"] = f"{self.prefix}-{uuid.uuid4()}"
        return h

    def _do(self, method: str, path: str, who: Identity | None, *, json: Any = None, params: dict | None = None,
            idem: bool = False, headers: dict[str, str] | None = None) -> tuple[int, Any]:
        h = self._headers(who, idem=idem) | (headers or {})
        r = self.http.request(method, path, headers=h, json=json, params=params)
        self.calls.append({"method": method, "path": path, "status": r.status_code})
        try:
            body = r.json()
        except ValueError:
            body = {"raw": r.text[:500]}
        return r.status_code, body

    def get(self, path: str, who: Identity | None, params: dict | None = None) -> tuple[int, Any]:
        return self._do("GET", path, who, params=params)

    def post(self, path: str, who: Identity | None, json: Any = None, *, params: dict | None = None,
             idem: bool = True, headers: dict[str, str] | None = None) -> tuple[int, Any]:
        return self._do("POST", path, who, json=json, params=params, idem=idem, headers=headers)

    def all_items(self, path: str, who: Identity | None, params: dict[str, Any] | None = None,
                  max_pages: int = 50) -> list[Any]:
        """Every item of a paged list endpoint (limit 100 + next_cursor). Batch 9 integration: a long-lived sandbox
        holds more than one page, so first-page lookups missed the run's own approval/receipt."""
        out: list[Any] = []
        cursor: str | None = None
        for _ in range(max_pages):
            q: dict[str, Any] = {**(params or {}), "limit": 100}
            if cursor:
                q["cursor"] = cursor
            code, body = self.get(path, who, q)
            page = self.ok(code, body, 200)
            out += page.get("items") or []
            cursor = page.get("next_cursor")
            if not cursor:
                break
        return out

    def ok(self, status: int, body: Any, *expected: int) -> Any:
        if status not in expected:
            code = body.get("error_code") if isinstance(body, dict) else None
            raise ApiError(f"HTTP {status} (expected {expected}) {code or ''}: "
                           f"{(body.get('message') if isinstance(body, dict) else body)}")
        return body
