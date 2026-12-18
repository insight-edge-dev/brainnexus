"""Append-only audit log with a per-tenant HMAC-SHA256 hash chain (PROTOTYPE).

ADR-0018 (PROPOSED) keeps the reference HMAC scheme for internal evidence integrity.
The dev key comes from ``BN_PROTO_AUDIT_HMAC_KEY`` (>= 32 bytes, hex); without a key,
writes fail closed. The DB additionally blocks UPDATE/DELETE/TRUNCATE by trigger and the
app role has no UPDATE/DELETE grant.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.contracts import SCHEMA_VERSION, EventStatus, K01Envelope, Provenance, utc_now_ms

GENESIS = "0" * 64


class AuditUnavailable(RuntimeError):
    pass


def canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False).encode()


def record_hash(key: bytes, *, tenant_id: str, chain_index: int, prev_hash: str, event: dict, key_id: str) -> str:
    body = {"tenant_id": tenant_id, "chain_index": chain_index, "prev_hash": prev_hash, "event": event, "key_id": key_id}
    return hmac.new(key, canonical_json(body), hashlib.sha256).hexdigest()


def audit_envelope(
    *,
    tenant_id: str,
    brand_id: str | None,
    property_id: str | None,
    actor_id: str,
    event_type: str,
    task_id: str,
    correlation_id: str,
    idempotency_key: str,
    payload_ref: str,
    status: EventStatus = EventStatus.accepted,
) -> K01Envelope:
    now = utc_now_ms()
    return K01Envelope(
        event_id=uuid.uuid4(),
        event_type=event_type,
        schema_version=SCHEMA_VERSION,
        tenant_id=tenant_id,
        brand_id=brand_id,
        niche_id=None,
        property_id=property_id,
        task_id=task_id,
        correlation_id=correlation_id,
        causation_id=None,
        actor_id=actor_id,
        occurred_at=now,
        received_at=now,
        idempotency_key=idempotency_key,
        payload_ref=payload_ref,
        provenance=Provenance(source_id="brain_nexus.proto", permission_ref="proto:dev"),
        status=status,
        trace_id=correlation_id,
    )


def append(conn: Connection, key: bytes | None, key_id: str, envelope: K01Envelope, detail: dict | None = None) -> int:
    if not key:
        raise AuditUnavailable("audit HMAC key not configured; refusing side effect")
    tenant_id = envelope.tenant_id
    event = {"envelope": envelope.model_dump(mode="json"), "detail": detail or {}}
    # Serialize appends per tenant chain inside this transaction.
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('audit:' || :t))"), {"t": tenant_id})
    last = conn.execute(
        text("SELECT chain_index, record_hash FROM audit_log WHERE tenant_id = :t ORDER BY chain_index DESC LIMIT 1"),
        {"t": tenant_id},
    ).first()
    idx, prev = (last[0] + 1, last[1]) if last else (1, GENESIS)
    h = record_hash(key, tenant_id=tenant_id, chain_index=idx, prev_hash=prev, event=event, key_id=key_id)
    conn.execute(
        text(
            "INSERT INTO audit_log (tenant_id, chain_index, event, prev_hash, record_hash, key_id) "
            "VALUES (:t, :i, CAST(:e AS jsonb), :p, :h, :k)"
        ),
        {"t": tenant_id, "i": idx, "e": canonical_json(event).decode(), "p": prev, "h": h, "k": key_id},
    )
    return idx


def verify_chain(rows: list[dict], key: bytes) -> tuple[bool, str]:
    """rows: ordered by chain_index for one tenant. Returns (ok, reason)."""
    prev = GENESIS
    for i, r in enumerate(rows, start=1):
        if r["chain_index"] != i:
            return False, f"gap at {i}"
        if r["prev_hash"] != prev:
            return False, f"prev_hash mismatch at {i}"
        expect = record_hash(
            key, tenant_id=r["tenant_id"], chain_index=i, prev_hash=prev, event=r["event"], key_id=r["key_id"]
        )
        if not hmac.compare_digest(expect, r["record_hash"]):
            return False, f"hmac mismatch at {i}"
        prev = r["record_hash"]
    return True, "ok"


def load_chain(conn: Connection, tenant_id: str) -> list[dict]:
    res = conn.execute(
        text(
            "SELECT tenant_id, chain_index, event, prev_hash, record_hash, key_id FROM audit_log "
            "WHERE tenant_id = :t ORDER BY chain_index"
        ),
        {"t": tenant_id},
    )
    return [dict(r._mapping) for r in res]
