"""Retire a role, or give its work to another one (Mission 45, TR07-05; sandbox, pre-T00). Migration 0110.

One administrator asks, with the reason; another one confirms. While anything depends on the role the change is held, with the list of what
does: steps, abilities and roles in the running program (they move with a new version of it), runs of any client that still need the role,
and trials of its instructions. So no work is lost: a run that began is finished first. A retired role gets no new work (``apply``), and any
administrator puts it back with a reason. The list is worked out again at every look and once more at the confirmation.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.agents.central_brain import role_moves
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.separation import is_same_person

HERE = "here"  # people move this in the application
RUNS = text("SELECT count(*) FROM brain_executions e WHERE e.tenant_id = :t AND e.status IN ('PLANNED', 'RUNNING') AND EXISTS (SELECT 1 FROM"
            " jsonb_array_elements(CASE WHEN jsonb_typeof(e.plan -> 'steps') = 'array' THEN e.plan -> 'steps' ELSE '[]'::jsonb END) s"
            " WHERE s ->> 'role_id' = :r)")
TRIALS = text("SELECT count(*) FROM prompt_trials x WHERE x.tenant_id = :t AND x.role_id = :r AND NOT EXISTS (SELECT 1 FROM"
              " prompt_trial_events v WHERE v.trial_id = x.trial_id AND v.kind = 'stopped')")
READ = """SELECT c.change_id, c.role_id, c.successor_id, c.reason, c.asked_by, c.asked_at, y.note AS confirmed_because,
 y.actor_id AS confirmed_by, y.at AS confirmed_at, z.event AS ended, z.note AS ended_because, z.actor_id AS ended_by, z.at AS ended_at
 FROM role_changes c LEFT JOIN role_change_events y ON y.change_id = c.change_id AND y.event = 'confirmed'
 LEFT JOIN role_change_events z ON z.change_id = c.change_id AND z.event <> 'confirmed' WHERE c.tenant_id = :t ORDER BY c.seq DESC LIMIT 200"""


def retired(db: Any) -> frozenset[str]:
    """The roles that are retired now."""
    with db.scoped(operator_tenant()) as conn:
        return frozenset(conn.execute(text(
            "SELECT c.role_id FROM role_changes c JOIN role_change_events e ON e.change_id = c.change_id AND e.event = 'confirmed'"
            " WHERE c.tenant_id = :t AND NOT EXISTS (SELECT 1 FROM role_change_events b WHERE b.change_id = c.change_id AND"
            " b.event = 'put_back')"), {"t": operator_tenant()}).scalars())


def apply(db: Any, registry: CentralRegistry) -> None:
    """Before new work is planned: a retired role gets none. Every worker reads it, so no restart is needed."""
    registry.retired_roles = retired(db)


class RoleChanges:
    def __init__(self, db: Any, settings: Any, registry: CentralRegistry):
        self.db, self.settings, self.registry = db, settings, registry

    def _blockers(self, conn: Connection, tenants: list[str], items: list[dict[str, Any]], role: str, to: str | None) -> list[dict[str, Any]]:
        reg = self.registry
        out = role_moves.dependents(reg, role)
        if to is not None:
            out += [{"kind": "misfit", "count": 1, "text": x, "which": [], "moved_by": role_moves.RELEASE}
                    for x in role_moves.misfits(reg, role, to)]
            if any(i["role_id"] == to and i["state"] == "retired" for i in items):
                out.append({"kind": "misfit", "count": 1, "text": f"{reg.agents[to].name} is retired itself", "which": [], "moved_by": HERE})
        took = [reg.agents[i["role_id"]].name for i in items if i["state"] == "retired" and i["successor_id"] == role]
        if took:
            out.append({"kind": "took_over", "count": len(took), "text": "roles gave their work to this one", "which": took, "moved_by": HERE})
        runs: dict[str, int] = {}
        trials: dict[str, int] = {}
        for t in tenants:
            claim(conn, t)
            for sql, found in ((RUNS, runs), (TRIALS, trials)):
                if n := int(conn.execute(sql, {"t": t, "r": role}).scalar_one()):
                    found[t] = n
        claim(conn, operator_tenant(), platform=True)
        for kind, what, found in (("runs", "runs that began still need this role", runs), ("trials", "trials of its instructions are open", trials)):
            if found:
                out.append({"kind": kind, "count": sum(found.values()), "text": what, "which": sorted(found), "moved_by": HERE})
        return out

    def _items(self, conn: Connection) -> list[dict[str, Any]]:
        out = []
        for r in conn.execute(text(READ), {"t": operator_tenant()}).mappings():
            i = row(r)
            i["change_id"] = str(i["change_id"])
            i["state"] = i.pop("ended") or ("retired" if i["confirmed_at"] else "open")
            out.append(i)
        return out

    def _view(self, conn: Connection, tenants: list[str], p: Principal, role: str | None, to: str | None) -> dict[str, Any]:
        items, name = self._items(conn), {a.id: a.name for a in self.registry.agents.values()}
        off = {i["role_id"] for i in items if i["state"] == "retired"}
        for i in items:
            i["role"] = name.get(i["role_id"], i["role_id"])
            i["successor"] = name.get(i["successor_id"]) if i["successor_id"] else None
            i["asked_by_me"] = is_same_person(conn, operator_tenant(), p, i["asked_by"]) if i["state"] == "open" else i["asked_by"] == p.actor_id
            live = i["state"] in ("open", "retired") and i["role_id"] in name and (i["successor_id"] is None or i["successor_id"] in name)
            i["still_needed"] = self._blockers(conn, tenants, items, i["role_id"], i["successor_id"]) if live else []
            if i["state"] == "open":
                i["state"] = "held" if i["still_needed"] else "ready"
        return {"roles": [{"role_id": r, "name": n, "retired": r in off} for r, n in sorted(name.items())], "changes": items,
                "look": None if role is None else {
                    "role_id": role, "successor_id": to, "still_needed": self._blockers(conn, tenants, items, role, to)}}

    def _known(self, role: str, to: str | None) -> None:
        if role not in self.registry.agents or (to is not None and to not in self.registry.agents):
            raise ClientError(404, "NOT_FOUND", "there is no such role")
        if role == to:
            raise ClientError(422, "VALIDATION_FAILED", "a role cannot take over its own work")

    def _tenants(self) -> list[str]:
        return [t for t in ClientStore(self.db, self.settings).tenant_ids() if t != operator_tenant()]

    def view(self, p: Principal, role: str | None = None, to: str | None = None) -> dict[str, Any]:
        require_platform_admin(p)
        if role is not None:
            self._known(role, to)
        tenants = self._tenants()
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            return self._view(conn, tenants, p, role, to)

    def ask(self, p: Principal, role: str, to: str | None, reason: str) -> dict[str, Any]:
        require_platform_admin(p)
        self._known(role, to)
        store, op, tenants, cid = ClientStore(self.db, self.settings), operator_tenant(), self._tenants(), uuid.uuid4()
        store.ensure_operator()
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            try:
                with conn.begin_nested():
                    conn.execute(text("INSERT INTO role_changes (change_id, tenant_id, role_id, successor_id, reason, asked_by) VALUES"
                                      " (:c, :t, :r, :s, :w, :by)"),
                                 {"c": cid, "t": op, "r": role, "s": to, "w": reason.strip(), "by": p.actor_id})
            except IntegrityError:
                raise ClientError(409, "ROLE_CHANGE_OPEN", "there is a change for this role already") from None
            store._audit(conn, op, p.actor_id, "platform.role_change.asked", str(cid), {"role_id": role, "successor_id": to, "reason": reason})
            return self._view(conn, tenants, p, None, None)

    def end(self, p: Principal, change_id: str, event: str, note: str) -> dict[str, Any]:
        """``confirmed`` by another administrator when nothing needs the role; ``taken_back`` before that; ``put_back`` afterwards."""
        require_platform_admin(p)
        store, op, tenants = ClientStore(self.db, self.settings), operator_tenant(), self._tenants()
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('role-changes'))"))
            items = self._items(conn)
            i = next((x for x in items if x["change_id"] == change_id), None)
            if i is None:
                raise ClientError(404, "NOT_FOUND", "there is no such change")
            if i["state"] != ("retired" if event == "put_back" else "open"):
                raise ClientError(409, "ROLE_CHANGE_MOVED_ON", "this change is not in the state for that", {"state": i["state"]})
            if event == "confirmed":
                if is_same_person(conn, op, p, i["asked_by"]):  # two accounts of one person are not two people
                    raise ClientError(403, "SECOND_ADMIN_REQUIRED", "another administrator confirms it")
                self._known(i["role_id"], i["successor_id"])
                if left := self._blockers(conn, tenants, items, i["role_id"], i["successor_id"]):
                    raise ClientError(409, "ROLE_STILL_NEEDED", "work still depends on this role; it is held until that was moved",
                                      {"still_needed": [f"{x['count']} {x['text']}" for x in left]})
            conn.execute(text("INSERT INTO role_change_events (change_id, tenant_id, event, note, program, actor_id) VALUES"
                              " (:c, :t, :e, :n, :g, :by)"),
                         {"c": uuid.UUID(change_id), "t": op, "e": event, "n": note.strip(), "g": self.registry.sha256, "by": p.actor_id})
            store._audit(conn, op, p.actor_id, f"platform.role_change.{event}", change_id,
                         {"role_id": i["role_id"], "successor_id": i["successor_id"], "note": note})
            out = self._view(conn, tenants, p, None, None)
        apply(self.db, self.registry)
        return out


__all__ = ["HERE", "RoleChanges", "apply", "retired"]
