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
    # Mission 45: a person with chosen brands may only read those, but the chain goes on from its real last entry
    narrowed = conn.execute(text("SELECT current_setting('app.access_scope', true)")).scalar() == "on"
    if narrowed:
        conn.execute(text("SELECT set_config('app.access_scope', '', true)"))
    last = conn.execute(
        text("SELECT chain_index, record_hash FROM audit_log WHERE tenant_id = :t ORDER BY chain_index DESC LIMIT 1"),
        {"t": tenant_id},
    ).first()
    if narrowed:
        conn.execute(text("SELECT set_config('app.access_scope', 'on', true)"))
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


# ---- key rotation -------------------------------------------------------------------------
# A chain may span several HMAC keys (``key_id`` per row). Rows under a key that is no longer
# available (e.g. an ephemeral in-memory dev key that died with its process) cannot be HMAC-checked.
# They are accepted only when the first later row under a known key is an ``audit.key_rotated``
# record that pins them: retired key id, last index, head hash and a SHA-256 over the retired rows'
# full content. That record is HMAC'd with the new key and linked by prev_hash, so any later edit,
# deletion or insertion in the retired segment is detected. What cannot be re-proven is the old
# HMACs themselves; the rotation record carries the attestation of the check made before retirement.
ROTATION_EVENT = "audit.key_rotated"


def segment_digest(rows: list[dict]) -> str:
    body = [
        {k: r[k] for k in ("tenant_id", "chain_index", "event", "prev_hash", "record_hash", "key_id")}
        for r in rows
    ]
    return hashlib.sha256(canonical_json(body)).hexdigest()


def rotation_detail(retired_rows: list[dict], attestation: dict) -> dict:
    key_ids = sorted({r["key_id"] for r in retired_rows})
    if len(key_ids) != 1:
        raise ValueError(f"retired segment must use exactly one key_id, got {key_ids}")
    return {
        "retired_key_id": key_ids[0],
        "retired_from_index": int(retired_rows[0]["chain_index"]),
        "retired_through_index": int(retired_rows[-1]["chain_index"]),
        "retired_head_hash": retired_rows[-1]["record_hash"],
        "retired_segment_sha256": segment_digest(retired_rows),
        "attestation": attestation,
    }


def verify_chain_keys(rows: list[dict], keys: dict[str, bytes]) -> tuple[bool, str]:
    """Verify one tenant's chain (ordered by chain_index) against the keys known by key_id."""
    prev = GENESIS
    pending: list[dict] = []  # consecutive rows under unknown keys, waiting for a rotation record
    anchored: list[str] = []
    for i, r in enumerate(rows, start=1):
        if r["chain_index"] != i:
            return False, f"gap at {i}"
        if r["prev_hash"] != prev:
            return False, f"prev_hash mismatch at {i}"
        key = keys.get(r["key_id"])
        if key is None:
            pending.append(r)
            prev = r["record_hash"]
            continue
        expect = record_hash(
            key, tenant_id=r["tenant_id"], chain_index=i, prev_hash=prev, event=r["event"], key_id=r["key_id"]
        )
        if not hmac.compare_digest(expect, r["record_hash"]):
            return False, f"hmac mismatch at {i}"
        if pending:
            env = (r["event"] or {}).get("envelope", {})
            d = (r["event"] or {}).get("detail", {})
            try:
                expected = rotation_detail(pending, d.get("attestation"))
            except ValueError as e:
                return False, f"unverifiable rows before {i}: {e}"
            if env.get("event_type") != ROTATION_EVENT or {k: d.get(k) for k in expected} != expected:
                return False, (f"rows {pending[0]['chain_index']}..{pending[-1]['chain_index']} use unknown key "
                               f"{pending[0]['key_id']!r} and row {i} is not a matching key-rotation record")
            anchored.append(f"{pending[0]['chain_index']}..{pending[-1]['chain_index']} "
                            f"(retired key {pending[0]['key_id']}, anchored at {i})")
            pending = []
        prev = r["record_hash"]
    if pending:
        return False, (f"rows {pending[0]['chain_index']}..{pending[-1]['chain_index']} use unknown key "
                       f"{pending[0]['key_id']!r} with no key-rotation record")
    if not anchored:
        return True, "ok"
    return True, "ok; retired-key rows " + ", ".join(anchored) + " verified by linkage and pinned digest"


def load_chain(conn: Connection, tenant_id: str) -> list[dict]:
    res = conn.execute(
        text(
            "SELECT tenant_id, chain_index, event, prev_hash, record_hash, key_id FROM audit_log "
            "WHERE tenant_id = :t ORDER BY chain_index"
        ),
        {"t": tenant_id},
    )
    return [dict(r._mapping) for r in res]
