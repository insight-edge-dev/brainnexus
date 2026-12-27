"""What the team says about the work of a role, measured against its two examples (Mission 45, TR08-04). Migration 0102.

An evaluation belongs to one **scope**: a brand (also about one run of it), a whole client, or the platform. It says whether the work was
like the good or like the bad example, and why. It is feedback of the people who work with the roles, never the judgement of an
independent person (``core.role_judgements``), and it is counted apart.

It changes nothing by itself. A brand's words about a run join the other feedback of that brand (``memory.feedback_learning``); only what
a person makes a proposal of, and another person approves, reaches the next pieces. Evaluations of one client are never shown to another.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.role_examples import EXAMPLES, digest
from brain_nexus.config.settings import Settings
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.client_read import is_reader, is_whole_client
from brain_nexus.core.clients import CLIENT_ADMIN_ROLE, ClientError, claim, is_platform_admin, operator_tenant, require_platform_admin, row
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.taxonomy import audit_event
from brain_nexus.infra.db import Database

OUTCOMES = {"like_good": "Like the good example", "like_bad": "Like the bad example", "unclear": "Hard to say"}
WHO = frozenset({"brand_editor", "publisher", "approver", CLIENT_ADMIN_ROLE})
SHOWN = 20
COLS = "role_id, scope, example_sha256, outcome, note, execution_id, practice, given_by, given_at"


def scopes(p: Principal) -> list[str]:
    """For whom this person may say something."""
    if not p.human or is_client(p):
        return []
    if is_platform_admin(p) or is_reader(p):  # the reading view of a client belongs to a platform administrator
        return ["platform"]
    return [*(["brand"] if p.roles & WHO else []), *(["client"] if CLIENT_ADMIN_ROLE in p.roles and is_whole_client(p) else [])]


def of_roles(db: Database, tenant: str | None, brand: str | None) -> dict[str, list[dict[str, Any]]]:
    """Everything said for this brand, its client and the platform, newest first."""
    rows: list[dict[str, Any]] = []
    for t, b in ((tenant, brand), (operator_tenant(), None)):
        if t is not None:
            with db.scoped(t, b) as conn:
                rows += [row(r) for r in conn.execute(text(f"SELECT {COLS} FROM role_evaluations WHERE tenant_id = :t ORDER BY seq DESC LIMIT 2000"), {"t": t}).mappings()]
    out: dict[str, list[dict[str, Any]]] = {}
    for r in sorted(rows, key=lambda r: r["given_at"], reverse=True):
        out.setdefault(r["role_id"], []).append(r)
    return out


def summary(rows: list[dict[str, Any]], sha: str, platform: bool) -> dict[str, Any]:
    """Only what was said about the present wording is counted; a person who said it twice about the same work counts once."""
    last: dict[tuple[Any, ...], str] = {}
    for r in rows:
        if r["example_sha256"] == sha:
            last.setdefault((r["given_by"], r["scope"], r["execution_id"]), r["outcome"])
    n = list(last.values())
    return {"evaluations": [{**{k: v for k, v in r.items() if k not in ("role_id", "example_sha256")}, "outcome_text": OUTCOMES[r["outcome"]],
                             "given_by": r["given_by"] if platform or r["scope"] != "platform" else None,  # who of the platform said it: for the platform only
                             "same_wording": r["example_sha256"] == sha} for r in rows[:SHOWN]], "like_good": n.count("like_good"), "like_bad": n.count("like_bad")}


def record(db: Database, settings: Settings, p: Principal, tenant: str | None, brand: str, role_id: str, *, scope: str, example_sha256: str, outcome: str,
           note: str, execution_id: str | None) -> None:
    if scope == "platform":
        require_platform_admin(p)
    elif scope not in scopes(p):
        raise ClientError(403, "FORBIDDEN", "an editor, a publisher, an approver or an administrator of the client says it for a brand; only an administrator"
                                            " of the whole client says it for the client")
    if role_id not in EXAMPLES:
        raise ClientError(404, "NOT_FOUND", "there is no such role")
    if example_sha256 != digest(role_id):
        raise ClientError(409, "WORDING_CHANGED", "the examples of this role changed; read them again")
    if execution_id and scope != "brand":
        raise ClientError(422, "VALIDATION_FAILED", "a run belongs to one brand")
    note = " ".join(note.split())
    if len(note) < 5:
        raise ClientError(422, "VALIDATION_FAILED", "say in a few words why")
    if secret_kinds(note):
        raise ClientError(422, "SECRET_REFUSED", "the text looks like a password or a key; do not write one here")
    t, b, new, practice = tenant or operator_tenant(), brand if scope == "brand" else None, str(uuid.uuid4()), False
    with db.scoped(t, b) as conn:
        if scope == "platform":
            claim(conn, t, platform=True)
        if execution_id:
            r = conn.execute(text(
                "SELECT NOT coalesce(jsonb_path_exists(e.result, '$.stages[*].provenance.kind ? (@ == \"real\")'), false) FROM brain_executions e WHERE e.execution_id ="
                " CAST(:e AS uuid) AND e.tenant_id = :t AND e.brand_id = :b AND EXISTS (SELECT 1 FROM run_contexts c WHERE c.role_id = :r AND"
                " c.execution_id::text IN (e.execution_id::text, e.result -> 'state' -> 'run' ->> 'execution_id'))"), {"e": execution_id, "t": t, "b": b, "r": role_id}).first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "this role did not work in such a run of the brand")
            practice = bool(r[0])
        conn.execute(text(
            "INSERT INTO role_evaluations (evaluation_id, tenant_id, brand_id, scope, role_id, example_sha256, execution_id, outcome, note, practice, given_by) VALUES"
            " (CAST(:i AS uuid), :t, :b, :s, :r, :h, CAST(:e AS uuid), :o, :n, :p, :by)"),
            {"i": new, "t": t, "b": b, "s": scope, "r": role_id, "h": example_sha256, "e": execution_id, "o": outcome, "n": note, "p": practice, "by": p.actor_id})
        audit_event(conn, settings, tenant=t, actor=p.actor_id, event_type="role_evaluation.recorded", ref=new,
                    detail={"role_id": role_id, "scope": scope, "brand_id": b, "execution_id": execution_id, "outcome": outcome, "effect": "NONE"})


__all__ = ["OUTCOMES", "of_roles", "record", "scopes", "summary"]
