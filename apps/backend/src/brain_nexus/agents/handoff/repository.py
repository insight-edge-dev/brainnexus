"""Durable task records for W20 context handoffs (T03 alignment; sandbox, pre-T00).

One row in ``context_handoffs`` per handed-off task. The ``task_id`` is opaque and globally unique
across every tenant and brand (primary key). The same ID can never be stored for two scopes: an
insert that collides with a row the caller cannot see (forced RLS hides other tenants) is refused as
``TASK_ID_COLLISION`` instead of being guessed or merged. Everything except the single human decision
(``PENDING_ACCEPTANCE`` -> ``ACCEPTED`` / ``REJECTED``) is immutable, enforced by a database trigger.
Each write appends an HMAC-chained audit row in the same transaction.

Temporal stays the only scheduler (ADR-0002): this store holds data written by the finalize activity;
it has no lease or retry loop of its own.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.config.settings import Settings
from brain_nexus.core import audit
from brain_nexus.core.contracts import EventStatus, format_utc
from brain_nexus.infra.db import Database

COLUMNS = ("task_id, tenant_id, brand_id, property_id, niche_id, receiver_role_id, receiver_capability_id,"
           " origin_workflow_id, target_workflow_id, subject_kind, subject_id, execution_id, originating_owner,"
           " passport_sha256, envelope_sha256, record_sha256, receipt_sha256, context_version, policy_version,"
           " policy_sha256, passport, record, receipt, feedback, approval_id, status, decided_by, decided_at,"
           " created_by, synthetic, created_at")
STATUSES = ("PENDING_ACCEPTANCE", "ACCEPTED", "REJECTED")
# Mission 45 (T03): a handoff with a due date runs out by itself. The day ends at the brand's own midnight; nobody has to
# mark it, so no job can forget it. A person can still reject it, and make a new one from what is current then.
EXPIRED = ("(context_handoffs.status = 'PENDING_ACCEPTANCE' AND (context_handoffs.record ->> 'due_date') ~ '^\\d{4}-\\d{2}-\\d{2}$' AND"
           " (now() AT TIME ZONE COALESCE((SELECT z.name FROM brands b JOIN pg_timezone_names z ON z.name = b.settings ->> 'timezone'"
           " WHERE b.tenant_id = context_handoffs.tenant_id AND b.brand_id = context_handoffs.brand_id), 'UTC'))::date"
           " > (context_handoffs.record ->> 'due_date')::date)")
COLUMNS += f", {EXPIRED} AS expired"


def expired(conn: Connection, approval_id: Any) -> bool:
    """True when this approval would accept a handoff whose due date has passed."""
    return bool(conn.execute(text(f"SELECT {EXPIRED} FROM context_handoffs WHERE approval_id = :a"), {"a": approval_id}).scalar())


class HandoffConflict(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _row(r: Any) -> dict[str, Any]:
    d = dict(r)
    for k in ("task_id", "execution_id", "approval_id"):
        if d.get(k) is not None:
            d[k] = str(d[k])
    for k in ("decided_at", "created_at"):
        if d.get(k) is not None:
            d[k] = format_utc(d[k])
    return d


@dataclass
class HandoffStore:
    db: Database
    settings: Settings

    def _audit(self, conn: Connection, tenant_id: str, brand_id: str, actor: str, event_type: str, task_id: str,
               detail: dict[str, Any], correlation_id: str) -> None:
        env = audit.audit_envelope(
            tenant_id=tenant_id, brand_id=brand_id, property_id=None, actor_id=actor, event_type=event_type,
            task_id=task_id, correlation_id=correlation_id, idempotency_key=f"{task_id}:{event_type}",
            payload_ref=f"handoff:{task_id}", status=EventStatus.accepted)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    def create(self, tenant_id: str, brand_id: str, *, task_id: uuid.UUID, values: dict[str, Any], actor: str,
               correlation_id: str) -> tuple[dict[str, Any], bool]:
        """Idempotent on ``task_id`` within the caller's scope; a collision with another scope raises."""
        with self.db.scoped(tenant_id, brand_id) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('handoff:' || :k))"), {"k": str(task_id)})
            got = conn.execute(text(
                "INSERT INTO context_handoffs (task_id, tenant_id, brand_id, property_id, niche_id, receiver_role_id,"
                " receiver_capability_id, origin_workflow_id, target_workflow_id, subject_kind, subject_id,"
                " execution_id, originating_owner, passport_sha256, envelope_sha256, record_sha256, receipt_sha256,"
                " context_version, policy_version, policy_sha256, passport, record, receipt, feedback, approval_id,"
                " status, created_by)"
                " VALUES (:task, :t, :b, :p, NULL, :rr, :rc, 'W20', :tw, :sk, :sid, :e, :oo, :ps, :es, :rs, :rcs,"
                " :cv, :pv, :psh, CAST(:pp AS jsonb), CAST(:rec AS jsonb), CAST(:rcp AS jsonb), CAST(:fb AS jsonb),"
                " :a, 'PENDING_ACCEPTANCE', :by)"
                " ON CONFLICT DO NOTHING RETURNING task_id"),
                {"task": task_id, "t": tenant_id, "b": brand_id, "p": values.get("property_id"),
                 "rr": values["receiver_role_id"], "rc": values["receiver_capability_id"],
                 "tw": values["target_workflow_id"], "sk": values["subject_kind"], "sid": values["subject_id"],
                 "e": uuid.UUID(values["execution_id"]), "oo": values["originating_owner"],
                 "ps": values["passport_sha256"], "es": values["envelope_sha256"], "rs": values["record_sha256"],
                 "rcs": values["receipt_sha256"], "cv": values["context_version"], "pv": values["policy_version"],
                 "psh": values.get("policy_sha256"), "pp": json.dumps(values["passport"]),
                 "rec": json.dumps(values["record"]), "rcp": json.dumps(values["receipt"]),
                 "fb": json.dumps(values["feedback"]), "a": values["approval_id"], "by": actor}).first()
            if got is not None:
                self._audit(conn, tenant_id, brand_id, actor, "handoff.task_recorded", str(task_id),
                            {"receiver": values["receiver_role_id"], "target": values["target_workflow_id"],
                             "passport_sha256": values["passport_sha256"], "receipt_sha256": values["receipt_sha256"]},
                            correlation_id)
            row = conn.execute(text(f"SELECT {COLUMNS} FROM context_handoffs WHERE task_id=:task"),
                               {"task": task_id}).mappings().first()
        if row is None or row["brand_id"] != brand_id:
            raise HandoffConflict("TASK_ID_COLLISION", "this task id already exists in another scope; held for a "
                                                       "human (never merged or guessed)")
        if str(row["execution_id"]) != values["execution_id"] or row["record_sha256"] != values["record_sha256"]:
            raise HandoffConflict("TASK_ID_COLLISION", "a different task record already uses this task id")
        return _row(row), got is not None

    def get(self, tenant_id: str, brand_id: str | None, task_id: str) -> dict[str, Any] | None:
        try:
            tid = uuid.UUID(task_id)
        except ValueError:
            return None
        with self.db.scoped(tenant_id, brand_id) as conn:
            r = conn.execute(text(f"SELECT {COLUMNS} FROM context_handoffs WHERE task_id=:t"),
                             {"t": tid}).mappings().first()
        if r is None or (brand_id is not None and r["brand_id"] != brand_id):
            return None
        return _row(r)

    def by_execution(self, tenant_id: str, brand_id: str, execution_id: str) -> dict[str, Any] | None:
        with self.db.scoped(tenant_id, brand_id) as conn:
            r = conn.execute(text(f"SELECT {COLUMNS} FROM context_handoffs WHERE execution_id=:e AND brand_id=:b"),
                             {"e": uuid.UUID(execution_id), "b": brand_id}).mappings().first()
        return _row(r) if r is not None else None

    def list(self, tenant_id: str, brand_id: str | None, *, status: str | None = None,
             limit: int = 50) -> list[dict[str, Any]]:
        q = f"SELECT {COLUMNS} FROM context_handoffs WHERE tenant_id=:t"
        params: dict[str, Any] = {"t": tenant_id, "n": max(1, min(limit, 200))}
        if brand_id is not None:
            q += " AND brand_id=:b"
            params["b"] = brand_id
        if status is not None:
            q += " AND status=:s"
            params["s"] = status
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(q + " ORDER BY created_at DESC, task_id LIMIT :n"), params).mappings().all()
        return [_row(r) for r in rows]

    def decide(self, tenant_id: str, brand_id: str, task_id: str, status: str, actor: str,
               correlation_id: str) -> dict[str, Any] | None:
        """The one human decision on a pending handoff. Replays of the same decision return the row."""
        if status not in ("ACCEPTED", "REJECTED"):
            raise ValueError("status must be ACCEPTED or REJECTED")
        tid = uuid.UUID(task_id)
        with self.db.scoped(tenant_id, brand_id) as conn:
            cur = conn.execute(text(f"SELECT {COLUMNS} FROM context_handoffs WHERE task_id=:t FOR UPDATE"),
                               {"t": tid}).mappings().first()
            if cur is None or cur["brand_id"] != brand_id:
                return None
            if cur["status"] != "PENDING_ACCEPTANCE":
                if cur["status"] != status:
                    raise HandoffConflict("ALREADY_DECIDED", f"handoff is already {cur['status']}")
                return _row(cur)
            if cur["expired"] and status == "ACCEPTED":
                raise HandoffConflict("HANDOFF_EXPIRED", "the due date of this handoff has passed")
            conn.execute(text("UPDATE context_handoffs SET status=:s, decided_by=:by, decided_at=now()"
                              " WHERE task_id=:t"), {"s": status, "by": actor, "t": tid})
            self._audit(conn, tenant_id, brand_id, actor, f"handoff.{status.lower()}", task_id,
                        {"status": status}, correlation_id)
            r = conn.execute(text(f"SELECT {COLUMNS} FROM context_handoffs WHERE task_id=:t"),
                             {"t": tid}).mappings().first()
        return _row(r)


__all__ = ["HandoffStore", "HandoffConflict", "STATUSES", "expired"]
