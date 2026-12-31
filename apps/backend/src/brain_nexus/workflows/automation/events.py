"""Mission 43 (OP-12; PROPOSED beyond RC4; sandbox, pre-T00): runs started by an event, and bounded retries.

An event queues one run per listening automation (approved version, active automation, brand of the same client) with
the key ``event:<event>:<reference>:<automation>``, so a repeated event starts nothing twice. Every guard of a
scheduled run applies: suspension, takeover, owner switch, approval, budget and account. Nothing is published.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import ClientError, row
from brain_nexus.workflows.automation.routing import MAX_AUTO_ATTEMPTS
from brain_nexus.workflows.automation.topic_queue import NO_TOPIC


def retry_delay(run: dict[str, Any]) -> int | None:
    """Seconds until the next automatic attempt of a run under its automation's failure policy; None = no more. A run that
    could spend money (Mission 45) is never repeated by itself: a person looks at it first."""
    if (((run.get("detail") or {}).get("result")) or {}).get("paid"):
        return None
    pol = ((run.get("detail") or {}).get("plan") or {}).get("failure_policy") or {}
    limit = min(MAX_AUTO_ATTEMPTS, int(pol.get("max_attempts") or 1))
    n = int(run.get("attempt") or 1)
    return min(1800, int(pol.get("backoff_seconds") or 300) * 2 ** (n - 1)) if n < limit else None


def listeners(store: Any, conn: Any, tid: str, event: str, *, brand: str | None = None, source_id: str | None = None
              ) -> list[dict[str, Any]]:
    """Active automations whose APPROVED version starts on ``event`` (and names this source, if it names any)."""
    out = []
    for a in conn.execute(text("SELECT * FROM automations WHERE tenant_id=:t AND status='active' AND approved_version IS"
                               " NOT NULL AND (CAST(:b AS text) IS NULL OR brand_id=:b) ORDER BY created_at,"
                               " automation_id"), {"t": tid, "b": brand}).mappings().all():
        a = row(a)
        nodes = store._version(conn, a["automation_id"], a["approved_version"])["definition"].get("nodes") or []
        if not any(n["type"] == "event_trigger" and (n.get("config") or {}).get("event") == event for n in nodes):
            continue
        named = {s for n in nodes if n["type"] == "research" for s in (n.get("config") or {}).get("approved_source_ids") or []}
        if source_id is None or not named or source_id in named:
            out.append(a)
    return out


def queue_event(store: Any, tid: str, event: str, ref: str, *, brand: str | None = None, source_id: str | None = None,
                automation_id: str | None = None, context: dict[str, Any] | None = None, topic: str | None = None
                ) -> dict[str, Any]:
    """Queue the runs of one event. Returns the run ids and, for every automation refused, the reason."""
    from brain_nexus.workflows.automation.runner_identity import runner_principal

    runs, refused = [], []
    with store.db.scoped(tid) as conn:
        found = listeners(store, conn, tid, event, brand=brand, source_id=source_id)
        for a in found:
            if automation_id is not None and a["automation_id"] != automation_id:
                continue
            p = runner_principal(tid, a["brand_id"], f"event:{event}")
            try:
                with conn.begin_nested():
                    run, created = store._guard_and_queue(
                        conn, p, tid, a, trigger="event", idem=f"event:{event}:{ref}:{a['automation_id']}",
                        account_id=None, topic=topic, event={"event": event, "reference": ref, **(context or {})})
                runs.append({"run_id": str(run["run_id"]), "automation_id": a["automation_id"], "brand_id": a["brand_id"],
                             "status": run["status"], "created": created, "queued_topic": bool(run["detail"]["plan"].get("queued_topic"))})
            except ClientError as e:  # recorded: an event that starts nothing says why
                refused.append({"automation_id": a["automation_id"], "brand_id": a["brand_id"], "reason": e.code})
        if runs or refused:
            store._audit(conn, tid, brand, "system:automation-events", "automation.event_received", ref,
                         {"event": event, "queued": [r["run_id"] for r in runs if r["created"]], "refused": refused})
    for r in runs:  # Mission 48: the topic queue it took its subject from
        if r["created"] and r.pop("queued_topic"):
            store._look_after_topics(tid, r["brand_id"], r["automation_id"])
    for r in (*runs, *refused):
        r.pop("queued_topic", None)
        if r.get("reason") == NO_TOPIC:
            store._look_after_topics(tid, r["brand_id"], r["automation_id"], empty=True)
    return {"event": event, "reference": ref, "listeners": len(found), "runs": runs, "refused": refused}


def next_attempt(store: Any, tid: str, run_id: str) -> dict[str, Any] | None:
    """Queue the next automatic attempt of a failed run. Every guard is applied again now, so a client suspended or a
    brand taken over during the wait stops the retry. Idempotent per attempt; None when no attempt is left."""
    from brain_nexus.core import piece_control
    from brain_nexus.workflows.automation.runner_identity import runner_principal

    with store.db.scoped(tid) as conn:
        r = conn.execute(text("SELECT * FROM automation_runs WHERE tenant_id=:t AND run_id=:r"),
                         {"t": tid, "r": uuid.UUID(run_id)}).mappings().first()
        if r is None or r["status"] != "failed" or retry_delay(dict(r)) is None:
            return None
        if piece_control.held_by(conn, tid, automation_run_id=r["run_id"]) is not None:
            return None  # Mission 45: a person has the piece in hand
        if piece_control.newer_version(store.db, tid, r["brand_id"], r["run_id"]):
            return None  # Mission 46: a person made a newer version in the meantime
        a = store._automation(conn, tid, str(r["automation_id"]))
        plan, n = r["detail"]["plan"], int(r["attempt"]) + 1
        root = r["idempotency_key"].split(":auto:")[0]
        run, _ = store._guard_and_queue(
            conn, runner_principal(tid, r["brand_id"], f"retry:{run_id}"), tid, a, trigger=r["trigger"],
            idem=f"{root}:auto:{n}", account_id=r["account_id"], schedule_id=r["schedule_id"],
            scheduled_for=r["scheduled_for"], attempt=n, priority=int(r["priority"]), event=plan.get("event_context"),
            topic=None if plan.get("topic_selection") else plan.get("topic_hint"), repeats=dict(r))
        return run


def content_request_starter(svc: Any) -> Any:
    """What the content-request inbox calls when a person accepts a request with an automation. A request names a kind
    of output (a pipeline); the automation decides which of its formats that is, and refuses one it does not make."""
    from brain_nexus.workflows.automation.definition import FORMAT_PIPELINE
    from brain_nexus.workflows.automation.store import AutomationStore

    store = AutomationStore(svc.db, svc.settings)

    def start(p: Any, tenant_id: str, brand_id: str, automation_id: str, topic: str, language: str | None, fmt: str,
              key: str) -> str:
        wanted = fmt if fmt in FORMAT_PIPELINE else next((f for f, pipe in FORMAT_PIPELINE.items() if pipe == fmt), fmt)
        return store.queue_requested_run(p, None, brand_id, automation_id, topic, idempotency_key=key, language=language,
                                         content_format=wanted)

    return start


__all__ = ["content_request_starter", "listeners", "next_attempt", "queue_event", "retry_delay"]
