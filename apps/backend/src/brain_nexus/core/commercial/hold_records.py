"""What the stored records say about credits that are still held (W30, T36; Mission 45).

A hold is closed by the work it belongs to, in the transaction in which that work ends. When this did not happen (a process that stopped
between two steps, an order that a person settled later), the records of the work still know the outcome: a media job, a clip, an order to a
provider, a production run. ``look`` reads them, ``close_known`` closes what is certain, and what nobody knows stays held for a person.
Nobody types an amount here: what is used is what was made at the price that was approved when the credits were held.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain import credit_ledger as cl
from brain_nexus.core.commercial import wallet
from brain_nexus.core.commercial import work_credits as wc

GOES_ON, MADE, NOT_MADE, UNKNOWN = "GOES_ON", "MADE", "NOT_MADE", "UNKNOWN"
JUST_NOW = timedelta(minutes=15)  # work that ended this moment closes its hold itself
RUNS = ("RECEIVED", "PLANNED", "RUNNING", "AWAITING_APPROVAL")


@dataclass(frozen=True)
class Outcome:
    """One open hold and what the records say. ``used_microcredits``: what of it is used when the records say MADE."""

    hold_id: str
    key: str
    piece: str
    quantity: int | None
    amount_microcredits: int
    says: str
    used_microcredits: int
    why: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _records(conn: Connection, tenant: str, brand: str) -> dict[str, tuple[str, int | None, datetime]]:
    """Name of the work -> what it says, units made (None: what was ordered), when it ended or last changed."""
    out: dict[str, tuple[str, int | None, datetime]] = {}
    for r in conn.execute(text("SELECT idempotency_key, state, charge_status, operation, output_units, updated_at FROM provider_requests WHERE tenant_id=:t"
                               " AND (brand_id=:b OR brand_id IS NULL)"), {"t": tenant, "b": brand}).mappings():
        if r["state"] == "SUCCEEDED":
            says, made = MADE, int(r["output_units"]) if r["operation"] == "video" and r["output_units"] else None
        elif r["state"] == "FAILED_NOT_CHARGED" or (r["state"] == "RECONCILED" and r["charge_status"] == "NONE"):
            says, made = NOT_MADE, 0
        elif r["state"] in ("PENDING", "SENT"):
            says, made = GOES_ON, None
        else:  # uncertain, or charged without anybody saying that something came back: a failed order is never the client's
            says, made = UNKNOWN, None
        out[wc.name_of(f"order:{r['idempotency_key']}")] = (says, made, r["updated_at"])
    for r in conn.execute(text("SELECT task_id, script_sha256, state, duration_ms, updated_at FROM video_jobs WHERE tenant_id=:t AND brand_id=:b"
                               " ORDER BY created_at"), {"t": tenant, "b": brand}).mappings():
        says = (MADE if r["state"] == "COMPLETED" else NOT_MADE if r["state"] in ("FAILED", "CANCELLED", "REFUSED", "HELD")
                else UNKNOWN if r["state"] == "UNCERTAIN" else GOES_ON)
        out[wc.name_of(wc.clip_base(brand, r["task_id"], r["script_sha256"]))] = (
            says, wc.parts(r["duration_ms"], 1000) if says == MADE and r["duration_ms"] else None, r["updated_at"])
    for r in conn.execute(text("SELECT idempotency_key, job_type, state, output, updated_at FROM media_jobs WHERE tenant_id=:t AND brand_id=:b"),
                          {"t": tenant, "b": brand}).mappings():
        going = r["state"] in ("QUEUED", "RUNNING")
        n = 0 if going else wc.job_made(r)
        out[wc.name_of(wc.job_base(r["idempotency_key"]))] = (GOES_ON if going else MADE if n else NOT_MADE, n or None, r["updated_at"])
    return out


def _piece(conn: Connection, tenant: str, key: str) -> tuple[str, datetime | None]:
    """The same rules as the end of a run in the database (0065, 0073)."""
    a = conn.execute(text("SELECT status, error_code, coalesce(finished_at, started_at, created_at) AS updated_at FROM automation_runs WHERE tenant_id=:t AND idempotency_key=:k"), {"t": tenant, "k": key}).first()
    if a is not None:
        if a.status == "succeeded" or (a.status == "held" and (a.error_code or "SCHEDULING_HELD") == "SCHEDULING_HELD"):
            return MADE, a.updated_at
        if a.status in ("queued", "running", "awaiting_approval") or a.error_code == "PIECE_EDITED":
            return GOES_ON, a.updated_at
        return NOT_MADE, a.updated_at
    e = conn.execute(text("SELECT status, result->>'run_status' AS run, updated_at FROM brain_executions WHERE tenant_id=:t AND idempotency_key=:k"),
                     {"t": tenant, "k": key}).first()
    if e is None:
        return UNKNOWN, None
    if e.run in ("COMPLETED", "AWAITING_EVIDENCE", "AWAITING_REVIEW"):
        return MADE, e.updated_at
    if e.run == "FAILED" or e.status in ("DENIED", "FAILED", "CANCELLED"):
        return NOT_MADE, e.updated_at
    return (GOES_ON if e.run is None and e.status in RUNS else UNKNOWN), e.updated_at  # rejected and replaced, or ended with holds: a person looks


def look(conn: Connection, tenant: str, brand: str, now: datetime) -> list[Outcome]:
    """Every open hold of the brand in the client's wallet, oldest first."""
    holds = conn.execute(text(
        "SELECT reservation_id, idempotency_key, amount_microcredits, pipeline, unit, quantity, unit_microcredits, created_at FROM credit_reservations"
        " WHERE tenant_id=:t AND brand_id IS NULL AND used_by_brand_id=:b AND state='RESERVED' ORDER BY created_at, reservation_id"),
        {"t": tenant, "b": brand}).mappings().all()
    known = _records(conn, tenant, brand) if any(h["unit"] for h in holds) else {}
    out = []
    for h in holds:
        key, held, n, used = h["idempotency_key"], int(h["amount_microcredits"]), None, 0
        if key.startswith("run:"):
            says, at = _piece(conn, tenant, key.removeprefix("run:"))
        else:
            says, n, at = known.get(key.rsplit(":", 1)[0], (UNKNOWN, None, None))
        if says in (MADE, NOT_MADE) and at is not None and at > now - JUST_NOW:
            says, why = GOES_ON, "it ended a moment ago and closes its credits itself"
        elif says == MADE and h["unit"] and at is not None and at < h["created_at"]:
            says, why = NOT_MADE, "it was there before these credits were held; it is not paid again"
        else:
            why = {MADE: "the records say that it was made", NOT_MADE: "the records say that nothing was made", GOES_ON: "the work goes on",
                   UNKNOWN: "no record says what became of it; a person decides"}[says]
        if says == MADE:
            used = held if not h["unit"] else min(held, (n if n is not None else int(h["quantity"])) * int(h["unit_microcredits"]))
        out.append(Outcome(str(h["reservation_id"]), key, wallet.PIECES.get(h["unit"] or h["pipeline"] or "", "Piece"), h["quantity"], held, says, used, why))
    return out


def close_known(conn: Connection, tenant: str, brand: str, now: datetime, actor: str, execution_id: str | None) -> list[dict[str, Any]]:
    """Close what is certain, in the caller's transaction, under the lock of the wallet. Read again here: what a plan said may be old."""
    if cl.get_wallet(conn, tenant, None, lock=True) is None:
        return []
    out = []
    for o in look(conn, tenant, brand, now):
        if o.says == MADE:
            r = cl.settle(conn, tenant, None, o.key, o.used_microcredits, "accepted", actor, execution_id, reason=o.why)
        elif o.says == NOT_MADE:
            r = cl.settle(conn, tenant, None, o.key, None, "cancelled", actor, execution_id, reason=o.why)
        else:
            continue
        out.append({**o.as_dict(), "decision": r["decision"], "transaction_id": r.get("transaction_id")})
    return out


__all__ = ["GOES_ON", "JUST_NOW", "MADE", "NOT_MADE", "UNKNOWN", "Outcome", "close_known", "look"]
