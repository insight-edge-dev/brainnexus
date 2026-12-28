"""A platform administrator opens a client's brand-scoped page, read-only (Mission 43; operator OP-13, beyond RC4).

The media, connections, analytics and cockpit routes (and the brand and channel lists they start from) read the
organization of the signed-in principal. A Super Admin belongs to the operator organization, so those pages could not
show a client. With ``?tenant_id=<client>&brand_id=<brand>`` the server now decides, for these routes only (the routers
that declare ``client_scope``):

* only a platform administrator (human, ``platform_admin``, tenant-wide in the operator organization) may name another
  organization; anyone else gets 403 SCOPE_DENIED;
* only GET and HEAD: any other method is 403 CLIENT_READ_ONLY. The principal handed to the route holds the single role
  ``platform_client_reader``, which no write, approval or publishing rule accepts;
* one named brand at a time (422 BRAND_REQUIRED without one), except where a page is about the whole client
  (``whole_client_scope``: the queue of approvals); an unknown client or brand is 404;
* every read is recorded in the operator audit chain (who, which client and brand, which path) BEFORE it is served.
  A later byte range of a file is not recorded again only while this process recorded the same person's read of the same
  file within the last hour; a range request alone never skips the record.

Row-level security is unchanged: the route opens its transactions with the client's own tenant and brand claims, exactly
as for the client's own team, so a query still sees that one client and brand and nothing else.
"""

from __future__ import annotations

import time
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Any

from fastapi import Query, Request
from sqlalchemy import text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import BRAND_REQUIRED, CLIENT_ADMIN_ROLE, ClientError, ClientStore, is_platform_admin, operator_tenant
from brain_nexus.core.contracts import Scope

READER_ROLE = "platform_client_reader"


@dataclass(frozen=True)
class Asked:
    tenant_id: str
    brand_id: str | None
    method: str
    path: str
    continuation: bool  # a later byte range of the same media playback
    whole: bool = False  # this route may read every brand of the client at once


PLAYBACK_SECONDS = 3600
_played: dict[tuple[str, str, str, str], float] = {}  # recorded reads of file bytes, by person, client, brand and path

_ASKED: ContextVar[Asked | None] = ContextVar("client_read_asked", default=None)


def _ask(request: Request, tenant_id: str | None, *, whole: bool = False) -> None:
    rng = (request.headers.get("range") or "").replace(" ", "")
    _ASKED.set(None if tenant_id is None else Asked(
        tenant_id, request.query_params.get("brand_id") or None, request.method, request.url.path,
        rng.startswith("bytes=") and not rng.startswith("bytes=0-"), whole))


async def client_scope(request: Request, tenant_id: str | None = Query(
        default=None, min_length=1, max_length=128,
        description="Platform administrators only: read this client (GET only, audited). Needs brand_id.")) -> None:
    """Router dependency. Async on purpose: it runs in the request's own context, which the route inherits."""
    _ask(request, tenant_id)


async def whole_client_scope(request: Request, tenant_id: str | None = Query(
        default=None, min_length=1, max_length=128,
        description="Platform administrators only: read this client (GET only, audited). Every brand, or the one of brand_id."),
        brand_id: str | None = Query(default=None, min_length=1, max_length=128,
                                     description="Only with tenant_id: one brand of that client.")) -> None:
    """``client_scope`` for a page about the whole client (Mission 46). The rules for the person, the method and the record are the same."""
    _ask(request, tenant_id, whole=True)


def is_reader(p: Principal) -> bool:
    return p.roles == frozenset({READER_ROLE})


def _recorded(p: Principal, asked: Asked, now: float) -> bool:
    """True when this is a later byte range of a file read that this process has already recorded."""
    return asked.continuation and now - _played.get((p.actor_id, asked.tenant_id, asked.brand_id or "", asked.path),
                                                    float("-inf")) < PLAYBACK_SECONDS


def narrow(db: Any, settings: Any, p: Principal) -> Principal:
    """The principal a route works with: ``p``, or its read-only view of the client the request names."""
    asked = _ASKED.get()
    if asked is None or asked.tenant_id == p.scope.tenant_id:
        return p
    if not is_platform_admin(p):
        raise ClientError(403, "SCOPE_DENIED", "tenant is outside the authenticated scope")
    if asked.method not in ("GET", "HEAD"):
        raise ClientError(403, "CLIENT_READ_ONLY", "a platform administrator reads client records; only the client's own "
                                                   "team changes them")
    if asked.brand_id is None and not asked.whole:
        raise ClientError(422, BRAND_REQUIRED, "brand_id is required to read a client")
    with db.scoped(asked.tenant_id, asked.brand_id) as conn:
        found = conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b" if asked.brand_id else
                                  "SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": asked.tenant_id, "b": asked.brand_id}).first()
    if found is None or asked.tenant_id == operator_tenant():
        raise ClientError(404, "NOT_FOUND", "client or brand not found")
    now = time.monotonic()
    if not _recorded(p, asked, now):
        cs = ClientStore(db, settings)
        cs.ensure_operator()
        cs._audit_platform_read(p, "platform.client_page.read", {"client": asked.tenant_id, "brand": asked.brand_id,
                                                                 "path": asked.path[:200]})
        for key in [k for k, at in _played.items() if now - at >= PLAYBACK_SECONDS]:
            _played.pop(key, None)
        _played[(p.actor_id, asked.tenant_id, asked.brand_id or "", asked.path)] = now
    return Principal(actor_id=p.actor_id, roles=frozenset({READER_ROLE}), human=p.human, user_id=p.user_id,
                     scope=Scope(tenant_id=asked.tenant_id, brand_id=asked.brand_id, property_id=None))


def is_client_owner(p: Principal) -> bool:
    """The client's own administrator (human, tenant-wide): every brand of that client is theirs, and nothing else is."""
    return p.human and p.scope.brand_id is None and CLIENT_ADMIN_ROLE in p.roles


def is_whole_client(p: Principal) -> bool:
    """A person of the client's own team who works for every brand of it (owner, manager); never a read-only client account
    and never somebody of the platform who looks at the client."""
    return p.human and p.scope.brand_id is None and not is_client(p) and not is_reader(p)


def own_brand(db: Any, p: Principal, brand_id: str | None) -> Principal:
    """``p`` working in one brand of its own organization (Mission 44): the brand-bound rules (exact tenant and brand) then
    apply unchanged. Only a person who works for the whole client is narrowed, only to an existing brand of
    that client, and the roles stay the same; everybody else comes back as they were."""
    if brand_id is None or not is_whole_client(p):
        return p
    with db.scoped(p.scope.tenant_id, brand_id) as conn:
        if conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b"),
                        {"t": p.scope.tenant_id, "b": brand_id}).first() is None:
            # one answer for another client's brand and for one nobody has
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
    return replace(p, scope=Scope(tenant_id=p.scope.tenant_id, brand_id=brand_id, property_id=None))


def for_client(db: Any, p: Principal, tenant_id: str | None, brand_id: str) -> Principal:
    """Mission 45 (PROPOSED): a platform administrator working on what the platform itself keeps for one brand, such as the
    instructions of the agents. Never for a client's own records: those stay read-only (``narrow``). The person stays named in
    every record; anybody else gets ``own_brand``, whatever tenant the request names."""
    if tenant_id in (None, p.scope.tenant_id):
        return own_brand(db, p, brand_id)
    if not is_platform_admin(p):
        raise ClientError(403, "SCOPE_DENIED", "tenant is outside the authenticated scope")
    with db.scoped(tenant_id, brand_id) as conn:
        found = conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b"), {"t": tenant_id, "b": brand_id}).first()
    if found is None or tenant_id == operator_tenant():
        raise ClientError(404, "NOT_FOUND", "client or brand not found")
    return replace(p, scope=Scope(tenant_id=tenant_id, brand_id=brand_id, property_id=None))


__all__ = ["READER_ROLE", "client_scope", "for_client", "is_client_owner", "is_reader", "is_whole_client", "narrow", "own_brand",
           "whole_client_scope"]
