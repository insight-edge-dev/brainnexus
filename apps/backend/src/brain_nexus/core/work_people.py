"""Who can be given a piece of work, and who has it (Mission 45, T03/T15/T45; sandbox, pre-T00). Migration 0068.

``people``: the active, human, internal members of a client who may do the work, from the team list and the accounts.
``Assignments``: an approval, an incident, an alert, a held piece or a task belongs to one named person until a time. Giving
it to somebody else keeps the earlier entry. An assignment gives no right: whoever gets a decision still needs the role for
it, and is still refused when they made the piece.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.approval_decision import DECIDER_ROLES
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, ClientStore, claim, is_platform_admin, operator_tenant, row, target_tenant

WORK_ROLES = frozenset({"tenant_admin", "brand_editor", "publisher", "sandbox_approver", "financial_reviewer"})
NEEDED = {"approval": frozenset({"sandbox_approver", "financial_reviewer"}), "hold": WORK_ROLES, "task": WORK_ROLES,
          "incident": WORK_ROLES | {"platform_admin"}, "alert": WORK_ROLES | {"platform_admin"}}
COLS = ("assignment_id, tenant_id, brand_id, kind, ref, assignee, due_at, note, assigned_by, assigned_at, accepted_at,"
        " ended_at, ended_by, end_reason, outcome")
LONGEST = timedelta(days=90)


def people(conn: Connection, tenant: str, brand: str | None, roles: frozenset[str]) -> list[dict[str, Any]]:
    """Active people of the client with one of ``roles`` who may work for ``brand``. A member the team list has switched off
    is left out also when the account is still open."""
    return [dict(r) for r in conn.execute(text(
        "WITH team AS (SELECT actor_id, display_name AS name, roles, brand_id, status FROM client_team_members"
        " WHERE tenant_id=:t), acc AS (SELECT DISTINCT ON (m.actor_id) m.actor_id, m.roles, m.brand_id FROM"
        " tenant_memberships m WHERE m.tenant_id=:t AND m.active AND m.human AND m.kind='internal' AND"
        " (m.brand_id IS NULL OR CAST(:b AS text) IS NULL OR m.brand_id=:b) ORDER BY m.actor_id, m.created_at DESC)"
        " SELECT coalesce(team.actor_id, acc.actor_id) AS actor_id, coalesce(team.name, acc.actor_id) AS name,"
        " coalesce(team.roles, acc.roles) AS roles, coalesce(team.brand_id, acc.brand_id) AS brand_id"
        " FROM team FULL JOIN acc USING (actor_id) WHERE coalesce(team.status, 'active')='active'"
        " AND coalesce(team.roles, acc.roles) && CAST(:r AS text[])"
        " AND (CAST(:b AS text) IS NULL OR coalesce(team.brand_id, acc.brand_id) IS NULL OR"
        " coalesce(team.brand_id, acc.brand_id)=:b) ORDER BY 2, 1"),
        {"t": tenant, "b": brand, "r": sorted(roles)}).mappings()]


def deciding(db: Any, p: Principal, tenant: str | None, brand: str | None, *, may: bool,
             roles: frozenset[str] = DECIDER_ROLES) -> dict[str, Any]:
    """For a page that shows approvals, or another action that needs a role: whether this account may, which roles can, and
    how many of the team have one (not told to a client's reader, nor for several clients at once)."""
    n = None
    if tenant and not is_client(p):
        with db.scoped(tenant) as conn:
            claim(conn, tenant, platform=is_platform_admin(p))
            n = len(people(conn, tenant, brand, roles))
    return {"may_decide": may, "roles": sorted(roles, reverse=True), "people": n}


def person(conn: Connection, tenant: str, brand: str | None, roles: frozenset[str], actor_id: str) -> dict[str, Any]:
    found = next((x for x in people(conn, tenant, brand, roles) if x["actor_id"] == actor_id), None)
    if found is None:
        raise ClientError(409, "PERSON_NOT_AVAILABLE", "this person is not an active member of the team with the needed role")
    return found


def names(conn: Connection, tenant: str) -> dict[str, str]:
    return {r[0]: r[1] for r in conn.execute(text("SELECT actor_id, display_name FROM client_team_members WHERE tenant_id=:t"),
                                             {"t": tenant})}


def open_for(conn: Connection, tenant: str, kind: str, refs: list[str]) -> dict[str, dict[str, Any]]:
    called = names(conn, tenant)
    return {r["ref"]: {**row(r), "assignee_name": called.get(r["assignee"], r["assignee"])} for r in conn.execute(text(
        f"SELECT {COLS} FROM work_assignments WHERE tenant_id=:t AND kind=:k AND ref = ANY(:r) AND ended_at IS NULL"),
        {"t": tenant, "k": kind, "r": refs}).mappings()} if refs else {}


class Assignments:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    # ---- scope --------------------------------------------------------------------------------------------------------
    def _scope(self, p: Principal, tenant_id: str | None) -> str:
        if is_client(p) or not p.human:
            raise ClientError(403, "FORBIDDEN", "only people of the team hand out work")
        if is_platform_admin(p) and tenant_id in (None, operator_tenant()):
            return operator_tenant()
        return target_tenant(p, tenant_id)

    @staticmethod
    def _subject(conn: Connection, tenant: str, kind: str, ref: str) -> str | None:
        """The brand the work belongs to; 404 when it is not there (row security shows only this client's)."""
        if kind == "incident":
            table, col = "guardian_incidents", "incident_id"
        elif kind == "alert":
            table, col = "guardian_alerts", "alert_id"
        elif kind == "approval":
            table, col = "approvals", "approval_id"
        elif kind == "task" and ref.startswith("launch:"):  # the whole launch of a property has one person
            table, col, ref = "properties", "property_id", ref.removeprefix("launch:")
        elif kind == "task":
            table, col = "context_handoffs", "task_id"
        else:
            table, col = "content_index", "content_id"
        if conn.execute(text("SELECT to_regclass(:t)"), {"t": table}).scalar() is None:
            raise ClientError(404, "NOT_FOUND", "nothing of this kind is recorded here")
        r = conn.execute(text(f"SELECT brand_id FROM {table} WHERE tenant_id=:t AND {col}::text=:r"),
                         {"t": tenant, "r": ref}).first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "this work was not found")
        return r[0]

    def _open(self, conn: Connection, p: Principal, tenant: str, kind: str, ref: str) -> str | None:
        brand = self._subject(conn, tenant, kind, ref)
        if not is_platform_admin(p) and p.scope.brand_id not in (None, brand):
            raise ClientError(404, "NOT_FOUND", "this work was not found")
        return brand

    def _platform(self, p: Principal, kind: str) -> list[dict[str, Any]]:
        """The people who run the platform handle the incidents and alerts of every client. Only they see each other."""
        if kind not in ("incident", "alert") or not is_platform_admin(p):
            return []
        with self.db.scoped(operator_tenant()) as conn:
            return people(conn, operator_tenant(), None, frozenset({"platform_admin"}))

    # ---- reads ----------------------------------------------------------------------------------------------------------
    def who(self, p: Principal, kind: str, ref: str, tenant_id: str | None = None) -> dict[str, Any]:
        tid, own = self._scope(p, tenant_id), self._platform(p, kind)
        with self.db.scoped(tid) as conn:
            claim(conn, tid, platform=is_platform_admin(p))
            brand = self._open(conn, p, tid, kind, ref)
            called = {**{x["actor_id"]: x["name"] for x in own}, **names(conn, tid)}
            hist = [{**row(r), "assignee_name": called.get(r["assignee"], r["assignee"])} for r in conn.execute(text(
                f"SELECT {COLS} FROM work_assignments WHERE tenant_id=:t AND kind=:k AND ref=:r ORDER BY assigned_at DESC LIMIT 50"),
                {"t": tid, "k": kind, "r": ref}).mappings()]
            return {"kind": kind, "ref": ref, "current": next((h for h in hist if h["ended_at"] is None), None),
                    "history": [h for h in hist if h["ended_at"] is not None],
                    "people": [{k: x[k] for k in ("actor_id", "name", "roles")} for x in self._able(conn, tid, brand, kind, own)]}

    @staticmethod
    def _able(conn: Connection, tid: str, brand: str | None, kind: str, own: list[dict[str, Any]]) -> list[dict[str, Any]]:
        team = [] if own and tid == operator_tenant() else people(conn, tid, brand, NEEDED[kind])
        return [*own, *(x for x in team if x["actor_id"] not in {o["actor_id"] for o in own})]

    def mine(self, p: Principal) -> dict[str, Any]:
        """What the caller has. A platform administrator can have incidents and alerts of any client."""
        out: list[dict[str, Any]] = []
        for tid in (dict.fromkeys([operator_tenant(), *ClientStore(self.db, self.settings).tenant_ids()]) if is_platform_admin(p)
                    else [p.scope.tenant_id]):
            with self.db.scoped(tid) as conn:
                out += [row(r) for r in conn.execute(text(
                    f"SELECT {COLS} FROM work_assignments WHERE tenant_id=:t AND assignee=:a AND ended_at IS NULL"
                    " AND (CAST(:b AS text) IS NULL OR brand_id IS NULL OR brand_id=:b) ORDER BY due_at NULLS LAST, assigned_at"
                    " LIMIT 200"), {"t": tid, "a": p.actor_id, "b": p.scope.brand_id}).mappings()]
        return {"items": sorted(out, key=lambda x: (x["due_at"] is None, x["due_at"] or "", x["assigned_at"]))[:200]}

    # ---- writes ---------------------------------------------------------------------------------------------------------
    def assign(self, p: Principal, kind: str, ref: str, *, assignee: str, due_at: datetime | None, note: str | None,
               replaces: str | None, tenant_id: str | None = None) -> dict[str, Any]:
        """Give the work to a person. ``replaces``: the open assignment the caller saw (None: nobody had it)."""
        tid = self._scope(p, tenant_id)
        if not (is_platform_admin(p) or p.roles & WORK_ROLES):
            raise ClientError(403, "FORBIDDEN", "your role does not hand out work")
        now = datetime.now(timezone.utc)
        if due_at is not None:
            if due_at.tzinfo is None or not now < due_at <= now + LONGEST:
                raise ClientError(422, "VALIDATION_FAILED", "the time limit lies in the next 90 days")
        own = self._platform(p, kind)
        with self.db.scoped(tid) as conn:
            claim(conn, tid, platform=is_platform_admin(p))
            brand = self._open(conn, p, tid, kind, ref)
            if assignee not in {x["actor_id"] for x in self._able(conn, tid, brand, kind, own)}:
                raise ClientError(409, "PERSON_NOT_AVAILABLE", "this person is not an active member of the team with the needed role")
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('work:' || :t || :k || :r))"), {"t": tid, "k": kind, "r": ref})
            cur = conn.execute(text("SELECT assignment_id, assignee FROM work_assignments WHERE tenant_id=:t AND kind=:k AND"
                                    " ref=:r AND ended_at IS NULL"), {"t": tid, "k": kind, "r": ref}).first()
            if (str(cur[0]) if cur else None) != replaces:
                raise ClientError(409, "ASSIGNMENT_CHANGED", "somebody else changed this in the meantime",
                                  {"assignee": cur[1] if cur else None})
            if cur and cur[1] == assignee and due_at is None and not note:
                raise ClientError(409, "ALREADY_ASSIGNED", "this person has it already")
            if cur:
                self._end(conn, str(cur[0]), p, "reassigned", note)
            aid = conn.execute(text(
                "INSERT INTO work_assignments (tenant_id, brand_id, kind, ref, assignee, due_at, note, assigned_by, accepted_at)"
                " VALUES (:t, :b, :k, :r, :a, :d, :n, :by, CASE WHEN CAST(:a AS text) = CAST(:by AS text) THEN"
                " clock_timestamp() END) RETURNING assignment_id"),
                {"t": tid, "b": brand, "k": kind, "r": ref, "a": assignee, "d": due_at, "n": (note or "").strip() or None,
                 "by": p.actor_id}).scalar_one()
            ClientStore(self.db, self.settings)._audit(conn, tid, p.actor_id, "work.assigned", f"{kind}:{ref}"[:200], {
                "assignment_id": str(aid), "assignee": assignee, "from": cur[1] if cur else None,
                "due_at": due_at.isoformat() if due_at else None}, brand=brand)
            if assignee != p.actor_id:
                self._tell(conn, tid, brand, kind, ref, assignee, str(aid))
        return self.who(p, kind, ref, tenant_id)

    @staticmethod
    def _tell(conn: Connection, tid: str, brand: str | None, kind: str, ref: str, assignee: str, aid: str) -> None:
        from brain_nexus.core.notifications import notify

        what = {"approval": "A decision", "incident": "An incident", "alert": "An alert", "hold": "A held piece",
                "task": "A task"}[kind]
        notify(conn, tid, "work.assigned", "info", f"{what} was given to {names(conn, tid).get(assignee, assignee)}", "",
               kind, ref, brand, dedup_key=f"work-assigned:{aid}")

    @staticmethod
    def _end(conn: Connection, aid: str, p: Principal, outcome: str, reason: str | None) -> None:
        conn.execute(text("UPDATE work_assignments SET ended_at=clock_timestamp(), ended_by=:by, outcome=:o, end_reason=:r"
                          " WHERE assignment_id=:a"), {"by": p.actor_id, "o": outcome, "r": (reason or "").strip() or None,
                                                       "a": uuid.UUID(aid)})

    def answer(self, p: Principal, kind: str, ref: str, *, assignment_id: str, answer: str, reason: str | None,
               tenant_id: str | None = None) -> dict[str, Any]:
        """The person who has it: ``accept`` (seen, I do it), ``done``, or ``return`` with a reason."""
        tid = self._scope(p, tenant_id)
        with self.db.scoped(tid) as conn:
            claim(conn, tid, platform=is_platform_admin(p))
            brand = self._open(conn, p, tid, kind, ref)
            r = conn.execute(text(f"SELECT {COLS} FROM work_assignments WHERE tenant_id=:t AND kind=:k AND ref=:r AND ended_at"
                                  " IS NULL FOR UPDATE"), {"t": tid, "k": kind, "r": ref}).mappings().first()
            if r is None or str(r["assignment_id"]) != assignment_id:
                raise ClientError(409, "ASSIGNMENT_CHANGED", "somebody else changed this in the meantime")
            if r["assignee"] != p.actor_id:
                raise ClientError(403, "NOT_YOURS", "only the person who has it answers")
            if answer == "accept":
                if r["accepted_at"] is not None:
                    raise ClientError(409, "ALREADY_ACCEPTED", "you accepted it already")
                conn.execute(text("UPDATE work_assignments SET accepted_at=clock_timestamp() WHERE assignment_id=:a"),
                             {"a": r["assignment_id"]})
            else:
                if len((reason or "").strip()) < 5:
                    raise ClientError(422, "VALIDATION_FAILED", "say in a few words why (at least 5 characters)")
                self._end(conn, assignment_id, p, "done" if answer == "done" else "returned", reason)
            ClientStore(self.db, self.settings)._audit(conn, tid, p.actor_id, f"work.{answer}", f"{kind}:{ref}"[:200],
                                                       {"assignment_id": assignment_id, "reason": reason}, brand=brand)
        return self.who(p, kind, ref, tenant_id)


__all__ = ["Assignments", "NEEDED", "WORK_ROLES", "names", "open_for", "people", "person"]
