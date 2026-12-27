"""What was refused because a limit of the client's plan was reached (Mission 45, W31).

A refusal rolls its transaction back, so it leaves no trace of its own. ``noted`` stands around that transaction and writes one entry
into the audit chain of the client afterwards, in a transaction of its own. The run of W31 counts these entries.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import audit
from brain_nexus.core.contracts import EventStatus

CODE, EVENT = "LIMIT_EXCEEDED", "plan.limit_refused"
log = logging.getLogger(__name__)


def note(db: Any, settings: Any, tenant: str, brand: str | None, actor: str, limit: str) -> None:
    """One entry. It never turns the refusal into another error: what was asked for did not happen either way."""
    ref = uuid.uuid4().hex
    try:
        with db.scoped(tenant) as conn:
            env = audit.audit_envelope(tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type=EVENT, task_id=ref, correlation_id=ref,
                                       idempotency_key=f"limit:{ref}", payload_ref=f"plan_limit:{limit}", status=EventStatus.rejected)
            audit.append(conn, settings.audit_hmac_key, settings.audit_key_id, env, {"limit": limit})
    except Exception:  # noqa: BLE001
        log.exception("a refusal at a plan limit was not recorded")


@contextmanager
def noted(db: Any, settings: Any, tenant: str, brand: str | None, actor: str, limit: str) -> Iterator[None]:
    """Around the transaction that may refuse, never inside it: the chain of a client has one lock."""
    from brain_nexus.core.clients import ClientError

    try:
        yield
    except ClientError as e:
        if e.code == CODE:
            note(db, settings, tenant, brand, actor, limit)
        raise


def counted(conn: Connection, tenant: str, since: datetime) -> dict[str, int]:
    """How often for each limit."""
    return {r[0]: r[1] for r in conn.execute(text(
        "SELECT event->'detail'->>'limit', count(*) FROM audit_log WHERE tenant_id=:t AND created_at >= :s AND event->'envelope'->>'event_type' = :e GROUP BY 1 ORDER BY 1"),
        {"t": tenant, "s": since, "e": EVENT})}


__all__ = ["CODE", "EVENT", "counted", "note", "noted"]
