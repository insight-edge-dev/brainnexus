"""Test support (Mission 46), not a test module: one person with an account of the platform and one in the team of a client."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import text

OP = "platform-operator"


@contextmanager
def one_person(admin_engine: Any, platform_actor: str, tenant: str, team_actor: str) -> Iterator[str]:
    """Both accounts belong to one sign-in while the block runs."""
    with admin_engine.begin() as conn:
        uid = str(conn.execute(text("INSERT INTO users (issuer, subject) VALUES ('m46-second', :s) RETURNING user_id"), {"s": uuid.uuid4().hex}).scalar_one())
        for t, a, r in ((OP, platform_actor, "platform_admin"), (tenant, team_actor, "sandbox_approver")):
            conn.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, actor_id, roles, kind, created_by)"
                              " VALUES (:u, :t, :a, ARRAY[:r], 'internal', 'm46')"), {"u": uid, "t": t, "a": a, "r": r})
    try:
        yield uid
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text("DELETE FROM tenant_memberships WHERE user_id = CAST(:u AS uuid)"), {"u": uid})
