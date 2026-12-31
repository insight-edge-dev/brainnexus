"""A sandbox test of a workflow definition that is not published, or not even saved (Mission 44; beyond RC4; sandbox).

``AutomationStore.test_version`` tests a *saved* version: its run waits for an approval like any other. This tests the
definition as it stands in the editor. It is one production run with the trigger ``test``:

* the definition passes the same validation and the same guards as a real run (client, brand, takeover, owner OFF,
  budgets) and is refused with its issues; nothing of it is saved, approved, scheduled or started afterwards;
* mock providers only, whatever the definition asks for, under its own budget and ``BN_TEST_RUN_MAX_MICROCREDITS``;
* isolated from the client: no calendar slot or topic is taken, its approvals are revoked as they are created, brand
  memory and the content lists do not see it, and the client portal does not show it. The rendered files are ordinary
  synthetic assets of the brand's media library.

At most ``BN_TEST_RUN_MAX_ACTIVE`` tests of a client run at a time. The limit travels with the test and the database
checks it again under a lock per client when the run is stored (migration 0054), so two that start together cannot both
take the last place.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import replace
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain.brand_voice import house_language
from brain_nexus.core import takeover as TK
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, target_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.workflows.automation import definition as D
from brain_nexus.workflows.automation import routing as R
from brain_nexus.workflows.automation import topic_queue

KEY = "draft-test:"


def _limit(name: str, default: int, high: int) -> int:
    try:
        return max(1, min(high, int(os.environ.get(name) or default)))
    except ValueError:
        return default


def _topic(topic: str | None) -> str | None:
    from brain_nexus.core.redaction import secret_kinds
    from brain_nexus.sandbox.intelligence_collect import instruction_like_text

    if topic is None:
        return None
    topic = " ".join("".join(ch if ord(ch) >= 32 else " " for ch in topic).split())
    if not 3 <= len(topic) <= 200:
        raise ClientError(422, "VALIDATION_FAILED", "topic must be 3-200 characters")
    if secret_kinds(topic) or instruction_like_text(topic):
        raise ClientError(422, "TOPIC_REFUSED", "the topic looks like a credential or like instructions to a model")
    return topic


def _prior(conn: Any, tid: str, idem: str) -> Any:
    return conn.execute(text(
        "SELECT execution_id, actor_id, brand_id, objective->'test' AS test FROM brain_executions WHERE tenant_id=:t AND"
        " idempotency_key=:k"), {"t": tid, "k": f"production-b9c:{KEY}{idem}"}).mappings().first()


def start(store: Any, coordinator: Any, p: Principal, tenant_id: str | None, body: dict[str, Any], idem: str,
          correlation_id: str) -> tuple[bool, dict[str, Any]]:
    """``body``: ``brand_id`` and either ``definition`` or ``automation_id`` with ``version``; optional ``topic``.
    Returns (created, answer). The same key with the same input returns the same test."""
    from brain_nexus.agents.central_brain.production_b9c import ProductionError
    from brain_nexus.core.client_read import own_brand
    from brain_nexus.workflows.automation.execution import run_create

    tid, brand, aid = target_tenant(p, tenant_id), body["brand_id"], body.get("automation_id")
    store._author(p, tid, brand)
    if store._who_executes(p, tid, brand, coordinator)[1]:  # owner or manager: accepted here, done by the worker
        p = (replace(p, scope=Scope(tenant_id=tid, brand_id=brand, property_id=None)) if is_platform_admin(p)
             else own_brand(store.db, p, brand))
    topic = _topic(body.get("topic"))
    asked = D.sha256({k: body.get(k) for k in ("brand_id", "definition", "automation_id", "version")} | {"topic": topic})
    with store.db.scoped(tid, brand) as conn:
        prior = _prior(conn, tid, idem)
        if prior is None:
            create, info, warnings = _prepare(store, conn, p, tid, brand, aid, body, topic, asked, run_create)
    if prior is not None:
        if (prior["test"] or {}).get("request_sha256") != asked or prior["actor_id"] != p.actor_id:
            raise ClientError(409, "IDEMPOTENCY_CONFLICT", "this key was used for another test")
        return False, answer(coordinator.get(p, str(prior["execution_id"])), [])
    try:
        created, view = coordinator.start(p, create, f"{KEY}{idem}", correlation_id, durable=True, test=info)
    except ProductionError as e:
        raise ClientError(e.status, e.code, e.message) from None
    except DBAPIError as e:
        if "TEST_LIMIT" not in str(e.orig):
            raise
        raise ClientError(429, "TEST_LIMIT", "wait for the client's running tests to end",
                          {"max_active_tests": info["max_active"]}) from None
    return created, answer(view, warnings)


def _prepare(store: Any, conn: Any, p: Principal, tid: str, brand: str, aid: str | None, body: dict[str, Any],
             topic: str | None, asked: str, run_create: Any) -> tuple[Any, dict[str, Any], list[dict[str, Any]]]:
    ClientStore.require_executable(conn, tid, synthetic_test=True, brand=brand)
    status = conn.execute(text("SELECT status FROM brands WHERE brand_id=:b"), {"b": brand}).scalar()
    if status != "active":
        raise ClientError(409, "BRAND_NOT_ACTIVE", f"brand is {status}")
    TK.ensure_row(conn, tid, brand)
    if TK.state(conn, tid, brand)["active"]:
        raise ClientError(409, TK.ACTIVE, "a human has taken manual control of this brand")
    version, defn = body.get("version"), body.get("definition")
    if aid is not None:
        a = store._automation(conn, tid, aid)
        if a["brand_id"] != brand:
            raise ClientError(404, "NOT_FOUND", "automation not found in this brand")
        if defn is None:
            defn = store._version(conn, aid, version)["definition"]
    store._toggle_guard(conn, tid, brand, aid or uuid.UUID(int=0))  # an OFF of the client, the brand or this automation
    store._account_scope(p, store._defn_accounts(defn))
    res = store._validate(conn, tid, brand, defn, aid)
    if not res["valid"]:
        raise ClientError(409, "VALIDATION_FAILED", "the definition has problems to fix first", {"issues": res["issues"]})
    lim = store._limits(conn, tid)
    cap = _limit("BN_TEST_RUN_MAX_MICROCREDITS", 5_000_000, 50_000_000)
    plan = D.compile_plan(defn, res)
    house_language(conn, tid, brand, defn, plan)
    ceiling = min(int(plan.get("budget_microcredits") or 1), cap)
    for chk in store._budget_checks(conn, tid, {"brand_id": brand, "automation_id": aid}, defn, ceiling, [], test=True,
                                    lim=lim):
        if not chk["fits"]:
            raise ClientError(chk["status"], chk["code"], chk["message"], chk["details"])
    most = _limit("BN_TEST_RUN_MAX_ACTIVE", 2, 20)
    active = conn.execute(text("SELECT count(*) FROM brain_executions WHERE tenant_id=:t AND objective ? 'test' AND"
                               " status IN ('RECEIVED','PLANNED','RUNNING')"), {"t": tid}).scalar_one()
    if active >= most:
        raise ClientError(429, "TEST_LIMIT", "wait for the client's running tests to end", {"max_active_tests": most})
    routed = R.route(plan, trigger="test")
    if routed.get("hold"):
        raise ClientError(409, "ROUTED_TO_HOLD", f"the routing rule {plan['routing']['rule']!r} holds a test run for a person")
    if topic is not None:
        plan["topic_hint"] = topic
        plan.pop("topic_selection", None)
    elif plan.get("topic_from") == "queue":  # Mission 48: the next approved subject is only looked at
        of = aid or str(uuid.UUID(int=0))
        found, _ = topic_queue.pick(conn, tid, brand, of, pipeline=plan["pipeline"], language=plan["context_only"]["language"], properties=None, peek=True)
        if found is None and not plan.get("topic_hint"):
            raise ClientError(409, topic_queue.NO_TOPIC, topic_queue.why_none(conn, tid, brand, of))
        plan["topic_hint"] = found["subject"] if found else plan["topic_hint"]
    elif plan.get("topic_rotation"):
        plan["topic_hint"] = plan["topic_rotation"][0]
    plan["budget_microcredits"] = ceiling
    prop = conn.execute(text("SELECT property_id FROM properties WHERE tenant_id=:t AND brand_id=:b ORDER BY property_id"
                             " LIMIT 1"), {"t": tid, "b": brand}).scalar()
    try:
        create = run_create(plan, brand_id=brand, property_id=prop)
    except ValueError as e:
        raise ClientError(409, "LANGUAGE_UNSUPPORTED", str(e)) from None
    info = {"trigger": "test", "request_sha256": asked, "definition_sha256": plan["definition_sha256"],
            "automation_id": aid, "version": version if body.get("definition") is None else None,
            "saved": body.get("definition") is None, "routing": plan.get("routing"),
            "ceiling_microcredits": ceiling, "max_active": most, "providers_requested": plan["providers"]["requested"]}
    return create, info, res["warnings"]


def answer(view: dict[str, Any], warnings: list[dict[str, Any]]) -> dict[str, Any]:
    t = view["test"] or {}
    return {"run_id": view["run_id"], "run_status": view["run_status"], "trigger": "test", "test_run": True,
            "brand_id": view["brand_id"], "pipeline": view["pipeline"], "topic": view["topic"],
            "language": view["language"], "definition_sha256": t.get("definition_sha256"),
            "automation_id": t.get("automation_id"), "version": t.get("version"), "routing": t.get("routing"),
            "ceiling_microcredits": t.get("ceiling_microcredits"), "warnings": warnings, "providers": "mock",
            "scheduled": False, "published": False, "synthetic": True}


__all__ = ["KEY", "answer", "start"]
