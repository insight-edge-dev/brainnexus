"""Who can be given a piece of work, and who has it (Mission 45, T03/T15/T45; sandbox, pre-T00). Migration 0068.

``people``: the active, human, internal members of a client who may do the work, from the team list and the accounts.
``Assignments``: an approval, an incident, an alert, a held piece or a task belongs to one named person until a time. Giving
it to somebody else keeps the earlier entry. An assignment gives no right: whoever gets a decision still needs the role for
it, and is still refused when they made the piece. Two pieces of work of one brand about the same subject, also for different
channels, go to one person (``same_subject``); two people have them only with a stated reason.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.access_grants import IN_FORCE, roles_of
from brain_nexus.core.access_scope import READING
from brain_nexus.core.approval_decision import DECIDER_ROLES, open_approvals, properties_of
from brain_nexus.core.authz import Principal, is_client, why_not_property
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
        " coalesce(team.brand_id, acc.brand_id)=:b)"
        # without an entry in the team list only an administrator works for the whole client (access_grants.without_entry)
        " AND (team.actor_id IS NOT NULL OR acc.brand_id IS NOT NULL OR 'tenant_admin'=ANY(acc.roles) OR :own) ORDER BY 2, 1"),
        {"t": tenant, "b": brand, "r": sorted(roles), "own": tenant == operator_tenant()}).mappings()]


def _places(conn: Connection, tenant: str, team: list[dict[str, Any]], roles: frozenset[str]) -> dict[str, list[set[tuple[str | None, str | None]]]]:
    """Where these people may use one of ``roles``: the (brand, property) of their accounts and, with chosen access, of the grants in
    force. ``None``: every one of them. Somebody without such a limit is not in it."""
    actors = [x["actor_id"] for x in team]
    q = {"t": tenant, "a": actors, "r": sorted(roles)}
    out: dict[str, list[set[tuple[str | None, str | None]]]] = {}
    acc: dict[str, set[tuple[str | None, str | None]]] = {}
    for a, b, prop in conn.execute(text("SELECT actor_id, brand_id, property_id FROM tenant_memberships WHERE tenant_id=:t AND active AND human AND"
                                        " kind='internal' AND actor_id = ANY(:a) AND roles && CAST(:r AS text[])"), q):
        acc.setdefault(a, set()).add((b, prop))
    given: dict[str, set[tuple[str | None, str | None]]] = {}
    for a, own, b, prop, role in conn.execute(text(
            "SELECT m.actor_id, m.roles, g.brand_id, g.property_id, g.role FROM client_team_members m LEFT JOIN member_access_grants g ON"
            f" g.tenant_id = m.tenant_id AND g.actor_id = m.actor_id AND {IN_FORCE} WHERE m.tenant_id=:t AND m.actor_id = ANY(:a) AND"
            " m.access_mode='selected'"), q):
        given.setdefault(a, set())
        if role and roles_of(role, frozenset(own)) & roles:
            given[a].add((b, prop))
    for a in actors:
        if where := [x[a] for x in (acc, given) if a in x]:
            out[a] = where
    return out


def able(conn: Connection, tenant: str, brand: str | None, team: list[dict[str, Any]], roles: frozenset[str],
         about: Callable[[], Iterable[Any]]) -> list[dict[str, Any]]:
    """Mission 46: those of the team who may decide at least one of these approvals: somebody limited to another property is not
    counted. ``about`` is asked only when somebody is limited; without an open approval all of them stay."""
    where = _places(conn, tenant, team, roles)
    if not any(not s or any(prop is not None or b not in (None, brand) for b, prop in s) for w in where.values() for s in w):
        return team
    of = list(properties_of(conn, tenant, about()).values())

    def may(actor: str) -> bool:
        return any(all(any(b in (None, its) and (prop is None or props == {prop}) for b, prop in s) for s in where.get(actor, ())) for its, props in of)
    return [x for x in team if may(x["actor_id"])] if of else team


def deciding(db: Any, p: Principal, tenant: str | None, brand: str | None, *, may: bool, roles: frozenset[str] = DECIDER_ROLES
             ) -> dict[str, Any]:
    """For a page that shows approvals, or another action that needs a role: whether this account may, which roles can, and
    how many of the team have one (not told to a client's reader, to somebody with chosen access, nor for several clients at once). For decisions only
    people who may decide one of the open approvals are counted: all of them, not only those the page shows, so that every page says the
    same number."""
    n = None
    if tenant and not is_client(p) and READING.get() is None:  # with chosen access they do not see everybody of the team: no wrong number
        with db.scoped(tenant) as conn:
            claim(conn, tenant, platform=is_platform_admin(p))
            team = people(conn, tenant, brand, roles)
            n = len(able(conn, tenant, brand, team, roles, lambda: open_approvals(conn, p, tenant, brand)) if roles == DECIDER_ROLES else team)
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


SUBJECT = {
    "hold": "SELECT content_id AS ref, coalesce(nullif(btrim(topic), ''), title) AS subject FROM content_index WHERE tenant_id=:t AND"
            " content_id = ANY(:r)",
    "approval": "SELECT r.ref, e.objective->>'topic' AS subject FROM unnest(CAST(:r AS text[])) AS r(ref) JOIN brain_executions e ON"
                " e.tenant_id=:t AND (e.approval_id::text = r.ref OR e.result->'state'->>'approval_id' = r.ref)",
    "task": "SELECT h.task_id::text AS ref, coalesce(c.topic, e.objective->>'topic') AS subject FROM context_handoffs h LEFT JOIN"
            " content_calendar_entries c ON c.tenant_id=h.tenant_id AND h.subject_kind='calendar_entry' AND c.entry_id::text=h.subject_id"
            " LEFT JOIN brain_executions e ON e.tenant_id=h.tenant_id AND h.subject_kind='execution' AND e.execution_id::text=h.subject_id"
            " WHERE h.tenant_id=:t AND h.task_id::text = ANY(:r)"}


def subjects(conn: Connection, tenant: str, kind: str, refs: list[str]) -> dict[str, str]:
    """What each piece of work is about, in the words it was asked with. Incidents, alerts and launches have no subject of this kind."""
    if kind not in SUBJECT or not refs:
        return {}
    return {r["ref"]: r["subject"] for r in conn.execute(text(SUBJECT[kind]), {"t": tenant, "r": refs}).mappings() if r["subject"]}


def same_subject(conn: Connection, tenant: str, brand: str | None, kind: str, ref: str) -> list[dict[str, Any]]:
    """The other open work of the same kind and brand about the same subject, with who has it. A decision about a piece and the
    making of it stay two things: they need two people."""
    from brain_nexus.core.content_strategy import same_work

    called = names(conn, tenant)
    rows = {r["ref"]: row(r) for r in conn.execute(text(
        f"SELECT {COLS} FROM work_assignments WHERE tenant_id=:t AND kind=:k AND brand_id IS NOT DISTINCT FROM CAST(:b AS text) AND"
        " ref <> :r AND ended_at IS NULL ORDER BY assigned_at DESC LIMIT 200"), {"t": tenant, "k": kind, "b": brand, "r": ref}).mappings()}
    said = subjects(conn, tenant, kind, [ref, *rows]) if rows else {}
    own = said.get(ref)
    return [{**{k: x[k] for k in ("assignment_id", "ref", "assignee", "due_at")}, "subject": said[r],
             "assignee_name": called.get(x["assignee"], x["assignee"])} for r, x in rows.items() if own and r in said and same_work(own, said[r])]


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

    def _known(self, p: Principal, tenant: str, kind: str, ref: str) -> None:
        """A piece is found from the moment it exists, also when nobody has read a list of pieces since."""
        from brain_nexus.core import content_index
        from brain_nexus.core.content_items import ContentCenter

        if kind == "hold":
            content_index.ensure(ContentCenter(self.db, self.settings), tenant, ref, p.scope.brand_id)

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

    @staticmethod
    def not_theirs(conn: Connection, p: Principal, tenant: str, kind: str, ref: str) -> str | None:
        """Mission 46: why somebody limited to one property may not hand out this work. An incident and an alert are about the whole brand,
        a held piece that has no run yet about the account its automation works for."""
        if why_not_property(p, None) is None:
            return None
        if kind == "approval":
            props = {x for _, of in properties_of(conn, tenant, [ref]).values() for x in of}
        else:
            sql = ("SELECT property_id FROM properties WHERE tenant_id=:t AND 'launch:' || property_id = :r" if ref.startswith("launch:") else
                   "SELECT coalesce(h.property_id, c.property_id, e.property_id) FROM context_handoffs h LEFT JOIN content_calendar_entries c ON"
                   " c.tenant_id=h.tenant_id AND h.subject_kind='calendar_entry' AND c.entry_id::text=h.subject_id LEFT JOIN brain_executions e ON"
                   " e.tenant_id=h.tenant_id AND h.subject_kind='execution' AND e.execution_id::text=h.subject_id WHERE h.tenant_id=:t AND"
                   " h.task_id::text=:r") if kind == "task" else (
                   "SELECT coalesce(i.property_id, (SELECT a.property_id FROM automation_runs r JOIN social_accounts a ON a.tenant_id=r.tenant_id AND"
                   " a.account_id=r.account_id WHERE r.tenant_id=:t AND 'ar-' || r.run_id::text = i.content_id)) FROM content_index i WHERE"
                   " i.tenant_id=:t AND i.content_id=:r") if kind == "hold" else None
            props = set(conn.execute(text(sql), {"t": tenant, "r": ref}).scalars()) if sql else set()
        return next((why for x in props or {None} if (why := why_not_property(p, x)) is not None), None)

    def _platform(self, p: Principal, kind: str) -> list[dict[str, Any]]:
        """The people who run the platform handle the incidents and alerts of every client. Only they see each other."""
        if kind not in ("incident", "alert") or not is_platform_admin(p):
            return []
        with self.db.scoped(operator_tenant()) as conn:
            return people(conn, operator_tenant(), None, frozenset({"platform_admin"}))

    # ---- reads ----------------------------------------------------------------------------------------------------------
    def who(self, p: Principal, kind: str, ref: str, tenant_id: str | None = None) -> dict[str, Any]:
        tid, own = self._scope(p, tenant_id), self._platform(p, kind)
        self._known(p, tid, kind, ref)
        with self.db.scoped(tid) as conn:
            claim(conn, tid, platform=is_platform_admin(p))
            brand = self._open(conn, p, tid, kind, ref)
            called = {**{x["actor_id"]: x["name"] for x in own}, **names(conn, tid)}
            hist = [{**row(r), "assignee_name": called.get(r["assignee"], r["assignee"])} for r in conn.execute(text(
                f"SELECT {COLS} FROM work_assignments WHERE tenant_id=:t AND kind=:k AND ref=:r ORDER BY assigned_at DESC LIMIT 50"),
                {"t": tid, "k": kind, "r": ref}).mappings()]
            return {"kind": kind, "ref": ref, "not_yours": self.not_theirs(conn, p, tid, kind, ref), "current": next((h for h in hist if h["ended_at"] is None), None),
                    "history": [h for h in hist if h["ended_at"] is not None], "same_subject": same_subject(conn, tid, brand, kind, ref),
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
               replaces: str | None, tenant_id: str | None = None, same: str | None = None, others: list[str] | None = None
               ) -> dict[str, Any]:
        """Give the work to a person. ``replaces``: the open assignment the caller saw (None: nobody had it). When somebody else has
        work about the same subject, the caller says which of it they saw (``others``) and what holds: ``together`` (this person gets
        all of it) or ``separate`` (two people, and the note says why)."""
        tid = self._scope(p, tenant_id)
        if not (is_platform_admin(p) or p.roles & WORK_ROLES):
            raise ClientError(403, "FORBIDDEN", "your role does not hand out work")
        now = datetime.now(timezone.utc)
        if due_at is not None:
            if due_at.tzinfo is None or not now < due_at <= now + LONGEST:
                raise ClientError(422, "VALIDATION_FAILED", "the time limit lies in the next 90 days")
        own = self._platform(p, kind)
        self._known(p, tid, kind, ref)
        with self.db.scoped(tid) as conn:
            claim(conn, tid, platform=is_platform_admin(p))
            brand = self._open(conn, p, tid, kind, ref)
            if (why := self.not_theirs(conn, p, tid, kind, ref)) is not None:
                raise ClientError(403, "SCOPE_DENIED", why)
            if assignee not in {x["actor_id"] for x in self._able(conn, tid, brand, kind, own)}:
                raise ClientError(409, "PERSON_NOT_AVAILABLE", "this person is not an active member of the team with the needed role")
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('work:' || :t || :k))"), {"t": tid, "k": kind})  # all of a kind: the same subject
            cur = conn.execute(text("SELECT assignment_id, assignee FROM work_assignments WHERE tenant_id=:t AND kind=:k AND"
                                    " ref=:r AND ended_at IS NULL"), {"t": tid, "k": kind, "r": ref}).first()
            if (str(cur[0]) if cur else None) != replaces:
                raise ClientError(409, "ASSIGNMENT_CHANGED", "somebody else changed this in the meantime",
                                  {"assignee": cur[1] if cur else None})
            twice = [x for x in same_subject(conn, tid, brand, kind, ref) if x["assignee"] != assignee]
            if twice and (same is None or {x["assignment_id"] for x in twice} != set(others or [])):
                raise ClientError(409, "SAME_SUBJECT", "somebody else has work about the same subject: give all of it to one person, or say"
                                  " why two people do it", {"others": twice})
            if twice and same == "separate" and len((note or "").strip()) < 10:
                raise ClientError(422, "REASON_REQUIRED", "say in the note why two people work on this subject (at least 10 characters)")
            together = twice if same == "together" else []
            if (why := next((w for x in together if (w := self.not_theirs(conn, p, tid, kind, x["ref"])) is not None), None)) is not None:
                raise ClientError(403, "SCOPE_DENIED", why)
            if not (cur and cur[1] == assignee and due_at is None and not note):
                self._give(conn, p, tid, brand, kind, ref, assignee, due_at, note, cur, "separate" if twice and not together else None)
            elif not together:
                raise ClientError(409, "ALREADY_ASSIGNED", "this person has it already")
            for x in together:  # with the time limit it had
                self._give(conn, p, tid, brand, kind, x["ref"], assignee, datetime.fromisoformat(x["due_at"]) if x["due_at"] else None,
                           note, (x["assignment_id"], x["assignee"]), "together")
        return self.who(p, kind, ref, tenant_id)

    def _give(self, conn: Connection, p: Principal, tid: str, brand: str | None, kind: str, ref: str, assignee: str,
              due_at: datetime | None, note: str | None, before: Any, same: str | None) -> None:
        if before:
            self._end(conn, str(before[0]), p, "reassigned", note)
        aid = conn.execute(text(
            "INSERT INTO work_assignments (tenant_id, brand_id, kind, ref, assignee, due_at, note, assigned_by, accepted_at)"
            " VALUES (:t, :b, :k, :r, :a, :d, :n, :by, CASE WHEN CAST(:a AS text) = CAST(:by AS text) THEN"
            " clock_timestamp() END) RETURNING assignment_id"),
            {"t": tid, "b": brand, "k": kind, "r": ref, "a": assignee, "d": due_at, "n": (note or "").strip() or None,
             "by": p.actor_id}).scalar_one()
        ClientStore(self.db, self.settings)._audit(conn, tid, p.actor_id, "work.assigned", f"{kind}:{ref}"[:200], {
            "assignment_id": str(aid), "assignee": assignee, "from": before[1] if before else None,
            "due_at": due_at.isoformat() if due_at else None, **({"same_subject": same} if same else {})}, brand=brand)
        if assignee != p.actor_id:
            self._tell(conn, tid, brand, kind, ref, assignee, str(aid))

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


__all__ = ["Assignments", "NEEDED", "WORK_ROLES", "names", "open_for", "people", "person", "same_subject"]
