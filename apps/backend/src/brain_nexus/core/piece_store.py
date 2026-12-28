"""Who may read and who may change the records that belong to a piece (Mission 45): one rule for the passport, related content,
corrections, native versions and ratings.

Reading follows ``ContentCenter``: the client's own people (a viewer included), and a platform administrator who names the
client; every platform read is audited. Changing needs a person of the client's own team with one of the named roles. A platform
administrator, a client viewer and a workload never change anything here.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.approval_decision import human_key, is_workload
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientStore, is_platform_admin
from brain_nexus.core.content_items import AUTHOR_ROLES, ContentCenter, ContentError

NATIVE_ID = re.compile(r"^nv-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$")
TEAM = frozenset({*AUTHOR_ROLES, "sandbox_approver", "financial_reviewer"})


@dataclass(frozen=True)
class Piece:
    tid: str
    brand: str
    cid: str
    version: int
    runs: tuple[str, ...]     # the production runs of its versions, oldest first ("" where a version never had one)
    summary: dict[str, Any]
    not_theirs: str | None = None  # Mission 46: why somebody limited to one property may not change it


class PieceStore:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings
        self.center = ContentCenter(db, settings)

    # ---- who ----------------------------------------------------------------------------------------------------------
    def reads(self, p: Principal, content_id: str, tenant_id: str | None = None) -> Piece:
        d, cid, versions, summary = self.center._resolve(p, tenant_id, content_id)
        if summary["brand_id"] is None:
            raise ContentError(409, "NO_BRAND", "this item has no brand")
        self.center._audit(p, "platform.content.viewed", {"client": d.tid, "content_id": cid})
        return Piece(d.tid, summary["brand_id"], cid, len(versions),
                     tuple(str(v.prun["execution_id"]) if v.prun else "" for v in versions), summary,
                     self.center.not_theirs(p, d, versions))

    @staticmethod
    def may(p: Principal, roles: frozenset[str] = AUTHOR_ROLES, *, person: bool = True) -> str | None:
        """Why this person may not change these records; ``None``: they may."""
        if is_platform_admin(p):
            return "A platform administrator reads client content. Only the client's own team changes it."
        if is_client(p):
            return "Client viewer accounts are read-only."
        if is_workload(p) or (person and not p.human):
            return "Only a person signed in with an own account can do this."
        if not p.roles & roles:
            return "Your account does not have the role for this."
        return None

    def acts(self, p: Principal, content_id: str, roles: frozenset[str] = AUTHOR_ROLES) -> Piece:
        self.require(p, roles)
        return self.own(self.reads(p, content_id))

    @staticmethod
    def own(it: Piece) -> Piece:
        if it.not_theirs is not None:
            raise ContentError(403, "SCOPE_DENIED", it.not_theirs)
        return it

    def require(self, p: Principal, roles: frozenset[str] = AUTHOR_ROLES) -> None:
        if (why := self.may(p, roles)) is not None:
            raise ContentError(403, "FORBIDDEN", why)

    def brand(self, p: Principal, brand_id: str | None, tenant_id: str | None = None) -> tuple[str, str]:
        """``(client, brand)`` for a page about one brand; an unknown or foreign brand is not found."""
        (tid, own), = self.center.scopes(p, tenant_id)
        if own is not None and brand_id not in (None, own):
            raise ContentError(404, "NOT_FOUND", "brand not found")
        with self.db.scoped(tid) as conn:
            _, brands = self.center._names(conn, tid, brand_id or own)
        name = brand_id or own or (next(iter(brands)) if len(brands) == 1 else None)
        if name is None:
            raise ContentError(422, "BRAND_REQUIRED", "choose a brand")
        self.center._audit(p, "platform.content.viewed", {"client": tid, "brand_id": name})
        return tid, name

    def key(self, conn: Connection, tid: str, p: Principal) -> str:
        return human_key(conn, tid, p.actor_id, getattr(p, "user_id", None))

    def audit(self, conn: Connection, p: Principal, tid: str, brand: str | None, event: str, ref: str, detail: dict[str, Any]) -> None:
        ClientStore(self.db, self.settings)._audit(conn, tid, p.actor_id, event, ref, detail, brand=brand)


# ---- records of an item on an open connection ----------------------------------------------------------------------------
def runs_of(conn: Connection, tenant: str, brand: str, content_id: str) -> list[dict[str, Any]]:
    """The production runs of an item, newest first: ``{run_id, approval_id, pipeline, title, created_at}``."""
    from brain_nexus.core.content_items import AUTOMATION_PREFIX

    return [dict(r) for r in conn.execute(text(
        "WITH first AS (SELECT idempotency_key FROM automation_runs WHERE tenant_id = :t AND 'ar-' || run_id::text = :c),"
        " chain AS (SELECT run_id::text AS id, detail->'result'->>'run_id' AS made FROM automation_runs WHERE tenant_id = :t AND"
        "  split_part(split_part(idempotency_key, ':retry:', 1), ':auto:', 1) IN (SELECT idempotency_key FROM first)),"
        " again AS (SELECT new_run_id FROM content_revisions WHERE tenant_id = :t AND content_id = :c AND"
        "  kind IN ('regeneration', 'manual_edit'))"
        " SELECT execution_id::text AS run_id, result->'state'->>'approval_id' AS approval_id, objective->>'pipeline' AS pipeline,"
        " coalesce(result->'state'->>'title', objective->>'topic') AS title, created_at FROM brain_executions WHERE tenant_id = :t"
        " AND brand_id = :b AND objective->>'kind' = 'production_run_b9c' AND NOT (objective ? 'test') AND ('pr-' ||"
        " execution_id::text = :c OR execution_id IN (SELECT new_run_id FROM again) OR execution_id::text IN (SELECT made FROM"
        " chain) OR idempotency_key IN (SELECT CAST(:p AS text) || id FROM chain)) ORDER BY created_at DESC"),
        {"t": tenant, "b": brand, "c": content_id, "p": AUTOMATION_PREFIX}).mappings()]


def approvals_of(conn: Connection, tenant: str, brand: str, content_id: str) -> list[str]:
    """Every approval that is about this piece: those of its runs, or those of a native version."""
    if m := NATIVE_ID.match(content_id):
        return [str(x) for x in conn.execute(text(
            "SELECT approval_id FROM approvals WHERE tenant_id = :t AND brand_id = :b AND subject_ref LIKE :s"),
            {"t": tenant, "b": brand, "s": f"native:{m.group(1)}:%"}).scalars()]
    return [r["approval_id"] for r in runs_of(conn, tenant, brand, content_id) if r["approval_id"]]


def uid(v: Any, what: str = "record") -> uuid.UUID:
    try:
        return uuid.UUID(str(v))
    except ValueError:
        raise ContentError(404, "NOT_FOUND", f"{what} not found") from None


__all__ = ["NATIVE_ID", "Piece", "PieceStore", "TEAM", "approvals_of", "runs_of", "uid"]
