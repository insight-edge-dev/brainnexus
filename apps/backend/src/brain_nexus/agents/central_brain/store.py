"""Execution projection store (PostgreSQL, forced RLS) + audit for the Central Brain.

Temporal history is the durable authority (ADR-0026); this store is the queryable projection the API
and UI read. Every status change is checked against ``ALLOWED_TRANSITIONS``, appended to the
append-only ``brain_execution_events`` and written to the HMAC-chained ``audit_log`` with a K01
envelope in the same transaction.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain.contracts import ExecutionStatus, check_transition
from brain_nexus.config.settings import Settings
from brain_nexus.core import audit
from brain_nexus.core.contracts import EventStatus
from brain_nexus.infra.db import Database

COLUMNS = ("execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id, idempotency_key, request_sha256,"
           " temporal_workflow_id, spec_workflow_id, status, objective, normalized, context, plan, steps, result,"
           " failure, approval_id, synthetic, created_at, updated_at")
JSON_FIELDS = {"normalized", "context", "plan", "steps", "result", "failure"}


class IdempotencyConflict(Exception):
    pass


@dataclass
class BrainStore:
    db: Database
    settings: Settings

    def _audit(self, conn: Connection, row: dict[str, Any], event_type: str, status: EventStatus, detail: dict,
               actor: str | None = None) -> None:
        env = audit.audit_envelope(
            tenant_id=row["tenant_id"], brand_id=row["brand_id"], property_id=row["property_id"],
            actor_id=actor or row["actor_id"], event_type=event_type, task_id=str(row["execution_id"]),
            correlation_id=row["correlation_id"], idempotency_key=f"{row['execution_id']}:{event_type}:{uuid.uuid4()}",
            payload_ref=f"brain_execution:{row['execution_id']}", status=status)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    def _event(self, conn: Connection, row: dict[str, Any], kind: str, payload: dict, **cols: Any) -> None:
        """The caller holds the row of the run, so the next number is free."""
        conn.execute(text(
            "INSERT INTO brain_execution_events (tenant_id, execution_id, seq, kind, from_status, to_status, step_id,"
            " role_id, capability_id, payload) VALUES (:t, :e, (SELECT coalesce(max(seq), 0) + 1 FROM brain_execution_events"
            " WHERE execution_id=:e), :k, :fs, :ts, :sid, :r, :c, CAST(:p AS jsonb))"),
            {"t": row["tenant_id"], "e": row["execution_id"], "k": kind, "fs": cols.get("from_status"),
             "ts": cols.get("to_status"), "sid": cols.get("step_id"), "r": cols.get("role_id"),
             "c": cols.get("capability_id"), "p": json.dumps(payload, default=str)})

    def _locked(self, conn: Connection, execution_id: str) -> dict[str, Any]:
        row = conn.execute(text(f"SELECT {COLUMNS} FROM brain_executions WHERE execution_id=:e FOR UPDATE"),
                           {"e": uuid.UUID(execution_id)}).mappings().first()
        if row is None:
            raise LookupError("execution not found in this scope")
        return dict(row)

    def note(self, conn: Connection, execution_id: str, kind: str, payload: dict, **cols: Any) -> None:
        """One more event of a run inside the caller's own transaction."""
        self._event(conn, self._locked(conn, execution_id), kind, payload, **cols)

    # ---- writes -----------------------------------------------------------------------------------
    def create(self, *, tenant_id: str, brand_id: str, property_id: str | None, actor_id: str, correlation_id: str,
               idempotency_key: str, request_sha256: str, objective: dict) -> tuple[dict[str, Any], bool]:
        with self.db.scoped(tenant_id, brand_id) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('brain:' || :t || ':' || :k))"),
                         {"t": tenant_id, "k": idempotency_key})
            prior = conn.execute(text(f"SELECT {COLUMNS} FROM brain_executions WHERE tenant_id=:t AND"
                                      " idempotency_key=:k"), {"t": tenant_id, "k": idempotency_key}).mappings().first()
            if prior is not None:
                if prior["request_sha256"] != request_sha256:
                    raise IdempotencyConflict("idempotency key reused with a different request")
                return dict(prior), False
            eid = uuid.uuid4()
            conn.execute(text(
                "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id,"
                " idempotency_key, request_sha256, temporal_workflow_id, status, objective)"
                " VALUES (:e, :t, :b, :p, :a, :c, :k, :h, :w, 'RECEIVED', CAST(:o AS jsonb))"),
                {"e": eid, "t": tenant_id, "b": brand_id, "p": property_id, "a": actor_id, "c": correlation_id,
                 "k": idempotency_key, "h": request_sha256, "w": f"central-brain-{eid}", "o": json.dumps(objective)})
            row = self._locked(conn, str(eid))
            self._event(conn, row, "transition", {"reason": "objective received"}, to_status="RECEIVED")
            self._audit(conn, row, "brain.execution.received", EventStatus.accepted, {"request_sha256": request_sha256})
            return row, True

    def transition(self, tenant_id: str, brand_id: str, execution_id: str, new: ExecutionStatus, *, reason: str,
                   fields: dict[str, Any] | None = None, detail: dict | None = None,
                   first: Sequence[tuple[str, dict, dict[str, Any]]] = ()) -> dict[str, Any]:
        """``first``: events (kind, payload, columns) that belong before this change, in the same transaction."""
        fields = fields or {}
        with self.db.scoped(tenant_id, brand_id) as conn:
            row = self._locked(conn, execution_id)
            old = ExecutionStatus(row["status"])
            check_transition(old, new)
            sets = ["status=:st", "updated_at=now()"]
            params: dict[str, Any] = {"st": new.value, "e": row["execution_id"]}
            for k, v in fields.items():
                if k in JSON_FIELDS:
                    sets.append(f"{k}=CAST(:{k} AS jsonb)")
                    params[k] = json.dumps(v, default=str)
                elif k in {"spec_workflow_id", "approval_id"}:
                    sets.append(f"{k}=:{k}")
                    params[k] = v
                else:
                    raise ValueError(f"field {k} cannot be set by a transition")
            for kind, payload, cols in first:
                self._event(conn, row, kind, payload, **cols)
            conn.execute(text(f"UPDATE brain_executions SET {', '.join(sets)} WHERE execution_id=:e"), params)
            self._event(conn, row, "transition", {"reason": reason, **(detail or {})}, from_status=old.value,
                        to_status=new.value)
            ok = new not in {ExecutionStatus.DENIED, ExecutionStatus.FAILED}
            self._audit(conn, row, f"brain.execution.{new.value.lower()}",
                        EventStatus.accepted if ok else EventStatus.rejected, {"reason": reason, **(detail or {})})
            return self._locked(conn, execution_id)

    def record(self, tenant_id: str, brand_id: str, execution_id: str, kind: str, payload: dict, *,
               step_view: dict | None = None, audit_type: str | None = None,
               also: Callable[[Connection], dict] | None = None, then: tuple[str, dict] | None = None,
               **cols: Any) -> None:
        """``also`` runs in the same transaction; what it returns is part of the record. ``then``: a second event of
        the same step (kind, payload) that is recorded together with the first or not at all."""
        with self.db.scoped(tenant_id, brand_id) as conn:
            row = self._locked(conn, execution_id)
            if also is not None:
                payload.update(also(conn))
            self._event(conn, row, kind, payload, **cols)
            if step_view is not None:
                steps = [s for s in (row["steps"] or []) if s.get("step_id") != step_view["step_id"]]
                steps.append(step_view)
                steps.sort(key=lambda s: int(s["step_id"][1:]))
                conn.execute(text("UPDATE brain_executions SET steps=CAST(:s AS jsonb), updated_at=now()"
                                  " WHERE execution_id=:e"), {"s": json.dumps(steps, default=str),
                                                              "e": row["execution_id"]})
            if audit_type:
                self._audit(conn, row, audit_type, EventStatus.accepted, payload)
            if then is not None:
                self._event(conn, row, *then, **cols)

    # ---- reads ------------------------------------------------------------------------------------
    def get(self, tenant_id: str, brand_id: str | None, execution_id: str, *,
            events: bool = True) -> dict[str, Any] | None:
        """``events=False``: the run alone, for a reader that does not look at its history (it grows with every step)."""
        try:
            eid = uuid.UUID(execution_id)
        except ValueError:
            return None
        with self.db.scoped(tenant_id, brand_id) as conn:
            row = conn.execute(text(f"SELECT {COLUMNS} FROM brain_executions WHERE execution_id=:e"),
                               {"e": eid}).mappings().first()
            if row is None or (brand_id is not None and row["brand_id"] != brand_id):
                return None
            seen = [] if not events else conn.execute(text(
                "SELECT seq, kind, from_status, to_status, step_id, role_id, capability_id, payload, created_at"
                " FROM brain_execution_events WHERE execution_id=:e ORDER BY seq"), {"e": eid}).mappings().all()
        out = dict(row)
        if events:
            out["events"] = [dict(e) for e in seen]
        return out

    def list(self, tenant_id: str, brand_id: str | None, limit: int = 100,
             workflow_id: str | None = None) -> list[dict[str, Any]]:
        with self.db.scoped(tenant_id, brand_id) as conn:
            q = f"SELECT {COLUMNS} FROM brain_executions WHERE tenant_id=:t"
            params: dict[str, Any] = {"t": tenant_id, "n": limit}
            if brand_id is not None:
                q += " AND brand_id=:b"
                params["b"] = brand_id
            if workflow_id is not None:
                q += " AND spec_workflow_id=:w"
                params["w"] = workflow_id
            rows = conn.execute(text(q + " ORDER BY created_at DESC LIMIT :n"), params).mappings().all()
        return [dict(r) for r in rows]

    def find_by_approval(self, tenant_id: str, brand_id: str | None, approval_id: str) -> dict[str, Any] | None:
        with self.db.scoped(tenant_id, brand_id) as conn:
            row = conn.execute(text(f"SELECT {COLUMNS} FROM brain_executions WHERE approval_id=:a"),
                               {"a": uuid.UUID(approval_id)}).mappings().first()
        return dict(row) if row else None
