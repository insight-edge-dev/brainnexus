"""Where all the work is, one path from the agency to one request of a provider (Mission 45, T44/T45, UI 17/18; sandbox).

agency > subject > client > brand > property > platform > role > automation > piece > step and provider request. Every level is counted from
the same stored records the content pages read (``content_index``, brought up to date first); a level knows nothing the level
below it does not show. The database scope is set before anything is read: a client's person starts at their client, a member
of one brand at that brand, and gets no other name or number. Nobody of a client's organization sees a provider request
or its cost.

The subject is the main one each brand has chosen; from all clients one can go through it or straight to a client. The role is the registered
one in charge of the format of a piece.

A state is the worst thing that is true: stopped, wrong, unknown (no news for too long, or the list is not complete), needs a
person, waiting for a decision, working, in order. "Nothing recorded" is its own state and never green. The next step follows
from the state by ``advise``; it never says "go on" when something is wrong, unknown or stopped.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import content_index, work_alerts, work_basis, work_control, work_streams
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, ClientStore, claim, is_client_person, is_platform_admin, operator_tenant
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.guardian.destinations import Destinations
from brain_nexus.core.work_people import names, open_for

LEVELS = ("agency", "subject", "client", "brand", "property", "platform", "role", "automation", "piece")
NONE = "-"  # not recorded for this work (a property), or started by a person (an automation)
SILENT = timedelta(minutes=30)
WORKING = ("researching", "planning", "generating", "rendering", "quality_review", "publishing")
GROUP = {**dict.fromkeys(WORKING, "working"), "awaiting_approval": "decision", "revision_required": "person", "held": "person",
         "failed": "wrong", "approved": "approved", "scheduled": "scheduled", "published": "published", "cancelled": "ended"}
KEYS = ("working", "silent", "decision", "person", "wrong", "approved", "scheduled", "published", "ended")
STATES = ("stopped", "wrong", "unknown", "person", "decision", "working", "ok", "empty")
PLATFORM = {"whatsapp": "WhatsApp", "youtube": "YouTube", "instagram": "Instagram", "facebook": "Facebook", "linkedin": "LinkedIn",
            "x": "X", "telegram": "Telegram", "website": "Website"}
ADVICE = {
    "stopped": ("Work is stopped here", "End the stop when its reason is gone. Until then nothing starts."),
    "wrong": ("Look at what failed first", "Open the failed pieces. Start nothing new of the same kind before the cause is known."),
    "unknown": ("Find out what is going on", "There is no news from some work. Look at it before you plan more."),
    "person": ("A person is needed", "Held or refused pieces do not go on by themselves. Give each one to somebody."),
    "decision": ("Decisions are waiting", "Finished pieces wait for an independent person."),
    "working": ("Work goes on", "Nothing needs you now."),
    "ok": ("Everything here is in order", "Nothing needs you now."),
    "empty": ("Nothing is recorded here yet", "No piece was made here so far, so there is nothing to judge."),
}


def _standing(conn: Connection, tid: str) -> str | None:
    """``suspended`` or ``archived``: nothing starts for this client. None: it takes part."""
    s = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
    return s if s in ("suspended", "archived") else None


def state_of(counts: dict[str, int], *, stopped: bool = False, complete: bool = True) -> str:
    if stopped:
        return "stopped"
    if counts["wrong"]:
        return "wrong"
    if counts["silent"] or not complete:
        return "unknown"
    for k in ("person", "decision", "working"):
        if counts[k]:
            return k
    return "ok" if counts["approved"] + counts["scheduled"] + counts["published"] else "empty"


def advise(state: str, alerts: dict[str, Any] | None = None) -> dict[str, Any]:
    head, more = ADVICE[state]
    if alerts and alerts["serious"] and state == "wrong":
        head = "Look at the serious alert first"
        more = "Find its cause and correct it, or take the work over. Start nothing new of the same kind before."
    elif alerts and alerts["total"] and more == "Nothing needs you now.":
        more = "Only the alerts below are open."
    return {"headline": head, "text": more, "may_go_on": state in ("working", "ok", "decision")}


def fits(steps: list[dict[str, Any]]) -> str | None:
    """Whether the stored steps can have happened like this; otherwise the piece counts as not known. ``None``: they fit.
    The order is fixed up to the approval; what follows (a date, a post, figures) can be recorded without the step before."""
    stopped_at: str | None = None
    for s in steps:
        if s["started_at"] and s["finished_at"] and s["finished_at"] < s["started_at"]:
            return f"{s['name']} ended before it began"
        if s["key"] in ("scheduling", "publication", "performance"):
            continue
        if s["status"] == "PASS" and stopped_at:
            return f"{s['name']} is finished although {stopped_at} is not"
        if s["status"] in ("PENDING", "RUNNING", "FAILED"):
            stopped_at = stopped_at or s["name"]
    return None


def _zero() -> dict[str, Any]:
    return {**dict.fromkeys(KEYS, 0), "last": None}


def _add(to: dict[str, Any], status: str, n: int, silent: int, last: datetime | None) -> None:
    k = GROUP.get(status, "person")
    to[k] += n - silent
    to["silent"] += silent
    if last is not None and (to["last"] is None or last > to["last"]):
        to["last"] = last


class WorkMap:
    def __init__(self, db: Any, settings: Any):
        from brain_nexus.core.content_items import ContentCenter

        self.db, self.settings, self.center = db, settings, ContentCenter(db, settings)

    def read(self, p: Principal, *, tenant_id: str | None = None, brand_id: str | None = None, property_id: str | None = None,
             platform: str | None = None, automation_id: str | None = None, content_id: str | None = None, role: str | None = None,
             subject: str | None = None) -> dict[str, Any]:
        admin = is_platform_admin(p)
        if subject and not admin:
            raise ClientError(404, "NOT_FOUND", "this was not found")
        if not admin:
            if tenant_id not in (None, p.scope.tenant_id) or p.scope.brand_id and brand_id not in (None, p.scope.brand_id):
                raise ClientError(404, "NOT_FOUND", "this was not found")
            tenant_id, brand_id = p.scope.tenant_id, brand_id or p.scope.brand_id
            property_id = property_id or p.scope.property_id
            if p.scope.property_id and property_id != p.scope.property_id:
                raise ClientError(404, "NOT_FOUND", "this was not found")
        if tenant_id is None:
            if any((brand_id, property_id, automation_id, content_id, role)):
                raise ClientError(422, "VALIDATION_FAILED", "name the client first")
            return self._agency(p, platform, subject)
        if content_id:
            return self._piece(p, tenant_id, content_id)
        given = {"brand": brand_id, "property": property_id, "platform": platform, "role": role, "automation": automation_id}
        return self._node(p, tenant_id, given, subject)

    # ---- agency -----------------------------------------------------------------------------------------------------------
    def _agency(self, p: Principal, platform: str | None = None, subject: str | None = None) -> dict[str, Any]:
        """All clients; with ``platform`` the clients that have work or an account there, and only that work; with ``subject`` those with a
        brand of that subject, and only the work of these brands."""
        store, op = ClientStore(self.db, self.settings), operator_tenant()
        store._audit_platform_read(p, "platform.map.viewed", {"level": "agency"})
        kids, total, by_platform, done, troubles = [], _zero(), {}, True, []
        by_subject: dict[str, dict[str, Any]] = {}
        called: dict[str, str] = {NONE: "No subject chosen"}
        streams: dict[str, dict[str, Any]] = {}
        for tid in store.tenant_ids():
            if tid == op:
                continue
            complete = content_index.refresh(self.center, tid)
            done = done and complete
            with self.db.scoped(tid) as conn:
                name = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
                brands = conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t ORDER BY brand_id"), {"t": tid}).scalars().all()
                chosen = work_streams.subjects(conn, tid, brands)
                only = [b for b in brands if chosen.get(b, (NONE,))[0] == subject] if subject else None
                if only == []:
                    continue
                here, _ = self._count(conn, tid, {}, "platform", only)
                own, _ = self._count(conn, tid, {}, "brand", only)
                made = work_streams.count(conn, tid, None, only)
                stopped = work_control.stop(conn, tid) is not None or conn.execute(text(
                    "SELECT EXISTS (SELECT 1 FROM kill_switches WHERE NOT enabled AND level='brand' AND key IN"
                    " (SELECT brand_id FROM brands WHERE tenant_id=:t AND (CAST(:o AS text[]) IS NULL OR brand_id=ANY(:o))))"), {"t": tid, "o": only}).scalar()
                there = platform is None or platform in here or conn.execute(text(
                    "SELECT EXISTS (SELECT 1 FROM social_accounts WHERE tenant_id=:t AND platform=:p AND status NOT IN"
                    " ('disabled', 'archived') AND (CAST(:o AS text[]) IS NULL OR brand_id=ANY(:o)))"), {"t": tid, "p": platform, "o": only}).scalar()
                found = work_alerts.of(conn, tid, client_name=name or tid)
                if only is not None:  # what concerns the whole client concerns these brands too
                    found = [a for a in found if a["brand_id"] is None or a["brand_id"] in only]
                standing = _standing(conn, tid)
            if not standing:
                work_streams.add(streams, made)
                called.update(chosen.values())
                for b in brands if only is None else only:
                    self._merge(by_subject.setdefault(chosen.get(b, (NONE,))[0], _zero()), own.get(b, (b, _zero()))[1])
            mine = _zero()
            for k, (_, c) in here.items():
                if platform in (None, k):
                    self._merge(mine, c)
                if standing:  # its old work has its own row and says nothing about the clients that take part
                    continue
                self._merge(by_platform.setdefault(k, _zero()), c)
                if platform in (None, k):
                    self._merge(total, c)
            if not there:
                continue
            troubles += found
            kids.append(self._child("client", tid, name or tid, mine, stopped=stopped or standing is not None,
                                    complete=complete, also=work_alerts.state_of(found), standing=standing))
        with self.db.scoped(op) as conn:
            stop = work_control.stop(conn, op)
            troubles += work_alerts.of(conn, op)
        path = [{"level": "agency", "id": "", "label": "All clients"}]
        if subject:
            path.append({"level": "subject", "id": subject, "label": self._subject_name(subject)})
        if platform:
            path.append({"level": "platform", "id": platform, "label": PLATFORM.get(platform, "No platform recorded" if platform
                                                                                    == NONE else platform)})
        out = self._out(path, kids, total, "client", stop, done, self._orbit(by_platform, {}, total), troubles, admin=True)
        if subject is None and platform is None:
            nodes = [self._child("subject", k, called[k], c, complete=done) for k, c in by_subject.items()]
            out["subjects"] = sorted(nodes, key=lambda n: (n["id"] == NONE, STATES.index(n["state"]), n["label"].lower()))
        return {**out, "streams": work_streams.shown(streams) if platform is None else None}

    def _subject_name(self, node: str) -> str:
        if node == NONE:
            return "No subject chosen"
        with self.db.scoped(operator_tenant()) as conn:
            name = conn.execute(text("SELECT name FROM taxonomy_nodes WHERE node_id::text=:n"), {"n": node}).scalar()
        if name is None:
            raise ClientError(404, "NOT_FOUND", "this was not found")
        return name

    # ---- a client and everything below it ----------------------------------------------------------------------------------
    def _node(self, p: Principal, tid: str, given: dict[str, str | None], subject: str | None = None) -> dict[str, Any]:
        complete = content_index.refresh(self.center, tid)
        order = ("brand", "property", "platform", "role", "automation")
        deepest = max((i for i, k in enumerate(order) if given[k]), default=-1)
        below = order[deepest + 1] if deepest + 1 < len(order) else "piece"
        only = self._of_subject(tid, given["brand"], subject) if subject else None
        links = self._approved_links(tid, given["brand"], only) if deepest <= 0 and not is_client(p) else None
        with self.db.scoped(tid, given["brand"]) as conn:
            if is_platform_admin(p):
                claim(conn, tid, given["brand"], platform=True)
            path = self._path(conn, p, tid, given)
            if subject:
                path.insert(1, {"level": "subject", "id": subject, "label": self._subject_name(subject)})
            stop = self._ended(conn, tid) or work_control.stop(conn, tid, given["brand"])
            troubles = None if self._outside(p) else work_alerts.of(conn, tid, given["brand"])
            if troubles and only is not None:
                troubles = [a for a in troubles if a["brand_id"] is None or a["brand_id"] in only]
            platforms, total = self._count(conn, tid, given, "platform", only)
            if below == "piece":
                kids = self._pieces(conn, tid, given)
            else:
                rows, _ = self._count(conn, tid, given, below, only)
                kids = self._children(conn, tid, given, below, rows, complete, troubles or [], only)
            accounts = {r[0]: r[1] for r in conn.execute(text(
                "SELECT platform, count(*) FROM social_accounts WHERE tenant_id=:t AND (CAST(:b AS text) IS NULL OR brand_id=:b)"
                " AND (CAST(:o AS text[]) IS NULL OR brand_id=ANY(:o)) AND status NOT IN ('disabled', 'archived') GROUP BY platform"),
                {"t": tid, "b": given["brand"], "o": only})}
            plan = self._plan(conn, tid, given["brand"], only) if deepest <= 0 else None
            # what the whole client spent or stands on is not split by subject
            whole = only is None or bool(given["brand"])
            money = self._money(conn, tid, given["brand"]) if deepest <= 0 and whole and self._sees_costs(p) else None
            basis = None if links is None or not whole else work_basis.of(conn, tid, given["brand"], links, admin=is_platform_admin(p))
            streams = work_streams.shown(work_streams.count(conn, tid, given["brand"], only)) if deepest <= 0 and not self._outside(p) else None
        if is_platform_admin(p):
            ClientStore(self.db, self.settings)._audit_platform_read(p, "platform.map.viewed", {"client": tid, "level": below})
        elif is_client(p) and stop is not None:
            stop = {**stop, "message": "Work is paused at the moment."}
        orbit = self._orbit({k: c for k, (_, c) in platforms.items()}, accounts, total) if deepest <= 1 else []
        return {**self._out(path, kids, total, below, stop, complete, orbit, troubles, admin=is_platform_admin(p)), "plan": plan,
                "money": money, "basis": basis, "streams": streams}

    def _of_subject(self, tid: str, brand: str | None, subject: str) -> list[str]:
        """The brands of this client with this subject; a brand that has another one is not found under it."""
        with self.db.scoped(tid) as conn:
            brands = conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t ORDER BY brand_id"), {"t": tid}).scalars().all()
            chosen = work_streams.subjects(conn, tid, brands)
        only = [b for b in brands if chosen.get(b, (NONE,))[0] == subject]
        if not only or brand and brand not in only:
            raise ClientError(404, "NOT_FOUND", "this was not found")
        return only

    def _approved_links(self, tid: str, brand: str | None, only: list[str] | None = None) -> list[tuple[str, str]]:
        if only is not None and not brand:
            return []  # this block is not shown for a part of a client
        with self.db.scoped(tid, brand) as conn:
            brands = [brand] if brand else [r[0] for r in conn.execute(text(
                "SELECT brand_id FROM brands WHERE tenant_id=:t AND status='active' ORDER BY brand_id"), {"t": tid})]
        links = Destinations(self.db)
        return [(b, u) for b in brands if b != NONE for u in links.approved(tid, b)]

    @staticmethod
    def _ended(conn: Connection, tid: str) -> dict[str, Any] | None:
        standing = _standing(conn, tid)
        return None if standing is None else {
            "level": standing, "message": f"This client is {standing}. No new work starts for it until it is active again."}

    @staticmethod
    def _sees_costs(p: Principal) -> bool:
        from brain_nexus.core.content_items import _costs_visible

        return _costs_visible(p) and not is_client_person(p)

    @staticmethod
    def _outside(p: Principal) -> bool:
        """Which services were asked, and what they cost, is for the people who run the platform."""
        return is_client(p) or is_client_person(p)

    @staticmethod
    def _col(level: str) -> str:
        return f"({work_streams.role_sql()})" if level == "role" else {
            "brand": "brand_id", "property": "property_id", "platform": "platform", "automation": "automation_id"}[level]

    def _where(self, given: dict[str, str | None], only: list[str] | None = None) -> tuple[str, dict[str, Any]]:
        sql, args = "tenant_id=:t", {}
        if only is not None:
            sql, args = sql + " AND brand_id=ANY(:only)", {"only": only}
        for k, v in given.items():
            if v:
                sql += f" AND {self._col(k)} IS NULL" if v == NONE else f" AND {self._col(k)}=:{k}"
                args[k] = v
        return sql, args

    def _count(self, conn: Connection, tid: str, given: dict[str, str | None], by: str, only: list[str] | None = None
               ) -> tuple[dict[str, tuple[str, dict[str, Any]]], dict[str, Any]]:
        where, args = self._where(given, only)
        out: dict[str, tuple[str, dict[str, Any]]] = {}
        total = _zero()
        for k, status, n, silent, last in conn.execute(text(
                f"SELECT coalesce({self._col(by)}, '{NONE}'), status, count(*), count(*) FILTER (WHERE status = ANY(:w) AND"
                f" updated_at < :late), max(updated_at) FROM content_index WHERE {where} GROUP BY 1, 2"),
                {**args, "t": tid, "w": list(WORKING), "late": datetime.now(timezone.utc) - SILENT}):
            for to in (out.setdefault(k, (k, _zero()))[1], total):
                _add(to, status, n, silent, last)
        return out, total

    @staticmethod
    def _merge(to: dict[str, Any], c: dict[str, Any]) -> None:
        for k in KEYS:
            to[k] += c[k]
        if c["last"] is not None and (to["last"] is None or c["last"] > to["last"]):
            to["last"] = c["last"]

    def _children(self, conn: Connection, tid: str, given: dict[str, str | None], level: str,
                  rows: dict[str, tuple[str, dict[str, Any]]], complete: bool, troubles: list[dict[str, Any]],
                  only: list[str] | None = None) -> list[dict[str, Any]]:
        a = {"t": tid, "b": given["brand"], "o": only}
        inside = " AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND (CAST(:o AS text[]) IS NULL OR brand_id=ANY(:o))"
        if level == "brand":  # also a brand, property or platform where nothing was made yet
            known = dict(conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t" + inside), a).all())
        elif level == "property":
            known = dict(conn.execute(text("SELECT property_id, slug FROM properties WHERE tenant_id=:t" + inside), a).all())
        elif level == "platform":
            known = {x: PLATFORM.get(x, x) for x in conn.execute(text(
                "SELECT DISTINCT platform FROM social_accounts WHERE tenant_id=:t AND status NOT IN ('disabled', 'archived')"
                + inside), a).scalars()}
        elif level == "role":  # only roles that have work here: a role without any would say nothing about this place
            known = {k: n for k, n in work_streams.role_names().items() if k in rows}
        else:
            known = {str(k): v for k, v in conn.execute(text("SELECT automation_id, name FROM automations WHERE tenant_id=:t"
                                                             " AND automation_id::text = ANY(:i)"), {**a, "i": list(rows)})}
        words = {"property": "No property recorded", "platform": "No platform recorded", "automation": "Started by a person",
                 "brand": "No brand recorded", "role": "No role in charge"}
        out = []
        for k in dict.fromkeys([*known, *rows]):
            label = known.get(k) or (words[level] if k == NONE else PLATFORM.get(k, k) if level == "platform" else k)
            off = level == "brand" and k != NONE and work_control.stop(conn, tid, k) is not None
            also = work_alerts.state_of([a for a in troubles if a["brand_id"] == k]) if level == "brand" else None
            out.append(self._child(level, k, str(label), rows.get(k, (k, _zero()))[1], stopped=off, complete=complete, also=also))
        return out

    def _pieces(self, conn: Connection, tid: str, given: dict[str, str | None]) -> list[dict[str, Any]]:
        where, args = self._where(given)
        out, late = [], datetime.now(timezone.utc) - SILENT
        for r in conn.execute(text(
                f"SELECT content_id, title, status, updated_at FROM content_index WHERE {where} ORDER BY updated_at DESC LIMIT 200"),
                {**args, "t": tid}).mappings():
            c = _zero()
            _add(c, r["status"], 1, int(r["status"] in WORKING and r["updated_at"] < late), r["updated_at"])
            out.append({**self._child("piece", r["content_id"], r["title"], c), "status": r["status"]})
        return out

    def _path(self, conn: Connection, p: Principal, tid: str, given: dict[str, str | None]) -> list[dict[str, Any]]:
        name = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
        if name is None:
            raise ClientError(404, "NOT_FOUND", "this was not found")
        path = [{"level": "agency", "id": "", "label": "All clients"}] if is_platform_admin(p) else []
        path.append({"level": "client", "id": tid, "label": name})
        look = {"brand": "SELECT name FROM brands WHERE tenant_id=:t AND brand_id=:v",
                "property": "SELECT slug FROM properties WHERE tenant_id=:t AND property_id=:v",
                "automation": "SELECT name FROM automations WHERE tenant_id=:t AND automation_id::text=:v"}
        none = {"brand": "No brand recorded", "property": "No property recorded", "platform": "No platform recorded",
                "automation": "Started by a person", "role": "No role in charge"}
        for k, v in given.items():
            if v:
                label = none[k] if v == NONE else PLATFORM.get(v, v) if k == "platform" else work_streams.role_names().get(
                    v) if k == "role" else conn.execute(text(look[k]), {"t": tid, "v": v}).scalar()
                if label is None:
                    raise ClientError(404, "NOT_FOUND", "this was not found")
                path.append({"level": k, "id": v, "label": label})
        return path

    # ---- numbers beside the path ----------------------------------------------------------------------------------------------
    @staticmethod
    def _plan(conn: Connection, tid: str, brand: str | None, only: list[str] | None = None) -> list[dict[str, Any]]:
        """Per brand, this month: planned pieces, and how far they are. Nothing planned is ``None``, not zero of zero."""
        first = datetime.now(timezone.utc).date().replace(day=1)
        rows = {r[0]: dict(r._mapping) for r in conn.execute(text(
            "SELECT b.brand_id, b.name, (SELECT count(*) FROM content_calendar_entries c WHERE c.tenant_id=:t AND"
            " c.brand_id=b.brand_id AND c.planned_date >= :f AND c.planned_date < :f + interval '1 month' AND c.status NOT IN"
            " ('CANCELLED', 'DISCARDED')) AS planned FROM brands b WHERE b.tenant_id=:t AND (CAST(:b AS text) IS NULL OR"
            " b.brand_id=:b) AND (CAST(:o AS text[]) IS NULL OR b.brand_id=ANY(:o)) ORDER BY b.name"), {"t": tid, "b": brand, "f": first, "o": only})}
        for b, status, n in conn.execute(text(
                "SELECT brand_id, status, count(*) FROM content_index WHERE tenant_id=:t AND (CAST(:b AS text) IS NULL OR"
                " brand_id=:b) AND created_at >= :f GROUP BY 1, 2"), {"t": tid, "b": brand, "f": first}):
            if b in rows:
                k = {"working": "proposed", "decision": "proposed", "person": "proposed", "approved": "approved",
                     "scheduled": "staged", "published": "live"}.get(GROUP.get(status, "person"))
                if k:
                    rows[b][k] = rows[b].get(k, 0) + n
        return [{"brand_id": r["brand_id"], "brand_name": r["name"], "planned": r["planned"] or None,
                 **{k: r.get(k, 0) for k in ("proposed", "approved", "staged", "live")},
                 "accepted": sum(r.get(k, 0) for k in ("approved", "staged", "live"))} for r in rows.values()]

    @staticmethod
    def _money(conn: Connection, tid: str, brand: str | None) -> dict[str, Any]:
        """This month: what was reserved for work and what was used; amounts nobody has reported stay ``None``."""
        first = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        a = {"t": tid, "b": brand, "f": first}
        w = "tenant_id=:t AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND created_at >= :f"
        est, runs, open_ = conn.execute(text(
            "SELECT sum(estimated_cost_microcredits), count(*), count(*) FILTER (WHERE estimated_cost_microcredits IS NULL)"
            f" FROM automation_runs WHERE {w} AND status NOT IN ('cancelled', 'skipped')"), a).one()
        used, real, no_price = conn.execute(text(
            "SELECT sum(cost_microcredits), count(*), count(*) FILTER (WHERE cost_microcredits IS NULL)"
            f" FROM provider_requests WHERE {w} AND NOT synthetic AND provider_id <> 'mock'"), a).one()
        return {"estimated_microcredits": int(est) if est is not None else None, "runs": runs, "runs_without_estimate": open_,
                "used_microcredits": int(used) if used is not None else None, "real_requests": real,
                "requests_without_cost": no_price}

    # ---- one piece -------------------------------------------------------------------------------------------------------------
    def _piece(self, p: Principal, tid: str, cid: str) -> dict[str, Any]:
        from brain_nexus.media import run_requests

        admin = is_platform_admin(p)
        it = self.center.get(p, cid, tenant_id=tid if admin else None)
        with self.db.scoped(tid, it["brand_id"]) as conn:
            auto = it["automation"]["automation_id"] if it["automation"] else NONE
            path = self._path(conn, p, tid, {"brand": it["brand_id"] or NONE, "property": it["property_id"] or NONE,
                                            "platform": it["platform"] or NONE, "role": work_streams.roles().get(it["format"] or "", (NONE,))[0],
                                            "automation": auto})
            stop = self._ended(conn, tid) or work_control.stop(conn, tid, it["brand_id"])
            troubles = None if self._outside(p) else work_alerts.of(conn, tid, it["brand_id"] or NONE)
            orders = [] if self._outside(p) or not it["production_run_id"] else run_requests.of_run(
                conn, tid, it["brand_id"], it["production_run_id"])
            people = None if self._outside(p) else self._people(conn, tid, cid, it)
        path.append({"level": "piece", "id": cid, "label": it["title"]})
        when = datetime.fromisoformat(it["updated_at"].replace("Z", "+00:00")) if it["updated_at"] else None
        silent = it["status"] in WORKING and (it["stalled"] or when is None or datetime.now(timezone.utc) - when > SILENT)
        broken = fits(it["timeline"])
        total = _zero()
        _add(total, it["status"], 1, int(silent), when)
        steps = [{"key": s["key"], "label": s["name"], "status": s["status"], "reason": s["reason"][:300],
                  "at": s["finished_at"] or s["started_at"]} for s in it["timeline"]]
        costs = self._sees_costs(p)
        asks = [{"what": o["role"] or o["need_id"], "provider": o["provider"], "model": o["model"], "state": o["state"],
                 "at": o["finished_at"] or o["started_at"], "note": o["note"], "real": o["real"],
                 "cost_microcredits": o["cost_microcredits"] if costs else None,
                 "reserved_microcredits": o["reserved_microcredits"] if costs else None} for o in orders]
        return {**self._out(path, [], total, None, stop, broken is None, [], troubles, admin=admin), "piece": {
            "content_id": cid, "status": it["status"], "status_label": it["status_label"], "reason": it["reason_text"],
            "required_action": it["next_step"], "broken": broken, "version": it["version"], "approval_id": None if is_client(p) else
            it["approval_id"], "steps": steps, "requests": None if self._outside(p) else asks, "costs_visible": costs,
            "people": people, "execution": it["links"]["execution"]}}

    @staticmethod
    def _people(conn: Connection, tid: str, cid: str, it: dict[str, Any]) -> list[dict[str, str]]:
        """Who has to do with this piece now. A part nobody has is left out, a program is called one."""
        called = names(conn, tid)
        holder = conn.execute(text("SELECT holder FROM piece_takeovers WHERE tenant_id=:t AND content_id=:c AND active"),
                              {"t": tid, "c": cid}).scalar()
        given = open_for(conn, tid, "hold", [cid]).get(cid) or (
            open_for(conn, tid, "approval", [str(it["approval_id"])]).get(str(it["approval_id"])) if it["approval_id"] else None)
        started = next((v["requested_by"] for v in it["versions"] if v["version"] == it["version"]), None)
        rows = (("Started by", started), ("Has it in hand", holder), ("Takes care of it", given and given["assignee"]))
        return [{"part": part, "who": "an automation" if ":" in str(a) else called.get(a, a)} for part, a in rows if a]

    # ---- shapes -----------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _child(level: str, ref: str, label: str, c: dict[str, Any], *, stopped: bool = False, complete: bool = True,
               also: str | None = None, standing: str | None = None) -> dict[str, Any]:
        state = state_of(c, stopped=stopped, complete=complete)
        return {"level": level, "id": ref, "label": label[:200], "state": min(state, also or state, key=STATES.index),
                "counts": {k: c[k] for k in KEYS}, "last_news": format_utc(c["last"]) if c["last"] else None,
                "standing": standing}

    def _orbit(self, by: dict[str, dict[str, Any]], accounts: dict[str, int], total: dict[str, Any]) -> list[dict[str, Any]]:
        """The picture of all platforms: which one is in which state. A connected platform without work is shown as empty."""
        return [{**self._child("platform", k, PLATFORM.get(k, "No platform recorded" if k == NONE else k), by.get(k, _zero())),
                 "accounts": accounts.get(k) if accounts or k in by else None}
                for k in sorted({*by, *accounts}, key=lambda x: (x == NONE, x))]

    def _out(self, path: list[dict[str, Any]], kids: list[dict[str, Any]], total: dict[str, Any], below: str | None,
             stop: dict[str, Any] | None, complete: bool, orbit: list[dict[str, Any]], troubles: list[dict[str, Any]] | None,
             *, admin: bool) -> dict[str, Any]:
        """``troubles``: open alerts and incidents of this place; ``None``: not shown to the person who asks."""
        alerts = None if troubles is None else work_alerts.shown(troubles, admin=admin)
        state = state_of(total, stopped=stop is not None, complete=complete)
        also = work_alerts.state_of(troubles or [])
        # a stopped client is seen from the agency, a serious alert on the place it belongs to and above
        worst = min([state, *(k["state"] for k in kids if not k["standing"]), *([also] if also else [])], key=STATES.index)
        kids = sorted(kids, key=lambda k: (k["standing"] is not None, STATES.index(k["state"]), k["label"].lower()))
        advice = advise(worst, alerts)
        if stop and stop["level"] in ("suspended", "archived"):
            advice = {"headline": f"This client is {stop['level']}", "text": "Make it active again on its page when that is agreed.",
                      "may_go_on": False}
        return {"path": path, "level": path[-1]["level"], "state": worst, "advice": advice, "alerts": alerts,
                "stop": {"message": stop["message"], "level": stop["level"]} if stop else None,
                "counts": {k: total[k] for k in KEYS}, "last_news": format_utc(total["last"]) if total["last"] else None,
                "read_at": format_utc(datetime.now(timezone.utc)), "complete": complete, "below": below, "children": kids,
                "platforms": orbit, "plan": None, "money": None, "basis": None, "piece": None, "subjects": None, "streams": None}


__all__ = ["KEYS", "NONE", "STATES", "WorkMap", "advise", "state_of"]
