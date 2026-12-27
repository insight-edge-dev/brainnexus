"""With which model a prompt version was tested (Mission 45, C101/O54).

A version is written and checked for one exact model. When the model behind a task changes, the version is not used with the
new one before somebody tested it again; until then the fixed rules of the task answer alone. The name comes from the
configured route of the task, the same one a real call takes. Without a configured model (practice) nothing is held back.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text


def configured(tenant: str, brand: str | None, task_kind: str) -> str | None:
    """The exact model name a real call of this task would use now; None: no model is set up for it."""
    from brain_nexus.agents.central_brain.intelligence.base import task_purpose
    from brain_nexus.connectors import staging_eval as se
    from brain_nexus.connectors.provider_types import Complexity, Operation

    purpose = task_purpose(task_kind)
    if purpose is None:
        return None
    data, problem = se.load_provider_config()
    if data is None or problem:
        return None
    return se.route_for(data, se.probe_request(tenant, brand, Operation.STRUCTURED, Complexity.STANDARD, purpose))[0]


def tested(conn: Any, execution_id: str) -> dict[str, list[str]]:
    """task -> the models this version passed its checks for."""
    out: dict[str, list[str]] = {}
    for k, m in conn.execute(text("SELECT DISTINCT task_kind, model_id FROM prompt_model_tests WHERE execution_id = CAST(:e AS uuid) AND passed AND model_id"
                                  " IS NOT NULL ORDER BY 1, 2"), {"e": execution_id}).all():
        out.setdefault(k, []).append(m)
    return out


def fits(conn: Any, tenant: str, brand: str, execution_id: str, task_kind: str) -> bool:
    now = configured(tenant, brand, task_kind)
    return now is None or now in tested(conn, execution_id).get(task_kind, [])


def state(conn: Any, tenant: str, brand: str, execution_id: str, tasks: list[str]) -> list[dict[str, Any]]:
    """For the page: each task with the model of now and those it was tested with."""
    got = tested(conn, execution_id)
    return [{"task_kind": k, "model_now": (now := configured(tenant, brand, k)), "tested_with": got.get(k, []), "test_needed": now is not None and now not in got.get(k, [])}
            for k in tasks]


def record(conn: Any, tenant: str, brand: str, execution_id: str, version_id: str, models: dict[str, str | None], *, passed: bool, detail: dict[str, Any],
           actor: str) -> None:
    for k, m in models.items():
        conn.execute(text("INSERT INTO prompt_model_tests (test_id, tenant_id, brand_id, execution_id, version_id, task_kind, model_id, passed, detail, tested_by)"
                          " VALUES (:i, :t, :b, CAST(:e AS uuid), :v, :k, :m, :p, CAST(:d AS jsonb), :a)"),
                     {"i": uuid.uuid4(), "t": tenant, "b": brand, "e": execution_id, "v": version_id, "k": k, "m": m, "p": passed, "d": json.dumps(detail, default=str),
                      "a": actor})


__all__ = ["configured", "fits", "record", "state", "tested"]
