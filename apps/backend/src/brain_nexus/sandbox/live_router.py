"""``GET /sandbox/v1/live``: an open page hears that something changed (Mission 45; server-sent events; sandbox, pre-T00).

An event names only the kind of record and its brand, never a content: the page then reads its list again, where the usual rules
decide what it gets. Every look signs in again like a request of its own, so a withdrawn grant, an ended access, a sign-out or a
suspended client counts from the next look of an open stream (``EVERY_S``), and the database hides the rows of every other brand and
client from the look itself. An open stream does not count as activity of the person: the sign-in still ends when nobody works.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import threading
import time
from collections import Counter
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Header
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from brain_nexus.sandbox.auth_router import not_as_activity
from brain_nexus.sandbox.service import SandboxError

LOG = logging.getLogger(__name__)
EVERY_S, KEEP_S, LIFE_S = 4.0, 15.0, 600.0  # one look; a sign of life; then the page connects again
PER_PERSON, PER_CLIENT, IN_ALL = 6, 30, 100  # one client's open pages never take the places of another
# what counts as a change: another number of records in a state, or a newer time. Counting only what the database shows this person.
LOOKS = {
    "runs": "SELECT brand_id, status, count(*), max(greatest(created_at, started_at, finished_at)) FROM automation_runs WHERE tenant_id=:t GROUP BY 1, 2",
    "content": "SELECT brand_id, status, count(*), max(updated_at) FROM brain_executions WHERE tenant_id=:t GROUP BY 1, 2",
    "approvals": "SELECT brand_id, decision, count(*), max(created_at) FROM approvals WHERE tenant_id=:t AND brand_id IS NOT NULL GROUP BY 1, 2",
    "publications": "SELECT brand_id, state, count(*), max(updated_at) FROM publication_jobs WHERE tenant_id=:t GROUP BY 1, 2",
}
Seen = dict[tuple[str, str], tuple]  # (kind, brand) -> its states


def look(svc: Any, authorization: str | None, tenant: str | None = None) -> tuple[Any, Seen]:
    """One reading, signed in anew. ``tenant``: the client the stream was opened for; a person who changed to another one is refused."""
    with not_as_activity():
        p = svc.principal(authorization, client_ok=True)
    if tenant is not None and p.scope.tenant_id != tenant:
        raise SandboxError(403, "SCOPE_DENIED", "this stream belongs to another client")
    seen: dict[tuple[str, str], list] = {}
    with svc.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
        for kind, sql in LOOKS.items():
            for brand, *state in conn.execute(text(sql), {"t": p.scope.tenant_id}):
                if p.scope.brand_id in (None, brand):
                    seen.setdefault((kind, brand), []).append(tuple(state))
    return p, {k: tuple(sorted(v, key=str)) for k, v in seen.items()}


def changes(before: Seen, now: Seen) -> list[dict[str, str]]:
    """What is new for this person. A brand that is not shown any more is not named."""
    return [{"kind": k, "brand_id": b} for (k, b), v in sorted(now.items()) if before.get((k, b)) != v]


class Places:
    """How many streams are open in this process."""

    def __init__(self) -> None:
        self._lock, self._open = threading.Lock(), {}

    def take(self, tenant: str, actor: str) -> object:
        now, place = time.monotonic(), object()
        with self._lock:
            # a page that went away before its stream began gives nothing back: its place ends with the longest life of a stream
            self._open = {k: v for k, v in self._open.items() if v[2] > now}
            n = Counter(x for t, a, _ in self._open.values() for x in ((t,), (t, a)))
            if len(self._open) >= IN_ALL or n[(tenant,)] >= PER_CLIENT or n[(tenant, actor)] >= PER_PERSON:
                raise SandboxError(429, "TOO_MANY_STREAMS", "Too many pages are open. This page still updates, only less often.")
            self._open[place] = (tenant, actor, now + LIFE_S + 60)
        return place

    def give_back(self, place: object) -> None:
        with self._lock:
            self._open.pop(place, None)

    def count(self) -> int:
        with self._lock:
            return len(self._open)


def event(name: str, data: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


def build_live_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1", tags=["live"])
    places = Places()
    r.places = places  # type: ignore[attr-defined]  # for the tests

    @r.get("/live", response_class=StreamingResponse, responses={200: {"content": {"text/event-stream": {}}, "description": "what changed, until the page closes"}})
    def live(authorization: str | None = Header(default=None)) -> StreamingResponse:
        request = contextvars.copy_context()  # the sign-in of this request and the brand it names, for every later look
        p, first = request.copy().run(look, svc, authorization)
        tenant = p.scope.tenant_id
        place = places.take(tenant, p.actor_id)

        async def stream() -> AsyncIterator[str]:
            before, start, said = first, time.monotonic(), time.monotonic()
            try:
                yield f"retry: 10000\n{event('ready', {})}"
                while time.monotonic() - start < LIFE_S:
                    await asyncio.sleep(EVERY_S)
                    try:
                        _, now = await run_in_threadpool(request.copy().run, look, svc, authorization, tenant)
                    except SandboxError as e:  # signed out, withdrawn or ended: nothing more is sent
                        yield event("closed", {"code": e.error_code})
                        return
                    except Exception as e:  # noqa: BLE001 - the page connects again by itself and reads on its own meanwhile
                        LOG.warning("a live stream could not look", extra={"event": "live_look_failed", "code": type(e).__name__})
                        return
                    for c in changes(before, now):
                        yield event("changed", c)
                        said = time.monotonic()
                    before = now
                    if time.monotonic() - said >= KEEP_S:
                        yield ": here\n\n"
                        said = time.monotonic()
            finally:
                places.give_back(place)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})

    return r


__all__ = ["build_live_router", "changes", "look"]
