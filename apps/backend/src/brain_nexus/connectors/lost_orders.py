"""Orders whose answer never came (Mission 45; PROPOSED, beyond RC4 where it names no rule; sandbox, pre-T00).

The gateway writes SENT in a transaction of its own before an order leaves. When the program stops between that and the answer, nobody
writes the end, and the same work may already be paid. ``lose`` ends the waiting, after the time stated below: the outcome is unknown
(``UNCERTAIN``), never "failed", and the amount stays reserved. Nothing here ever sends an order again.

Afterwards one of these settles it, once:
* the provider, asked for the order by its stored key where the adapter can (``find_order``, a free read): it says that nothing was
  charged, or how much was made and the price of that is known;
* the answer itself, when the program was only slow (``late_*``: the first one to hold the row decides);
* a person with evidence (``ProviderGateway.reconcile``).

Every step locks the reservation first and the order second, as the start of an attempt and a cancellation do.
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import Connection, text

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors import staging_usage as su
from brain_nexus.connectors import usage_cost_b8a as uc
from brain_nexus.connectors.provider_types import Usage
from brain_nexus.core import audit
from brain_nexus.core import owner_toggles as ot
from brain_nexus.core.contracts import EventStatus

LOG = logging.getLogger(__name__)
LOST = "answer_lost"  # ``provider_requests.error_kind``: our side stopped, the provider did nothing wrong
ACTOR = "system:lost-orders"
LIMIT_ENV = "BN_PROVIDER_ANSWER_LIMIT_S"
LEAST_S, UNKNOWN_S = 900, 3600  # the shortest wait; the wait for an order that did not note how long its program would have waited
LOOK_FOR_S = 3 * 24 * 3600  # after this only a person settles it


@dataclass(frozen=True)
class FoundOrder:
    """What a provider says about an order it was asked for by our key. ``unknown``: not found, or not clear: that proves nothing."""
    state: Literal["completed", "open", "not_charged", "unknown"]
    ref: str | None = None
    input_units: int | None = None
    output_units: int | None = None


def limit_s() -> int:
    try:
        return max(LEAST_S, int(os.environ.get(LIMIT_ENV) or LEAST_S))
    except ValueError:
        return LEAST_S


def waited_enough(answer_by_s: float | None) -> int:
    """Seconds after the last attempt: twice what the program itself would have waited, and never less than the limit."""
    return max(limit_s(), UNKNOWN_S if answer_by_s is None else int(2 * answer_by_s))


def lock(conn: Connection, request_id: Any) -> dict[str, Any] | None:
    """The order with its reservation, both locked, in the one order every writer uses."""
    rid = conn.execute(text("SELECT reservation_id FROM provider_requests WHERE request_id=:r"), {"r": request_id}).scalar()
    if rid is not None:
        conn.execute(text("SELECT 1 FROM spend_reservations WHERE reservation_id=:r FOR UPDATE"), {"r": rid})
    row = conn.execute(text(
        "SELECT request_id, tenant_id, brand_id, provider_id, operation, model_id, idempotency_key, correlation_id, reservation_id, state,"
        " attempts, error_kind, synthetic, started_at, created_at, extract(epoch FROM clock_timestamp() - updated_at) AS age_s"
        " FROM provider_requests WHERE request_id=:r FOR UPDATE"), {"r": request_id}).mappings().first()
    return dict(row) if row else None


def _say(gw: Any, conn: Connection, o: dict[str, Any], event: str, ok: bool, **detail: Any) -> None:
    env = audit.audit_envelope(
        tenant_id=o["tenant_id"], brand_id=o["brand_id"], property_id=None, actor_id=ACTOR, event_type=event,
        task_id=str(o["request_id"]), correlation_id=o["correlation_id"], idempotency_key=o["idempotency_key"],
        payload_ref=f"provider_request:{o['request_id']}", status=EventStatus.accepted if ok else EventStatus.rejected)
    audit.append(conn, gw.settings.audit_hmac_key, gw.settings.audit_key_id, env,
                 {"request_id": str(o["request_id"]), "provider_id": o["provider_id"], "operation": o["operation"], **detail})


def _usage(gw: Any, conn: Connection, o: dict[str, Any], kind: str, **v: Any) -> None:
    if gw._is_real(o["provider_id"]):  # noqa: SLF001 - one ledger for the gateway and for this
        su.record(conn, o["tenant_id"], su.UsageEvent(
            kind=kind, request_key=o["idempotency_key"], provider_id=o["provider_id"], actor_id=ACTOR, synthetic=False, brand_id=o["brand_id"],
            model_id=o["model_id"], request_id=o["request_id"], reservation_id=o["reservation_id"], **v))


def _settle(gw: Any, conn: Connection, o: dict[str, Any], cost: int | None, evidence: str, *, status: str = "KNOWN",
            **cols: Any) -> str:
    """UNCERTAIN -> RECONCILED with what is certain. ``cost`` None: nothing was charged. The rows are locked."""
    rid = o["reservation_id"]
    if rid is None:
        return "NO_RESERVATION"
    if cost is None:
        if not gw._release_uncertain(conn, rid):  # noqa: SLF001
            return "RESERVATION_STATE"
    elif (st := gw._settle_cost(conn, rid, cost, kind="reconcile", expect_state="UNCERTAIN")) != "SETTLED":  # noqa: SLF001
        return st
    charge = "NONE" if cost is None or o["synthetic"] else "CONFIRMED"
    gw._pr_update(conn, o["request_id"], state="RECONCILED", charge_status=charge, cost_microcredits=cost or 0,  # noqa: SLF001
                  **({"credits_used": 0} if cost is None else {}), **cols)
    _usage(gw, conn, o, "RECONCILED", cost_microcredits=cost or 0, cost_status=status, charge_status=charge, evidence_ref=evidence,
           reason="RECONCILED")
    _say(gw, conn, o, "provider.reconciled", True, actual_cost_microcredits=cost, charge_status=charge, evidence_ref=evidence,
         reconciled_by=ACTOR)
    return "SETTLED"


# ---- the time is over ----------------------------------------------------------------------------------------------------------
def lose(gw: Any, tenant: str, brand: str | None, request_id: Any) -> bool:
    """End the waiting for one order. True only for the one caller that did it."""
    with gw.db.scoped(tenant, brand) as conn:
        o = lock(conn, request_id)
        if o is None or o["state"] != "SENT":
            return False
        by = conn.execute(text(
            "SELECT (event->'detail'->>'answer_by_s')::float FROM audit_log WHERE event->'envelope'->>'event_type'='provider.attempt_started'"
            " AND event->'envelope'->>'idempotency_key'=:k ORDER BY seq DESC LIMIT 1"), {"k": o["idempotency_key"]}).scalar()
        if float(o["age_s"]) < waited_enough(by):
            return False
        gw._pr_update(conn, o["request_id"], state="UNCERTAIN", error_kind=LOST, charge_status="UNKNOWN")  # noqa: SLF001
        if o["reservation_id"] is not None:
            gw._mark_uncertain(conn, o["reservation_id"])  # noqa: SLF001
        _usage(gw, conn, o, "UNCERTAIN", charge_status="UNKNOWN", reason=LOST)
        _say(gw, conn, o, "provider.uncertain", False, error_kind=LOST, charge_status="UNKNOWN", attempts=o["attempts"],
             message="the program stopped before the answer; the amount stays reserved")
        if o["synthetic"]:  # a practice order is never charged by anybody: nothing is left to find out
            _settle(gw, conn, o, None, "practice order: never charged")
    return True


def lose_all(gw: Any, tenant: str) -> int:
    with gw.db.scoped(tenant) as conn:
        rows = conn.execute(text("SELECT request_id, brand_id FROM provider_requests WHERE tenant_id=:t AND state='SENT' AND updated_at <"
                                 " clock_timestamp() - make_interval(secs => :s) ORDER BY updated_at LIMIT 200"),
                            {"t": tenant, "s": limit_s()}).all()
    return sum(lose(gw, tenant, brand, rid) for rid, brand in rows)


# ---- the provider is asked -----------------------------------------------------------------------------------------------------
def _may_ask(gw: Any, conn: Connection, o: dict[str, Any]) -> bool:
    """Reading is free, but it uses the key: the same switches as for an order, except the money."""
    spec = gw.registry.get(o["provider_id"])
    return (spec is not None and gw._is_real(o["provider_id"]) and gw._decision(spec) == "APPROVED" and gw.real_execution_enabled()  # noqa: SLF001
            and o["provider_id"] in gw._factories and gw._killed(conn, o["tenant_id"], o["provider_id"]) is None  # noqa: SLF001
            and not su.shutdown_active(conn, o["tenant_id"], gw._env())  # noqa: SLF001
            and not ot.off_ref(conn, o["tenant_id"], o["brand_id"], "provider", o["provider_id"]))


def ask(gw: Any, tenant: str, brand: str | None, request_id: Any) -> str:
    """Ask the provider for one lost order. The question runs without a lock; what it finds counts only if nobody was faster."""
    with gw.db.scoped(tenant, brand) as conn:
        o = lock(conn, request_id)
        if o is None or o["state"] != "UNCERTAIN" or o["error_kind"] != LOST:
            return "SETTLED_ELSEWHERE"
        if not _may_ask(gw, conn, o):
            return "NOT_ASKED"
    find: Callable[..., FoundOrder] | None = getattr(gw._real_adapter(o["provider_id"]), "find_order", None)  # noqa: SLF001
    if find is None:
        return "NOT_ASKED"
    since: datetime = o["started_at"] or o["created_at"]
    found = find(o["idempotency_key"], operation=o["operation"], model_id=o["model_id"], since=since)
    if found.state in ("open", "unknown"):
        return found.state.upper()
    with gw.db.scoped(tenant, brand) as conn:
        o = lock(conn, request_id)
        if o is None or o["state"] != "UNCERTAIN":
            return "SETTLED_ELSEWHERE"
        proof = f"asked {o['provider_id']} for the order: {found.state}, {gp.safe_text(found.ref or 'no number')}"[:300]
        ref = {"provider_request_ref": found.ref} if found.ref else {}
        if found.state == "not_charged":
            return _settle(gw, conn, o, None, proof, **ref)
        rate = gw.rates.get((o["provider_id"], o["model_id"] or ""))
        cost = None if found.input_units is None or found.output_units is None else uc.actual_cost(
            Usage(input_units=found.input_units, output_units=found.output_units, cost_status="ESTIMATED"), rate)
        if cost is not None and (st := _settle(gw, conn, o, cost, proof, input_units=found.input_units,
                                                output_units=found.output_units, **ref)) == "SETTLED":
            return st
        # made, but its price is not certain here: the number of the order helps the person who settles it
        gw._pr_update(conn, o["request_id"], state="UNCERTAIN", charge_status="CONFIRMED", **ref)  # noqa: SLF001
        return "PRICE_UNKNOWN"


def ask_all(gw: Any, tenant: str) -> dict[str, int]:
    with gw.db.scoped(tenant) as conn:
        rows = conn.execute(text(
            "SELECT request_id, brand_id FROM provider_requests WHERE tenant_id=:t AND state='UNCERTAIN' AND error_kind=:k AND NOT synthetic"
            " AND charge_status='UNKNOWN' AND coalesce(started_at, created_at) > clock_timestamp() - make_interval(secs => :s)"
            " ORDER BY created_at LIMIT 20"), {"t": tenant, "k": LOST, "s": LOOK_FOR_S}).all()
    out: dict[str, int] = {}
    for rid, brand in rows:
        try:
            r = ask(gw, tenant, brand, rid)
        except Exception as e:  # noqa: BLE001 - no answer is no answer; the next pass asks again and a person may settle it meanwhile
            LOG.warning("a provider could not be asked for an order", extra={"event": "lost_order_lookup", "code": type(e).__name__})
            r = "NO_ANSWER"
        out[r] = out.get(r, 0) + 1
    return out


# ---- the answer came after all -------------------------------------------------------------------------------------------------
def late_success(gw: Any, conn: Connection, o: dict[str, Any], own: bool, cost: int, status: str, **cols: Any) -> str:
    """The order was given up, and then its own answer arrived. ``SETTLED``: it counts. ``DECIDED``: a person had settled it before,
    and their record stays. Anything else: it still waits for a person."""
    if o["state"] == "RECONCILED":
        _say(gw, conn, o, "provider.late_answer", True, cost_microcredits=cost, message="the order had been settled before its answer came")
        return "DECIDED"
    st = _settle(gw, conn, o, cost, "the answer of the provider, which came late", status=status, **cols) if own else "SHARED"
    if st != "SETTLED":
        gw._pr_update(conn, o["request_id"], state="UNCERTAIN", charge_status="CONFIRMED", cost_microcredits=cost, **cols)  # noqa: SLF001
    return st


def late_refusal(gw: Any, conn: Connection, o: dict[str, Any], own: bool, reason: str) -> None:
    """The provider refused it after all: certain, nothing was charged."""
    if o["state"] == "UNCERTAIN" and own:
        _settle(gw, conn, o, None, f"the answer of the provider, which came late: {reason}"[:300])
    else:
        _say(gw, conn, o, "provider.late_answer", False, reason=reason)


__all__ = ["ACTOR", "FoundOrder", "LIMIT_ENV", "LOST", "ask", "ask_all", "late_refusal", "late_success", "limit_s", "lock", "lose", "lose_all",
           "waited_enough"]
