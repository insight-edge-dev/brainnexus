"""One list of what comes first, over all brands (Mission 45, CA44-O01/O02; PROPOSED; sandbox).

Three kinds stand in the same order: a **step** of the approved strategy, a **goal** of a property, and a **launch** that still has open
points. Each one names who answers for it, until when and by which number it is judged. What is missing is said and stands at the top,
never filled in. The list decides nothing: a stop and a conflict are only shown, with where they were seen.

The administrator of the platform also sees every **trial** of an instruction that the system holds (TR06-04): it waits for a person
to end it or let it go on. A client's own list and its notices never name it.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import work_control
from brain_nexus.core.authz import CLIENT_ROLES, Principal
from brain_nexus.core.clients import ClientError, ClientStore, require_platform_admin, row, target_tenant
from brain_nexus.core.content_passport import brand_claim
from brain_nexus.core.content_strategy import NEAR, crowded, in_force, steps_of
from brain_nexus.core.plan_records import in_decided_order, named, with_questions
from brain_nexus.core.properties import PropertyStore, launch_ref
from brain_nexus.core.work_people import WORK_ROLES, open_for, people

MOST = 200


def _item(kind: str, brand: dict[str, Any], today: date, halt: dict[str, Any] | None, team: dict[str, str], **v: Any) -> dict[str, Any]:
    due, owner = v.get("due"), v.get("owner")
    gaps = [w for x, w in ((owner, "Nobody answers for it yet."), (due, "It has no date yet.")) if not x]
    conflicts = [{"text": f"{owner} is not an active member of the team any more. Name another person.",
                  "evidence": f"the team list, {today.isoformat()}"}] if owner and owner not in team else []
    if halt:
        conflicts.append({"text": halt["message"], "evidence": f"the stop of the work ({halt['level']})"})
    state = ("stopped" if halt else "open" if not due else "late" if date.fromisoformat(due) < today else
             "this_week" if date.fromisoformat(due) <= today + NEAR else "later")
    ref = f"launch:{v['property_id']}" if kind == "launch" else f"goal:{v['property_id']}:{v['metric']}"
    return {"ref": ref, "waits_for": [], "question_id": None, "behind": None, "kind": kind, "tenant_id": brand["tenant_id"], "brand_id": brand["brand_id"], "property_id": None, "rank": 1, "unit": None,
            "target": None, "strategy_version": None, "approved_by": None, **v, "owner_name": team.get(owner, owner) if owner else None,
            "state": state, "conflicts": conflicts, "gaps": gaps}


class PriorityList:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    def _client(self, conn: Connection, p: Principal | None, tenant: str, only: str | None, today: date) -> tuple[list[dict[str, Any]], int]:
        store, out, without = PropertyStore(self.db, self.settings), [], 0
        for b in conn.execute(text("SELECT tenant_id, brand_id, name FROM brands WHERE tenant_id = :t AND (CAST(:b AS text) IS NULL OR"
                                   " brand_id = :b) ORDER BY name"), {"t": tenant, "b": only}).mappings().all():
            brand, mine = dict(b), []
            now = in_force(conn, tenant, b["brand_id"])
            steps = steps_of(conn, tenant, b["brand_id"], now, today) if now else []
            mine += [{"kind": "step", "property_id": None, "unit": None, "gaps": [], **s} for s in steps if s["state"] != "done"]
            without += not steps
            halt = work_control.stop(conn, tenant, b["brand_id"])
            team = {x["actor_id"]: x["name"] for x in people(conn, tenant, b["brand_id"], WORK_ROLES)}
            rows = [row(x) for x in conn.execute(text(
                "SELECT property_id, name, status FROM properties WHERE tenant_id = :t AND brand_id = :b AND status <> 'archived'"
                " AND (CAST(:p AS text) IS NULL OR property_id = :p) ORDER BY name, property_id"),
                {"t": tenant, "b": b["brand_id"], "p": p.scope.property_id if p else None}).mappings()]
            given = open_for(conn, tenant, "task", [launch_ref(r["property_id"]) for r in rows])
            for r in rows:
                whole = store.record(conn, p, tenant, r["property_id"])
                for g in whole["goals"]:
                    mine.append(_item("goal", brand, today, halt, team, property_id=r["property_id"], title=f"{g['metric']}: {r['name']}",
                                      goal=r["name"], owner=g.get("owner"), due=g.get("due_on"), metric=g["metric"], target=g["target"], unit=g["unit"]))
                missing = [] if r["status"] == "active" else store.missing(conn, tenant, whole)
                if missing:
                    a = given.get(launch_ref(r["property_id"]))
                    mine.append(_item("launch", brand, today, halt, team, property_id=r["property_id"], title=f"Finish the launch of {r['name']}",
                                      goal="Still open: " + ", ".join(m["label"].lower() for m in missing), owner=a["assignee"] if a else None,
                                      due=a["due_at"][:10] if a and a["due_at"] else None, metric="open points", target=0, unit=None))
            out += [{**x, "brand_name": b["name"]} for x in mine]
        return with_questions(conn, tenant, crowded(out)), without

    @staticmethod
    def ordered(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # a held trial comes first; then what nobody answers for or has no date: it cannot be late and would otherwise never be seen
        items.sort(key=lambda x: (x["kind"] != "trial", not x["gaps"], x["due"] or "", x["rank"], x.get("client_name", ""), x["title"]))
        return in_decided_order(items)

    def _held_trials(self, conn: Connection, tenant: str) -> list[dict[str, Any]]:
        """The trials the system holds, by brand. Each is read under the brand it belongs to."""
        from brain_nexus.agents.central_brain import prompt_release as pr

        out = []
        for b in conn.execute(text("SELECT tenant_id, brand_id, name FROM brands WHERE tenant_id = :t ORDER BY name"), {"t": tenant}).mappings().all():
            with brand_claim(conn, b["brand_id"]):
                rows = conn.execute(text(
                    "SELECT t.trial_id::text AS trial_id, t.role_id, t.capability_id, v.created_at FROM prompt_trials t JOIN LATERAL (SELECT kind, created_at FROM prompt_trial_events e WHERE"
                    " e.trial_id = t.trial_id ORDER BY e.created_at DESC LIMIT 1) v ON v.kind = 'held' WHERE t.tenant_id = :t AND t.brand_id = :b ORDER BY v.created_at"),
                    {"t": tenant, "b": b["brand_id"]}).mappings().all()
            for r in rows:
                used = ", ".join(pr.TITLES[k] for k in pr.tasks_of(r["role_id"], r["capability_id"])) or "an instruction"
                out.append({"kind": "trial", "ref": f"trial:{r['trial_id']}", "waits_for": [], "question_id": None, "behind": None, "tenant_id": b["tenant_id"], "brand_id": b["brand_id"], "brand_name": b["name"], "property_id": None, "rank": 0,
                            "title": f"A new version on trial is held: {used}", "owner": None, "owner_name": None, "due": None, "metric": "decision", "target": None,
                            "unit": None, "state": "open", "strategy_version": None, "approved_by": None, "conflicts": [],
                            "goal": f"Held by the system since {r['created_at'].astimezone(timezone.utc).date().isoformat()}: its pieces were approved as written less often."
                                    " New pieces work with the version before.",
                            "gaps": ["A person has to decide: stop the trial, or let it go on with a reason."]})
        return out

    def _answer(self, items: list[dict[str, Any]], without: int, today: date) -> dict[str, Any]:
        items = [{k: v for k, v in x.items() if k not in ("after", "done")} for x in named(self.ordered(items))]
        return {"as_of": today.isoformat(), "items": items[:MOST], "more": max(0, len(items) - MOST), "brands_without_steps": without,
                "incomplete": sum(1 for x in items if x["gaps"] and x["kind"] != "trial")}

    def platform(self, p: Principal) -> dict[str, Any]:
        """Every client's brands in one order, for the administrator of the platform."""
        require_platform_admin(p)
        today, out, without = datetime.now(timezone.utc).date(), [], 0
        for c in ClientStore(self.db, self.settings).list_clients(p, limit=200)["items"]:
            if c["status"] == "archived":
                continue
            with self.db.scoped(c["tenant_id"]) as conn:
                got, n = self._client(conn, p, c["tenant_id"], None, today)
                got += self._held_trials(conn, c["tenant_id"])
            out += [{**x, "client_name": c["display_name"] or c["name"]} for x in got]
            without += n
        return self._answer(out, without, today)

    def own(self, p: Principal, tenant_id: str | None) -> dict[str, Any]:
        """The brands of one client that are open to this person. An account that only looks reads no strategy and no team."""
        if p.roles & CLIENT_ROLES:
            raise ClientError(403, "FORBIDDEN", "this list is for the people who do the work")
        tid, today = target_tenant(p, tenant_id), datetime.now(timezone.utc).date()
        with self.db.scoped(tid) as conn:
            name = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id = :t"), {"t": tid}).scalar()
            got, n = self._client(conn, p, tid, p.scope.brand_id, today)
        return self._answer([{**x, "client_name": name or tid} for x in got], n, today)


__all__ = ["PriorityList"]
