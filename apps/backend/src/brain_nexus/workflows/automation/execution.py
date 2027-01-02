"""Automation run executor onto the production-run pipeline (Mission 38 lane A; sandbox, pre-T00).

One function builds the ``Executor`` that ``AutomationStore.execute`` calls, for both callers:

* the API (``multiclient_router``): the caller's own forwarded credential headers;
* the Temporal scheduler activity (``temporal_schedules``): the in-process ``automation_runner`` workload session
  (``runner_identity.runner_session``), never a network credential.

Either way ``ProductionCoordinator`` chains the existing endpoints in-process with exactly those headers, so every
stage re-applies authentication, roles, scope, idempotency, the provider gateway (mock) and the publish block.

A run is simulated unless its automation has a standing approval of a named person in force (Mission 45, PROPOSED ADR-0076;
``media.client_spending``) and nothing else is missing; a simulated run says why. A paid run is made by the generation worker:
this process holds no key and waits for it. A paid run that failed is never repeated by itself.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from brain_nexus.core.authz import Principal

PAID_WAIT_S, PAID_LOOK_S = 50 * 60.0, 5.0  # one attempt of the activity may take an hour; then it asks again (``RunBusy``)
OPEN = ("RUNNING", "PLANNED", "QUEUED")


def run_create(plan: dict[str, Any], *, brand_id: str, property_id: str | None, automation_id: str | None = None,
               account_id: str | None = None) -> Any:
    """The production run one compiled plan asks for. ``ValueError`` when its language cannot be produced: the run is
    refused, never made in another language (Mission 44)."""
    from brain_nexus.agents.central_brain import wording
    from brain_nexus.agents.central_brain.production_b9c import ProductionRunCreate

    ts, about = plan.get("topic_selection"), plan.get("context_only") or {}
    studio = {"account_id": account_id, "category": ", ".join(about.get("content_categories") or ())[:120] or None,
              "audience": (about.get("audience") or "")[:300] or None, **(plan.get("studio") or {})}
    return ProductionRunCreate(brand_id=brand_id, property_id=property_id, pipeline=plan["pipeline"], ai_mode="mock",
                               max_microcredits=max(1, int(plan.get("budget_microcredits") or 1)),
                               # Mission 39 lane E: the automation's provider pipeline selection
                               automation_id=automation_id,
                               language=wording.of_tag((plan.get("context_only") or {}).get("language")),
                               # Mission 39 lane J: the automation's EN/HI narration voice (consent re-checked)
                               narration_language=(plan.get("narration") or {}).get("language"),
                               narration_voice_id=(plan.get("narration") or {}).get("voice_id"),
                               # Mission 45: untrusted wishes about wording; ``brand_voice`` takes out what is none
                               wishes=((about.get("content_instructions") or {}).get("text") or "").strip() or None,
                               studio=studio if any(v is not None for v in studio.values()) else None,
                               # Mission 43: the topic from the brand's approved knowledge, when configured
                               **({"topic_source": "knowledge", "on_no_topic": ts["on_no_topic"],
                                   "min_topic_score": ts["min_score"]} if ts else {}),
                               **({"topic": plan["topic_hint"]} if plan.get("topic_hint") else {}))


class RunBusy(Exception):
    """Another process still works on this production run: try again later, the run is neither failed nor finished."""


def make_production_executor(svc: Any, app: Any, forward: dict[str, str], correlation_id: str | None = None):
    from brain_nexus.agents.central_brain.production_b9c import ProductionCoordinator, ProductionError
    from brain_nexus.core.spending_budgets import WAIT, WAITING, SpendingBudgets, waits_for_money
    from brain_nexus.core.work_control import PAUSED
    from brain_nexus.media.client_spending import ClientSpending

    def run(p: Principal, plan: dict[str, Any], run_row: dict[str, Any]) -> dict[str, Any]:
        from brain_nexus.agents.central_brain import wording

        try:
            wording.of_tag((plan.get("context_only") or {}).get("language"))
        except ValueError as e:
            return {"run_status": "FAILED", "error_code": "LANGUAGE_UNSUPPORTED", "error": str(e)}
        body = run_create(plan, brand_id=run_row["brand_id"], property_id=run_row.get("property_id"),
                          automation_id=str(run_row["automation_id"]) if run_row.get("automation_id") else None,
                          account_id=run_row.get("account_id"))
        give_back_earlier(svc, p, run_row)
        coord = ProductionCoordinator(svc, app, forward)
        key, cid = f"automation:{run_row['run_id']}", correlation_id or str(run_row["run_id"])
        paid, simulated = None, []
        try:
            before = paid_before(svc, p, key)
            if before is None:
                paid, simulated, planned = ClientSpending(svc).automatic(p, body, str(run_row.get("trigger") or ""))
                if paid is None and waits_for_money(x["code"] for x in simulated):  # Mission 47: a limit is reached, nothing else is missing
                    SpendingBudgets(svc.db, svc.settings).wait(run_row, body.pipeline, planned, [
                        x["code"] + (f":{x['provider_id']}" if x["provider_id"] else "") for x in simulated])
                    return {"run_status": "RUNNING", "waiting_for": {"stage": "budget", "code": WAIT, "message": WAITING}}
                if paid is not None:
                    most = sum(paid.planned.values())
                    body = body.model_copy(update={"ai_mode": "real", "ai_scope": "script", "max_microcredits": most})
                created, view = coord.start(p, body, key, cid, durable=paid is not None, paid=paid)
            else:
                created, view = False, coord.view(before)
                if before["status"] == "RECEIVED":  # the worker died before the money was set aside: nothing was ordered
                    return {"run_id": view["run_id"], "run_status": "FAILED", "error_code": "CLIENT_RUN_NOT_APPROVED", "paid": True,
                            "error": "the run stopped before its money was set aside; nothing was ordered"}
            if paid is not None or before is not None:
                view = wait_for_generation(coord, p, view)
            elif not created and view["run_status"] in OPEN:  # its worker died: go on with it
                view = coord.view(coord.carry_out(p, coord._row(p, view["run_id"]), repeated=False))
        except ProductionError as e:
            if e.code == "RUN_BUSY":
                raise RunBusy(e.message) from None
            if e.code == PAUSED:  # Mission 45: stopped between the queue and here
                return {"run_status": "RUNNING", "waiting_for": {"stage": "paused", "code": PAUSED}}
            return {"run_status": "FAILED", "error_code": e.code, "error": e.message}
        return {"run_id": view["run_id"], "run_status": view["run_status"], "pipeline": view["pipeline"],
                "topic": view.get("topic"),
                "waiting_for": view.get("waiting_for"), "published": False, **went_on(view), **held_by(view),
                **({"simulated_because": simulated} if simulated else {}),
                **({"paid": True} if paid is not None or before is not None else {})}
    return run


def held_by(view: dict[str, Any]) -> dict[str, Any]:
    """Mission 48: the code of what held the piece, so that its schedule can say it too."""
    code = next((e["code"] for s in view.get("stages") or [] if s.get("status") == "HELD" and (e := s.get("error")) and e.get("code")), None)
    return {"held_by": code} if code else {}


def went_on(view: dict[str, Any]) -> dict[str, Any]:
    """Mission 47: the checked piece went on without an individual person (``core.ai_governance``): nobody is waited for."""
    said = next(((s.get("evidence") or {}).get("ai_review") or {} for s in view.get("stages") or [] if s.get("key") == "approval"), {})
    on = said.get("goes_on") is True and view["run_status"] == "AWAITING_EVIDENCE"
    return {"routine": {"case_id": said["case_id"], "rehearsal": bool(said.get("rehearsal"))}} if on else {}


def _start_of(key: str) -> str:
    """The key of the first attempt: a retry by hand and an automatic one each add their own ending to it."""
    return re.sub(r"(?::(?:retry|auto):\d+)+$", "", key)


def give_back_earlier(svc: Any, p: Principal, run_row: dict[str, Any]) -> list[str]:
    """Mission 46: before a further attempt begins, what the ended attempts before it still hold is given back: their place
    and subject in the calendar and their open approval. Otherwise the new attempt is held by its own predecessor
    (TOPIC_ALREADY_PLANNED). Untouched: an approved piece, a real run that is still open (its orders are paid for), and an entry
    that another version uses, e.g. one a person edited. Returns the entries given back; a repeated call finds none."""
    from sqlalchemy import text

    from brain_nexus.core import takeover
    from brain_nexus.publishing.calendar import CalendarError, CalendarStore

    n, key = int(run_row.get("attempt") or 1), str(run_row.get("idempotency_key") or "")
    if n < 2 or not key or not run_row.get("automation_id"):
        return []
    tid, brand, run_id = p.scope.tenant_id, run_row["brand_id"], str(run_row["run_id"])
    why, freed = f"attempt {n} of the same automation run takes its place", []
    with svc.db.scoped(tid, brand) as conn:
        found = [dict(x) for x in conn.execute(text(
            "SELECT a.idempotency_key AS key, b.execution_id, b.result->'state'->'entry'->>'entry_id' AS entry,"
            " coalesce(b.result->'state'->>'approval_id', CAST(c.approval_id AS text)) AS approval FROM automation_runs a"
            " JOIN brain_executions b ON b.tenant_id=a.tenant_id"
            " AND b.idempotency_key='production-b9c:automation:' || CAST(a.run_id AS text) JOIN content_calendar_entries c"
            " ON c.tenant_id=a.tenant_id AND CAST(c.entry_id AS text)=b.result->'state'->'entry'->>'entry_id'"
            " WHERE a.tenant_id=:t AND a.brand_id=:b AND a.automation_id=CAST(:a AS uuid) AND a.attempt < :n"
            " AND a.status IN ('failed', 'held') AND starts_with(a.idempotency_key, :k)"
            " AND NOT (b.status='RUNNING' AND b.objective->>'ai_mode'='real')"),
            {"t": tid, "b": brand, "a": str(run_row["automation_id"]), "n": n, "k": _start_of(key)}).mappings()
            if _start_of(str(x["key"])) == _start_of(key)]
        for x in found:
            kept = conn.execute(text(
                "SELECT EXISTS (SELECT 1 FROM approvals WHERE tenant_id=:t AND CAST(approval_id AS text)=:a AND decision='GO')"
                " OR EXISTS (SELECT 1 FROM ai_routine_releases WHERE tenant_id=:t AND CAST(approval_id AS text)=:a)"
                " OR EXISTS (SELECT 1 FROM brain_executions WHERE tenant_id=:t AND execution_id<>:e"
                " AND result->'state'->'entry'->>'entry_id'=:c)"),
                {"t": tid, "a": x["approval"], "e": x["execution_id"], "c": x["entry"]}).scalar()
            if not kept:
                takeover.revoke_pending(conn, x["approval"], p.actor_id, why)
                freed.append(x["entry"])
    out = []
    for entry in freed:
        try:
            CalendarStore(svc.db, svc.settings).cancel_entry(tid, brand, entry, actor=p.actor_id, reason=why, correlation_id=run_id)
            out.append(entry)
        except CalendarError:
            pass  # given back already, or it went out
    return out


def paid_before(svc: Any, p: Principal, key: str) -> dict[str, Any] | None:
    """The real run this automation run already started, if any: a second attempt follows it and never starts another."""
    from sqlalchemy import text

    t, b = p.scope.tenant_id, p.scope.brand_id
    with svc.db.scoped(t, b) as conn:
        eid = conn.execute(text("SELECT execution_id FROM brain_executions WHERE tenant_id=:t AND idempotency_key=:k AND"
                                " objective->>'ai_mode' = 'real'"), {"t": t, "k": f"production-b9c:{key}"}).scalar()
    return None if eid is None else svc.brain.store.get(t, b, str(eid))


def wait_for_generation(coord: Any, p: Principal, view: dict[str, Any]) -> dict[str, Any]:
    """The run as the generation worker leaves it. ``RunBusy`` when it takes longer than one attempt may."""
    end = time.monotonic() + PAID_WAIT_S
    while view["run_status"] in OPEN and not view.get("waiting_for"):
        if time.monotonic() > end:
            raise RunBusy("the generation worker still works on this run")
        time.sleep(PAID_LOOK_S)
        view = coord.get(p, view["run_id"])
    return view


@contextmanager
def runner_executor(svc: Any, app: Any, principal: Principal, correlation_id: str | None = None) -> Iterator[Any]:
    """Executor bound to a live ``automation_runner`` workload session (worker side only)."""
    from brain_nexus.workflows.automation.runner_identity import runner_session

    with runner_session(principal) as authorization:
        yield make_production_executor(svc, app, {"authorization": authorization}, correlation_id)


__all__ = ["RunBusy", "give_back_earlier", "make_production_executor", "run_create", "runner_executor"]
