"""Mission 41 lane H: owner toggles, the enforcement read (RC4 QA501-Q03-03, task T15; sandbox, pre-T00).

An owner toggle is the REQUESTED state of one governed scope, recorded append-only in ``owner_toggle_events``
(migration ``0045_rc4_governance``). This module is the one deterministic read every gate uses; it imports nothing
but SQLAlchemy so the gates (provider gateway, publish gate, automation store, Cloudinary governor) can call it
without an import cycle. The write side, the cancellation of queued work and the four-state status live in
``core.owner_toggle_service``.

Scopes (``scope_kind`` / ``scope_key``; ``brand_id`` NULL = the whole client, else that brand only):
``all``/``*`` (every kind), ``provider``/<provider id>, ``platform``/<platform>, ``automation``/<automation id>, and
``provider``/``platform``/``automation`` with ``*`` (every one of that kind).

Semantics (deterministic, fail closed):
* the requested state of a scope is the newest event of that exact scope (none = not recorded);
* a request is refused when ANY applicable scope's newest event is OFF: the client, the request's brand, the kind
  for the client or the brand, the exact key for the client or the brand. An ON never overrides an OFF of a broader
  scope, and an ON never makes anything live: live still needs every approval / GO record and the env flags.
* A toggle carries no cap and cannot raise one.

Concurrency: the toggle write takes an exclusive transaction advisory lock per client; a gate that must not race an
OFF (the provider gateway's attempt start, the publish gate) takes the shared lock in the same transaction as its own
start marker. So an OFF either commits first (the gate sees it and refuses) or sees the work already started (it is
in flight and refused at its next gate). Never take the shared lock in a transaction nested inside another one that
already holds it (a waiting OFF would queue between them).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

OFF_CODE = "OWNER_TOGGLE_OFF"
KINDS = ("all", "provider", "platform", "automation")
_LOCK = "owner-toggle:"
_APPLICABLE = (
    "SELECT DISTINCT ON (coalesce(brand_id, ''), scope_kind, scope_key) event_id, brand_id, scope_kind, scope_key,"
    " requested, reason, actor_id, created_at, seq FROM owner_toggle_events WHERE tenant_id = :t"
    " AND (brand_id IS NULL OR brand_id = :b)"
    " AND ((scope_kind = 'all' AND scope_key = '*') OR (scope_kind = :k AND scope_key IN (:key, '*')))"
    " ORDER BY coalesce(brand_id, ''), scope_kind, scope_key, seq DESC")


def _utc(v: Any) -> Any:
    """RFC 3339 UTC with milliseconds (the wire format), without importing the contracts module."""
    if isinstance(v, datetime):
        v = v.astimezone(timezone.utc)
        return v.strftime("%Y-%m-%dT%H:%M:%S.") + f"{v.microsecond // 1000:03d}Z"
    return v


def lock_shared(conn: Any, tenant_id: str) -> None:
    """Shared side of the per-client toggle lock (gates). Released when the transaction ends."""
    conn.execute(text("SELECT pg_advisory_xact_lock_shared(hashtext(:k))"), {"k": _LOCK + tenant_id})


def lock_exclusive(conn: Any, tenant_id: str) -> None:
    """Exclusive side (the toggle write): waits for every gate transaction holding the shared side to end."""
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": _LOCK + tenant_id})


def scope_label(brand_id: str | None, kind: str, key: str) -> str:
    where = f"brand {brand_id}" if brand_id else "client"
    return where if kind == "all" else f"{where} {kind} {key}"


def off_ref(conn: Any, tenant_id: str, brand_id: str | None, kind: str, key: str, *,
            lock: bool = False) -> dict[str, Any] | None:
    """The OFF toggle that applies to work of ``kind``/``key`` for (tenant, brand), or None.

    ``brand_id`` None = a client-level request (only client-wide toggles apply). ``kind`` ``all`` checks the client
    and brand toggles only. The broadest OFF is returned (client before brand, ``all`` before a kind)."""
    if kind not in KINDS:
        raise ValueError(f"unknown toggle kind {kind!r}")
    if lock:
        lock_shared(conn, tenant_id)
    rows = conn.execute(text(_APPLICABLE), {"t": tenant_id, "b": brand_id, "k": kind,
                                            "key": "*" if kind == "all" else key}).mappings().all()
    offs = [r for r in rows if r["requested"] == "OFF"]
    if not offs:
        return None
    offs.sort(key=lambda r: (r["brand_id"] is not None, r["scope_kind"] != "all", r["scope_key"] != "*", r["seq"]))
    r = offs[0]
    return {"code": OFF_CODE, "event_id": str(r["event_id"]), "brand_id": r["brand_id"],
            "scope_kind": r["scope_kind"], "scope_key": r["scope_key"],
            "scope": scope_label(r["brand_id"], r["scope_kind"], r["scope_key"]),
            "actor_id": r["actor_id"], "reason": r["reason"],
            "recorded_at": _utc(r["created_at"])}


def refusal(ref: dict[str, Any]) -> str:
    return f"an owner switched {ref['scope']} OFF (toggle {ref['event_id']}): new work is refused"


__all__ = ["KINDS", "OFF_CODE", "lock_exclusive", "lock_shared", "off_ref", "refusal", "scope_label"]
