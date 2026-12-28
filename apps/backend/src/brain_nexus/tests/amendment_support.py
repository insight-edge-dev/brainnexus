"""Parts of the amendment in force for a test, in the throwaway database only (Mission 47). Not a test module; digest and people are invented.

``with parts_in_force(admin_engine, 1, 4):`` writes a decision, both reviews and the evidence as the owner of the test database, and takes them away."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import text

from brain_nexus.core.amendment_evidence import EVIDENCE
from brain_nexus.core.clients import operator_tenant
from brain_nexus.tests.conftest import TEST_DB_NAME

DOCUMENT = hashlib.sha256(b"an invented amendment for tests").hexdigest()


def forget(conn: Any) -> None:
    if conn.execute(text("SELECT to_regclass('amendment_acceptances')")).scalar():
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("DELETE FROM amendment_acceptances"))
        conn.execute(text("SET LOCAL session_replication_role = origin"))


def add(conn: Any, **v: Any) -> Any:
    r = {"tenant_id": operator_tenant(), "document_sha256": DOCUMENT, "decision_sha256": "0" * 64, "statement": "only for a test", "signed_in": True, **v}
    return conn.execute(text(f"INSERT INTO amendment_acceptances ({', '.join(r)}) VALUES (" + ", ".join(f"CAST(:{k} AS jsonb)" if k in ("parts", "evidence") else f":{k}" for k in r)
                             + ") RETURNING seq, decision_sha256"), r).one()


def pieces(part: int, **over: Any) -> str:
    return json.dumps([{"item": i, "source": "release", "reference": "an invented run", "digest": "c" * 64, "simulated": False, **over} for i in EVIDENCE[part]])


REVIEWS = ("standing_roles", "ai_release_reviews", "ai_release_changes", "ai_release_reports", "ai_piece_listenings", "ai_routine_releases", "ai_verdicts", "ai_review_cases", "ai_review_settings", "compliance_policy_events", "compliance_policies")


def forget_reviews(conn: Any) -> None:
    """The AI reviews of the test clients: 0129 rightly refuses to drop them, and the round trips of older migrations are about their own guards."""
    for t in REVIEWS:
        if conn.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar():
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text(f"DELETE FROM {t}"))
            conn.execute(text("SET LOCAL session_replication_role = origin"))


@contextmanager
def parts_in_force(engine: Any, *parts: int) -> Iterator[None]:
    op = operator_tenant()
    with engine.begin() as c:
        assert c.execute(text("SELECT current_database()")).scalar() == TEST_DB_NAME
        forget(c)
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'platform') ON CONFLICT DO NOTHING"), {"t": op})
        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": op})
        fay = {"person_name": "Fay Founder", "actor_id": "t-founder", "user_id": "u1"}
        d = add(c, kind="DECISION", parts=json.dumps({str(n): True for n in parts}), l00_actor="t-lead", l06_actor="t-independent", **fay)
        about = {"decision_seq": d[0], "decision_sha256": d[1], "remarks": "for a test"}
        add(c, kind="REVIEW", review_role="L00", result="ACCEPTED", person_name="Lea Lead", actor_id="t-lead", user_id="u2", **about)
        add(c, kind="REVIEW", review_role="L06", result="ACCEPTED", person_name="Ina Independent", actor_id="t-independent", user_id="u3", **about)
        for n in parts:
            add(c, kind="EVIDENCE", part=n, evidence=pieces(n), **fay, **about)
    try:
        yield
    finally:
        with engine.begin() as c:
            forget(c)


__all__ = ["DOCUMENT", "add", "forget", "forget_reviews", "parts_in_force", "pieces"]
