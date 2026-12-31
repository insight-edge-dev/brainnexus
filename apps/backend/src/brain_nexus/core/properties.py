"""The properties of a brand: set up as drafts, checked, activated by a second person (Mission 45, task T16; sandbox).

A brand has one or more properties, each branded, generic (a page of its own without the brand's name) or adjacent (a page about a subject
next to the one of the brand; it names that subject and says openly who runs it). A property holds
who it is, its languages and regions, where it may send people (``property_destinations``), through which exact account it may
go out (``property_routes``), its goals, who approves, whose rights the material rests on, and a switch per function.

* Everything new is a draft with every switch without effect: ``core.property_gate`` lets work start only for an active one.
* ``dry_run`` says what would happen and what is missing. It changes nothing and starts nothing.
* An administrator asks for activation; a *different* administrator (of the client or of the platform) activates. The
  database refuses the same person too. What is missing is checked again at that moment.
* A function that is off in an active property goes on again only after a review: one administrator asks, what it needs is
  checked, and a different administrator confirms the very version that was asked for (``decide_switches``). Off counts at once.
* What a property says about who runs it is compared with the record (``core.affiliation``). A contradiction holds it. Words that cannot be
  compared are read and confirmed by the administrator who activates; an active property does not change to such words without a pause.
* A route works only with a verified permission of a connected account, and a second person confirms that permission.
* Every change needs the version that was read (two people editing at once: the second one is told) and leaves an event.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import access_grants, affiliation, page_address, places
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, ClientStore, _json, is_platform_admin, require_client_admin, row, target_tenant
from brain_nexus.core.places import FORMATS
from brain_nexus.core.property_gate import FUNCTIONS, WORDS
from brain_nexus.core.separation import is_same_person, own_accounts, verdict
from brain_nexus.core.work_people import WORK_ROLES, people
from brain_nexus.infra.db import Database
from brain_nexus.publishing.platforms import switches
from brain_nexus.publishing.platforms.descriptors import CLOSED_CODE

# How a new property starts. Always a draft with nothing switched on.
STARTS_AS: dict[str, Any] = {"status": "draft", "switches": {}, "carried_over": False}
IDENTITY = ("description", "audience", "tone", "niche", "disclosure")
RIGHTS_BASIS = ("owned", "licensed", "mixed", "unknown")
TEXT_FIELDS = ("name", "kind", "presence", "identity", "languages", "regions", "goals", "approvers", "rights")
COPIED = ("kind", "presence", "languages", "regions", "goals", "rights")  # a template never brings people, places or accounts
JSON_FIELDS = frozenset({"identity", "goals", "rights"})
ANY_FORMAT = "all_formats"  # reading figures and answering concern the account, not one format
ACTIONS = ("publish", "read_analytics", "reply")
APPROVER_ROLES = frozenset({"sandbox_approver", "sandbox_reviewer", "financial_reviewer", "tenant_admin"})
PROPOSE_ROLES = frozenset({"tenant_admin", "brand_editor", "publisher"})
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
COLS = ("property_id, brand_id, slug, name, kind, status, risk_class, presence, identity, languages, regions, goals, approvers,"
        " rights, switches, carried_over, version, created_by, created_at, updated_by, updated_at, requested_by, requested_at,"
        " activated_by, activated_at")
DEST_COLS = "destination_id, url, label, purpose, state, proposed_by, proposed_at, decided_by, decided_at, note, version"
ROUTE_COLS = ("route_id, platform, account_id, format, action, mode, evidence_state, evidence_ref, evidence_by, evidence_at,"
              " created_by, updated_by, updated_at, version")
# a connected account: by the platform's own record, not by what somebody typed
CONNECTED = ("(a.status = 'connected_synthetic' OR (a.status IN ('draft', 'pending_authorization') AND EXISTS (SELECT 1 FROM"
             " youtube_connections y WHERE y.tenant_id = a.tenant_id AND y.account_id = a.account_id AND y.status = 'connected') OR EXISTS (SELECT 1 FROM"
             " channel_connections c WHERE c.tenant_id = a.tenant_id AND c.account_id = a.account_id AND c.status = 'connected' AND NOT c.synthetic)))")


def launch_ref(property_id: str) -> str:
    """Under this name one person has the whole launch of a property (``work_assignments``, kind ``task``)."""
    return f"launch:{property_id}"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")


def event(conn: Connection, tid: str, brand: str, pid: str, what: str, actor: str, version: int, detail: dict[str, Any]) -> None:
    conn.execute(text("INSERT INTO property_events (tenant_id, brand_id, property_id, event, actor_id, version, detail) VALUES"
                      " (:t, :b, :p, :e, :a, :v, CAST(:d AS jsonb))"),
                 {"t": tid, "b": brand, "p": pid, "e": what, "a": actor, "v": version, "d": _json(detail)})


def insert(conn: Connection, tid: str, brand: str, values: dict[str, Any], actor: str, *, property_id: str | None = None,
           origin: str = "person", source_ref: str | None = None) -> str:
    """A new draft inside the caller's transaction. Without ``property_id`` the address comes from the name."""
    name = str(values.get("name") or brand).strip()
    if property_id is None:
        slug = values.get("slug") or _slug(name)
        if not SLUG.match(slug or ""):
            raise ClientError(422, "VALIDATION_FAILED", "give the property a short name with letters or digits a-z")
        property_id = f"{brand}-{slug}"
    if len(property_id) > 128:
        raise ClientError(422, "VALIDATION_FAILED", "the name is too long")
    v = {"kind": "branded", "presence": "social_only", "identity": {}, "languages": [], "regions": [], "goals": [],
         "approvers": [], "rights": {}, **{k: values[k] for k in TEXT_FIELDS if values.get(k) is not None}, "name": name[:120]}
    try:
        with conn.begin_nested():
            conn.execute(text(
                "INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class, name, kind, presence, identity,"
                " languages, regions, goals, approvers, rights, status, switches, carried_over, created_by, updated_by, source_ref)"
                " VALUES (:pid, :t, :b, :pid, :risk, :name, :kind, :presence, CAST(:identity AS jsonb), :languages, :regions,"
                " CAST(:goals AS jsonb), :approvers, CAST(:rights AS jsonb), :st, CAST(:sw AS jsonb), :co, :a, :a, :src)"),
                {**{k: _json(x) if k in JSON_FIELDS else x for k, x in v.items()}, "pid": property_id, "t": tid, "b": brand,
                 "risk": "REGULATED" if values.get("regulated") else "STANDARD", "st": STARTS_AS["status"],
                 "sw": _json(STARTS_AS["switches"]), "co": STARTS_AS["carried_over"], "a": actor, "src": source_ref})
    except IntegrityError:
        raise ClientError(409, "PROPERTY_EXISTS", "this brand already has a property with this name") from None
    event(conn, tid, brand, property_id, "created", actor, 0, {"origin": origin, "source_ref": source_ref})
    return property_id


@dataclass
class PropertyStore:
    db: Database
    settings: Settings

    # ---- reading -----------------------------------------------------------------------------------------------------
    @staticmethod
    def _may_see(p: Principal, brand: str, property_id: str | None = None) -> None:
        if p.scope.brand_id not in (None, brand) or p.scope.property_id not in (None, property_id):
            raise ClientError(404, "PROPERTY_NOT_FOUND", "property not found")

    def _row(self, conn: Connection, p: Principal | None, tid: str, pid: str, *, lock: bool = False) -> dict[str, Any]:
        r = conn.execute(text(f"SELECT {COLS} FROM properties WHERE tenant_id=:t AND property_id=:p"
                              + (" FOR UPDATE" if lock else "")), {"t": tid, "p": pid}).mappings().first()
        if r is None:
            raise ClientError(404, "PROPERTY_NOT_FOUND", "property not found")
        if p is not None:  # a pass of the system reads for nobody
            self._may_see(p, r["brand_id"], pid)
        return dict(r)

    def list(self, p: Principal, tenant_id: str | None, brand_id: str | None = None) -> list[dict[str, Any]]:
        tid = target_tenant(p, tenant_id)
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        with self.db.scoped(tid) as conn:
            rows = conn.execute(text(
                f"SELECT {', '.join('p.' + c.strip() for c in COLS.split(','))}, b.name AS brand_name,"
                " (SELECT count(*) FROM property_destinations d WHERE d.property_id=p.property_id AND d.state='approved')"
                "   AS approved_destinations,"
                " (SELECT count(*) FROM property_destinations d WHERE d.property_id=p.property_id AND d.state='proposed')"
                "   AS open_destinations,"
                " (SELECT count(*) FROM property_routes r WHERE r.property_id=p.property_id AND r.mode <> 'off') AS working_routes"
                " FROM properties p JOIN brands b ON b.brand_id=p.brand_id WHERE p.tenant_id=:t"
                " AND (CAST(:b AS text) IS NULL OR p.brand_id=:b) AND (CAST(:p AS text) IS NULL OR p.property_id=:p)"
                " ORDER BY b.name, p.brand_id, p.created_at, p.property_id"),
                {"t": tid, "b": brand_id or p.scope.brand_id, "p": p.scope.property_id}).mappings().all()
            return [self._shape(r) for r in rows]

    @staticmethod
    def _shape(r: Any) -> dict[str, Any]:
        out = row(r)
        return {**out, "name": out["name"] or out["slug"], "switches": {f: out["switches"].get(f) is True for f in FUNCTIONS}}

    def get(self, p: Principal, tenant_id: str | None, pid: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            return self._view(conn, p, tid, pid)

    def _view(self, conn: Connection, p: Principal, tid: str, pid: str) -> dict[str, Any]:
        r = self._row(conn, p, tid, pid)
        q = {"t": tid, "p": pid}
        out = self._shape(r)
        out["brand_name"] = conn.execute(text("SELECT name FROM brands WHERE brand_id=:b"), {"b": r["brand_id"]}).scalar()
        out["destinations"] = [{**row(x), "covers": page_address.covers(x["url"])} for x in conn.execute(text(
            f"SELECT {DEST_COLS} FROM property_destinations WHERE tenant_id=:t AND property_id=:p"
            " ORDER BY proposed_at, destination_id"), q).mappings()]
        out["routes"] = self._routes(conn, tid, pid)
        out["history"] = [row(x) for x in conn.execute(text(
            "SELECT event, actor_id, version, detail, created_at FROM property_events WHERE tenant_id=:t AND property_id=:p"
            " ORDER BY created_at DESC, event_id LIMIT 50"), q).mappings()]
        admin = is_platform_admin(p) or (self._is_admin(p, tid))
        out["switch_request"] = asked = self._asked(conn, tid, r)
        said = {out["requested_by"], (asked or {}).get("asked_by"), *(x["actor_id"] for x in out["history"]),
                *(x["evidence_by"] for x in out["routes"]), *(x[k] for x in out["destinations"] for k in ("proposed_by", "decided_by"))}
        out["people"] = [dict(x) for x in conn.execute(text(
            "SELECT actor_id, display_name AS name FROM client_team_members WHERE tenant_id=:t AND actor_id = ANY(:a)"
            " AND display_name IS NOT NULL ORDER BY actor_id"), {"t": tid, "a": sorted(said - {None})}).mappings()]
        mine = own_accounts(conn, tid, p, {  # one question for the page; the decisions below ask the same functions
            (asked or {}).get("asked_by"), r["requested_by"],
            *(d["proposed_by"] for d in out["destinations"] if d["state"] == "proposed"),
            *(x[k] for x in out["routes"] if x["evidence_state"] == "declared" for k in ("evidence_by", "created_by"))})
        for d in out["destinations"]:
            d.update(verdict("NOT_OPEN" if r["status"] == "archived" else self._why_not_address(p, d, mine)))
        for x in out["routes"]:
            x.update(verdict(self._why_not_proof(admin, x, mine)))
        out.update(verdict(self._why_not_activate(admin, r, mine)))
        out["may"] = {"confirm_switches": admin and asked is not None and asked["asked_by"] not in mine,
                      "edit": admin and r["status"] != "archived",
                      "request": admin and r["status"] in ("draft", "paused"),
                      "activate": out["may_decide"],
                      "propose_destination": r["status"] != "archived" and self._proposes(p),
                      "decide_destination": r["status"] != "archived" and self._decides(p)}
        return out

    def _routes(self, conn: Connection, tid: str, pid: str) -> list[dict[str, Any]]:
        return [row(x) for x in conn.execute(text(
            f"SELECT {', '.join('r.' + c.strip() for c in ROUTE_COLS.split(','))}, a.display_name AS account_name,"
            f" a.status AS account_status, coalesce({CONNECTED}, false) AS account_connected"
            " FROM property_routes r LEFT JOIN social_accounts a ON a.account_id=r.account_id"
            " WHERE r.tenant_id=:t AND r.property_id=:p ORDER BY r.platform, r.account_id, r.format, r.action"),
            {"t": tid, "p": pid}).mappings()]

    @staticmethod
    def _is_admin(p: Principal, tid: str) -> bool:
        try:
            require_client_admin(p, tid)
        except ClientError:
            return False
        return True

    @staticmethod
    def _proposes(p: Principal) -> bool:
        return is_platform_admin(p) or (p.human and not is_client(p) and bool(PROPOSE_ROLES & p.roles)
                                        and p.scope.property_id is None)

    @staticmethod
    def _decides(p: Principal) -> bool:
        return is_platform_admin(p) or (p.human and not is_client(p) and bool({"tenant_admin", "sandbox_approver"} & p.roles)
                                        and p.scope.property_id is None)

    # ---- why this person may not give the second person's yes (None: may) ---- the page and the decision ask the same -----
    @staticmethod
    def _why_not_activate(admin: bool, r: Any, mine: Collection[str]) -> str | None:
        return ("NOT_OPEN" if r["status"] != "requested" else "ROLE" if not admin else
                "OWN_WORK" if r["requested_by"] in mine else None)

    @classmethod
    def _why_not_address(cls, p: Principal, d: Any, mine: Collection[str]) -> str | None:
        return ("NOT_OPEN" if d["state"] != "proposed" else "ROLE" if not cls._decides(p) else
                "OWN_WORK" if d["proposed_by"] in mine else None)

    @staticmethod
    def _why_not_proof(admin: bool, x: Any, mine: Collection[str]) -> str | None:
        return ("NOT_OPEN" if x["evidence_state"] != "declared" else "ROLE" if not admin else
                "OWN_WORK" if x["evidence_by"] in mine or x["created_by"] in mine else
                "NOT_CONNECTED" if not x["account_connected"] else None)

    # ---- the client and the audit ------------------------------------------------------------------------------------
    @staticmethod
    def _client_open(conn: Connection, tid: str, brand: str | None = None) -> str:
        s = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
        if s is None:
            raise ClientError(404, "NOT_FOUND", "client not found")
        if s == "archived":
            raise ClientError(409, "CLIENT_ARCHIVED", "an archived client cannot be changed")
        if s == "suspended":
            raise ClientError(403, "CLIENT_SUSPENDED", "a suspended client can only switch things off")
        if brand is not None:
            b = conn.execute(text("SELECT status FROM brands WHERE tenant_id=:t AND brand_id=:b"), {"t": tid, "b": brand}).scalar()
            if b is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            if b == "archived":
                raise ClientError(409, "BRAND_ARCHIVED", "an archived brand cannot be changed")
        return str(s)

    def _record(self, conn: Connection, p: Principal, tid: str, r: dict[str, Any], what: str, detail: dict[str, Any]) -> None:
        event(conn, tid, r["brand_id"], r["property_id"], what, p.actor_id, r["version"], detail)
        ClientStore(self.db, self.settings)._audit_both(conn, p, tid, f"property.{what}",
                                                        {"property_id": r["property_id"], **detail}, brand=r["brand_id"])
        conn.execute(text("SELECT set_config('app.brand_id', '', true)"))

    @staticmethod
    def _expect(r: dict[str, Any], expected: int) -> None:
        if r["version"] != expected:
            raise ClientError(409, "VERSION_CONFLICT", "somebody else changed this property; read it again", {"version": r["version"]})
        if r["status"] == "archived":
            raise ClientError(409, "PROPERTY_ARCHIVED", "an archived property cannot be changed")

    @staticmethod
    def _set(conn: Connection, r: dict[str, Any], by: str, **values: Any) -> dict[str, Any]:
        sets = ", ".join(f"{k}=CAST(:{k} AS jsonb)" if k in JSON_FIELDS | {"switches"} else f"{k}=:{k}" for k in values)
        n = conn.execute(text(f"UPDATE properties SET {sets}, version=version+1, updated_by=:by, updated_at=now()"
                              " WHERE property_id=:pid AND version=:v"),
                         {**{k: _json(x) if k in JSON_FIELDS | {"switches"} else x for k, x in values.items()},
                          "by": by, "pid": r["property_id"], "v": r["version"]}).rowcount
        if n != 1:
            raise ClientError(409, "VERSION_CONFLICT", "somebody else changed this property; read it again")
        return {**r, **values, "version": r["version"] + 1}

    # ---- set up ------------------------------------------------------------------------------------------------------
    def create(self, p: Principal, tenant_id: str | None, brand: str, body: dict[str, Any]) -> dict[str, Any]:
        """A new draft. ``copy_from`` takes over the settings of another property of the same client (never its people,
        addresses, accounts or switches)."""
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        with self.db.scoped(tid) as conn:
            self._client_open(conn, tid, brand)
            values = dict(body)
            if (source := values.pop("copy_from", None)) is not None:
                o = self._row(conn, p, tid, source)
                taken = {k: o[k] for k in COPIED}
                taken["goals"] = [{k: v for k, v in g.items() if k not in ("owner", "due_on")} for g in o["goals"]]
                values = {**taken, **{k: v for k, v in values.items() if v is not None}}
            self._check_values(conn, tid, brand, values)
            pid = insert(conn, tid, brand, values, p.actor_id, origin="copied" if source else "person", source_ref=None)
            ClientStore(self.db, self.settings)._audit_both(conn, p, tid, "property.created",
                                                            {"property_id": pid, "copied_from": source}, brand=brand)
            conn.execute(text("SELECT set_config('app.brand_id', '', true)"))
            return self._view(conn, p, tid, pid)

    @staticmethod
    def _check_goals(conn: Connection, tid: str, brand: str, goals: list[dict[str, Any]], before: list[dict[str, Any]]) -> None:
        """Who answers for a goal works for this brand; a new date is not already over. Both may still be open."""
        who = {g["owner"] for g in goals if g.get("owner")}
        if who and (lost := sorted(who - {x["actor_id"] for x in people(conn, tid, brand, WORK_ROLES)})):
            raise ClientError(422, "GOAL_OWNER_UNKNOWN", "who answers for a goal must be an active member of the team who works for this brand",
                              {"unknown": lost})
        known, today = {g.get("due_on") for g in before}, datetime.now(timezone.utc).date().isoformat()
        if late := sorted({g["due_on"] for g in goals if g.get("due_on") and g["due_on"] < today} - known):
            raise ClientError(422, "GOAL_DATE_OVER", "the date of a goal must be today or later", {"dates": late})

    def record(self, conn: Connection, p: Principal | None, tid: str, pid: str) -> dict[str, Any]:
        return self._row(conn, p, tid, pid)

    def missing(self, conn: Connection, tid: str, r: dict[str, Any]) -> list[dict[str, Any]]:
        """The open points of a launch, by the same list as the activation."""
        return [c for c in self._checks(conn, tid, r) if not c["ok"]]

    @staticmethod
    def _goal_gaps(conn: Connection, tid: str, r: dict[str, Any]) -> list[str]:
        """What a goal still lacks to be somebody's task. A property goes live only with goals somebody answers for."""
        here = {x["actor_id"] for x in people(conn, tid, r["brand_id"], WORK_ROLES)} if any(g.get("owner") for g in r["goals"]) else set()
        today = datetime.now(timezone.utc).date().isoformat()
        out: list[str] = []
        for g in r["goals"]:
            lacks = [w for k, w in (("owner", "nobody who answers for it"), ("due_on", "no date")) if not g.get(k)]
            if lacks:
                out.append(f"Goal \"{g['metric']}\" has {' and '.join(lacks)}.")
            if g.get("owner") and g["owner"] not in here:
                out.append(f"Goal \"{g['metric']}\": {g['owner']} no longer works for this brand.")
            if g.get("due_on") and g["due_on"] < today:
                out.append(f"Goal \"{g['metric']}\": its date, {g['due_on']}, is over.")
        return out

    @staticmethod
    def _check_values(conn: Connection, tid: str, brand: str, v: dict[str, Any], before: dict[str, Any] | None = None) -> None:
        if v.get("goals"):
            PropertyStore._check_goals(conn, tid, brand, v["goals"], (before or {}).get("goals") or [])
        if v.get("approvers"):
            who = set(v["approvers"])
            known = {r["actor_id"] for r in conn.execute(text(
                "SELECT actor_id, roles FROM client_team_members WHERE tenant_id=:t AND actor_id = ANY(:a) AND status <> 'removed'"),
                {"t": tid, "a": sorted(who)}).mappings() if APPROVER_ROLES & set(r["roles"])}
            if who - known:
                raise ClientError(422, "APPROVER_UNKNOWN", "an approver must be in the client's team and allowed to approve",
                                  {"unknown": sorted(who - known)})

    def update(self, p: Principal, tenant_id: str | None, pid: str, body: dict[str, Any]) -> dict[str, Any]:
        """Describe the property. A property that waits for activation goes back to a draft: what was asked has changed."""
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        with self.db.scoped(tid) as conn:
            r = self._row(conn, p, tid, pid, lock=True)
            self._expect(r, body["expected_version"])
            self._client_open(conn, tid, r["brand_id"])
            new = {k: body[k] for k in TEXT_FIELDS if body.get(k) is not None and body[k] != r[k]}
            if body.get("regulated") is not None and body["regulated"] != (r["risk_class"] == "REGULATED"):
                if r["risk_class"] == "REGULATED" and r["status"] != "draft":
                    raise ClientError(409, "REGULATED_STAYS", "only a draft can lose the mark for regulated topics")
                new["risk_class"] = "REGULATED" if body["regulated"] else "STANDARD"
            self._check_values(conn, tid, r["brand_id"], new, r)
            if r["status"] == "active" and {"name", "kind", "identity"} & set(new):
                self._says_the_truth(conn, tid, r, {**r, **new})
            if new:
                back = r["status"] == "requested"
                r = self._set(conn, r, p.actor_id, **new, **({"status": "draft", "requested_by": None, "requested_at": None}
                                                             if back else {}))
                self._record(conn, p, tid, r, "changed", {"fields": sorted(new), "back_to_draft": back})
            return self._view(conn, p, tid, pid)

    def switch(self, p: Principal, tenant_id: str | None, pid: str, body: dict[str, Any]) -> dict[str, Any]:
        """Turn functions on or off. For a draft this is what the activation asks for. In an active property off counts at once,
        and on is a request that another administrator confirms (``decide_switches``)."""
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        want = {f: bool(v) for f, v in body["switches"].items()}
        if set(want) - set(FUNCTIONS):
            raise ClientError(422, "VALIDATION_FAILED", "unknown function", {"known": list(FUNCTIONS)})
        with self.db.scoped(tid) as conn:
            r = self._row(conn, p, tid, pid, lock=True)
            self._expect(r, body["expected_version"])
            now = {f: r["switches"].get(f) is True for f in FUNCTIONS}
            on = sorted(f for f, v in want.items() if v and not now[f])
            off = sorted(f for f, v in want.items() if not v and now[f])
            if on:  # switching off is always possible, also for a suspended client
                self._client_open(conn, tid, r["brand_id"])
            if on and r["status"] == "active":
                self._ready_for(conn, tid, r, on)
                if off:
                    now = {**now, **{f: False for f in off}}
                    r = self._set(conn, r, p.actor_id, switches=now)
                    self._record(conn, p, tid, r, "switched", {"on": [], "off": off, "reason": body["reason"], "back_to_draft": False})
                r = self._set(conn, r, p.actor_id, switches=now)  # a version of its own: the review is about exactly this one
                self._record(conn, p, tid, r, "switch_requested", {"on": on, "reason": body["reason"]})
            elif on or off:
                back = r["status"] == "requested" and bool(on)
                r = self._set(conn, r, p.actor_id, switches={**now, **want}, **(
                    {"status": "draft", "requested_by": None, "requested_at": None} if back else {}))
                self._record(conn, p, tid, r, "switched", {"on": on, "off": off, "reason": body["reason"], "back_to_draft": back})
            return self._view(conn, p, tid, pid)

    def _ready_for(self, conn: Connection, tid: str, r: dict[str, Any], on: list[str]) -> None:
        """What these functions need, as it is now: the material's rights, the brand and the accounts or addresses they use."""
        lacking = [c for c in self._checks(conn, tid, {**r, "switches": {f: True for f in on}})
                   if not c["ok"] and c["key"] in {"brand", "rights", *on}]
        if lacking:
            raise ClientError(409, "NOT_READY", lacking[0]["detail"], {"checks": lacking})

    @staticmethod
    def _asked(conn: Connection, tid: str, r: dict[str, Any]) -> dict[str, Any] | None:
        """The open request to switch functions on. It is about one version of the property: a later version ends it."""
        if r["status"] != "active":
            return None
        e = conn.execute(text("SELECT actor_id, detail, created_at FROM property_events WHERE tenant_id=:t AND property_id=:p AND"
                              " version=:v AND event='switch_requested' ORDER BY created_at DESC LIMIT 1"),
                         {"t": tid, "p": r["property_id"], "v": r["version"]}).mappings().first()
        if e is None:
            return None
        return row({"functions": e["detail"]["on"], "reason": e["detail"]["reason"], "asked_by": e["actor_id"], "asked_at": e["created_at"]})

    def decide_switches(self, p: Principal, tenant_id: str | None, pid: str, body: dict[str, Any]) -> dict[str, Any]:
        """``confirm`` (another administrator than the one who asked) or ``return``. What is needed is checked again."""
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        with self.db.scoped(tid) as conn:
            r = self._row(conn, p, tid, pid, lock=True)
            self._expect(r, body["expected_version"])
            asked = self._asked(conn, tid, r)
            if asked is None:
                raise ClientError(409, "NOTHING_ASKED", "nobody asks for this now; after a change of the property it is asked again")
            now, on = {f: r["switches"].get(f) is True for f in FUNCTIONS}, asked["functions"]
            if body["decision"] == "confirm":
                if is_same_person(conn, tid, p, asked["asked_by"]):
                    raise ClientError(403, "SELF_APPROVAL", "another administrator than the one who asked confirms")
                self._client_open(conn, tid, r["brand_id"])
                self._ready_for(conn, tid, r, on)
                now = {**now, **{f: True for f in on}}
            what = "switch_confirmed" if body["decision"] == "confirm" else "switch_returned"
            r = self._set(conn, r, p.actor_id, switches=now)
            self._record(conn, p, tid, r, what, {"on": on, "asked_by": asked["asked_by"], "asked_version": r["version"] - 1,
                                                 "reason": body["reason"]})
            return self._view(conn, p, tid, pid)

    # ---- where people are sent ---------------------------------------------------------------------------------------
    def propose_destination(self, p: Principal, tenant_id: str | None, pid: str, body: dict[str, Any]) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        if not self._proposes(p):
            raise ClientError(403, "FORBIDDEN", "an administrator, editor or publisher proposes an address")
        if (page := page_address.public(body["url"])) is None or "@" in body["url"].split("?")[0]:
            raise ClientError(422, "DESTINATION_INVALID", "give the full address, starting with https://")
        with self.db.scoped(tid) as conn:
            r = self._row(conn, p, tid, pid)
            if r["status"] == "archived":
                raise ClientError(409, "PROPERTY_ARCHIVED", "an archived property cannot be changed")
            self._client_open(conn, tid, r["brand_id"])
            # one page is on the list once, however it is written: taking it off the list then takes it off for good
            if other := next((u for u in conn.execute(text("SELECT url FROM property_destinations WHERE tenant_id=:t AND property_id=:p AND"
                                                           " state IN ('proposed', 'approved')"), {"t": tid, "p": pid}).scalars()
                              if page_address.norm(u) == page), None):
                raise ClientError(409, "DESTINATION_EXISTS", f"this page is already on the list: {other[:200]}")
            try:
                with conn.begin_nested():
                    did = conn.execute(text(
                        "INSERT INTO property_destinations (tenant_id, brand_id, property_id, url, label, purpose, proposed_by)"
                        " VALUES (:t, :b, :p, :u, :l, :pu, :a) RETURNING destination_id"),
                        {"t": tid, "b": r["brand_id"], "p": pid, "u": body["url"].strip(), "l": body["label"],
                         "pu": body["purpose"], "a": p.actor_id}).scalar_one()
            except IntegrityError:
                raise ClientError(409, "DESTINATION_EXISTS", "this address is already on the list") from None
            self._record(conn, p, tid, r, "destination_proposed", {"destination_id": str(did), "purpose": body["purpose"]})
            return self._view(conn, p, tid, pid)

    def decide_destination(self, p: Principal, tenant_id: str | None, pid: str, did: uuid.UUID, body: dict[str, Any]) -> dict[str, Any]:
        """``approve`` and ``refuse``: another person than the one who proposed it. ``withdraw``: anybody who may do either."""
        tid = target_tenant(p, tenant_id)
        what = body["decision"]
        if not (self._decides(p) or (what == "withdraw" and self._proposes(p))):
            raise ClientError(403, "FORBIDDEN", "an administrator or approver decides about an address")
        with self.db.scoped(tid) as conn:
            r = self._row(conn, p, tid, pid)
            d = conn.execute(text(f"SELECT {DEST_COLS} FROM property_destinations WHERE tenant_id=:t AND property_id=:p AND"
                                  " destination_id=:d FOR UPDATE"), {"t": tid, "p": pid, "d": did}).mappings().first()
            if d is None:
                raise ClientError(404, "NOT_FOUND", "address not found")
            if d["version"] != body["expected_version"]:
                raise ClientError(409, "VERSION_CONFLICT", "somebody else decided about this address; read it again")
            if what == "withdraw":
                if d["state"] not in ("proposed", "approved"):
                    raise ClientError(409, "ALREADY_DECIDED", "this address is no longer on the list")
            else:
                why = self._why_not_address(p, d, own_accounts(conn, tid, p, [d["proposed_by"]]))
                if why == "NOT_OPEN":
                    raise ClientError(409, "ALREADY_DECIDED", "this address was already decided")
                if why is not None:
                    raise ClientError(403, "SELF_APPROVAL", "another person than the one who proposed it decides")
                if what == "approve":
                    self._client_open(conn, tid, r["brand_id"])
            state = {"approve": "approved", "refuse": "refused", "withdraw": "withdrawn"}[what]
            conn.execute(text("UPDATE property_destinations SET state=:s, decided_by=CASE WHEN :s = 'withdrawn' AND decided_by IS"
                              " NULL THEN NULL ELSE :a END, decided_at=now(), note=:n, version=version+1 WHERE destination_id=:d"),
                         {"s": state, "a": p.actor_id, "n": body.get("note"), "d": did})
            self._record(conn, p, tid, r, f"destination_{state}", {"destination_id": str(did)})
            return self._view(conn, p, tid, pid)

    # ---- the ways out ------------------------------------------------------------------------------------------------
    def set_route(self, p: Principal, tenant_id: str | None, pid: str, body: dict[str, Any]) -> dict[str, Any]:
        """Register or change one exact way: platform, account, format and action. A new one is off and unproven."""
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        if body["action"] not in ACTIONS or body["format"] not in (FORMATS if body["action"] == "publish" else (ANY_FORMAT,)):
            raise ClientError(422, "VALIDATION_FAILED", "unknown format or action", {"formats": list(FORMATS)})
        mode = body["mode"]
        no = places.refusal(body["platform"], body["format"], body["action"], mode != "off")
        with self.db.scoped(tid) as conn:
            r = self._row(conn, p, tid, pid, lock=True)
            if r["status"] == "archived":
                raise ClientError(409, "PROPERTY_ARCHIVED", "an archived property cannot be changed")
            if mode != "off":
                self._client_open(conn, tid, r["brand_id"])
                if (why := switches.closed(conn, tid, body["platform"])):
                    raise ClientError(409, CLOSED_CODE, why)
            key = {"p": pid, "pl": body["platform"], "a": body["account_id"], "f": body["format"], "ac": body["action"]}
            cur = conn.execute(text(f"SELECT {ROUTE_COLS} FROM property_routes WHERE property_id=:p AND platform=:pl AND"
                                    " account_id=:a AND format=:f AND action=:ac FOR UPDATE"), key).mappings().first()
            if no and (cur is None or mode != "off"):  # a way out that was registered before can always be switched off
                raise ClientError(*no, {"formats": [f.key for f in places.FORMATS_OF.get(body["platform"], ())]})
            account = self._account(conn, tid, r, body["platform"], body["account_id"])
            if cur is None:
                if mode != "off":
                    raise ClientError(409, "ROUTE_NOT_VERIFIED", "register the way first and have its permission confirmed")
                rid = conn.execute(text(
                    "INSERT INTO property_routes (tenant_id, brand_id, property_id, platform, account_id, format, action,"
                    " created_by, updated_by) VALUES (:t, :b, :p, :pl, :a, :f, :ac, :by, :by) RETURNING route_id"),
                    {**key, "t": tid, "b": r["brand_id"], "by": p.actor_id}).scalar_one()
                self._record(conn, p, tid, r, "route_added", {"route_id": str(rid), "platform": body["platform"]})
                return self._view(conn, p, tid, pid)
            if cur["version"] != body.get("expected_version"):
                raise ClientError(409, "VERSION_CONFLICT", "somebody else changed this way; read it again",
                                  {"version": cur["version"]})
            if mode != "off":
                if cur["evidence_state"] != "verified":
                    raise ClientError(409, "ROUTE_NOT_VERIFIED", "another person first confirms the permission of this account")
                if not account["connected"]:
                    raise ClientError(409, "ACCOUNT_NOT_CONNECTED", "this account is not connected")
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('way:' || :t || ':' || :a))"), {"t": tid, "a": body["account_id"]})
                if body["action"] == "publish" and conn.execute(text(
                        "SELECT 1 FROM property_routes WHERE tenant_id=:t AND account_id=:a AND action='publish' AND mode <> 'off' AND"
                        " property_id <> :p AND format = ANY(:f)"), {"t": tid, "a": body["account_id"], "p": pid, "f": places.same_way(
                            body["platform"], body["format"])}).first():
                    raise ClientError(409, "ROUTE_COLLISION", "another property already uses this account for the same posts")
            try:
                with conn.begin_nested():
                    conn.execute(text("UPDATE property_routes SET mode=:m, updated_by=:by, updated_at=now(), version=version+1"
                                      " WHERE route_id=:r"), {"m": mode, "by": p.actor_id, "r": cur["route_id"]})
            except IntegrityError:
                raise ClientError(409, "ROUTE_COLLISION", "another property already uses this account for this format") from None
            self._record(conn, p, tid, r, "route_mode", {"route_id": str(cur["route_id"]), "from": cur["mode"], "to": mode})
            return self._view(conn, p, tid, pid)

    @staticmethod
    def _account(conn: Connection, tid: str, r: dict[str, Any], platform: str, account_id: str) -> dict[str, Any]:
        a = conn.execute(text(f"SELECT a.account_id, a.platform, a.property_id, a.status, {CONNECTED} AS connected FROM"
                              " social_accounts a WHERE a.tenant_id=:t AND a.brand_id=:b AND a.account_id=:a"),
                         {"t": tid, "b": r["brand_id"], "a": account_id}).mappings().first()
        if a is None or a["platform"] != platform:
            raise ClientError(404, "ACCOUNT_NOT_FOUND", "this brand has no such account on that platform")
        if a["property_id"] not in (None, r["property_id"]):
            raise ClientError(409, "ACCOUNT_OF_OTHER_PROPERTY", "this account belongs to another property of the brand")
        return dict(a)

    def route_evidence(self, p: Principal, tenant_id: str | None, pid: str, rid: uuid.UUID, body: dict[str, Any]) -> dict[str, Any]:
        """``declare``: where the permission can be found. ``verify``: another administrator looked at it and the account is
        connected. ``reset``: no longer proven; the way is off from that moment."""
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        step = body["step"]
        with self.db.scoped(tid) as conn:
            r = self._row(conn, p, tid, pid, lock=True)
            cur = conn.execute(text(f"SELECT {ROUTE_COLS} FROM property_routes WHERE tenant_id=:t AND property_id=:p AND"
                                    " route_id=:r FOR UPDATE"), {"t": tid, "p": pid, "r": rid}).mappings().first()
            if cur is None:
                raise ClientError(404, "NOT_FOUND", "way not found")
            if cur["version"] != body["expected_version"]:
                raise ClientError(409, "VERSION_CONFLICT", "somebody else changed this way; read it again",
                                  {"version": cur["version"]})
            new = {"st": "none", "ref": None, "m": "off"}
            if step != "reset":
                self._client_open(conn, tid, r["brand_id"])
            if step == "declare":
                if not body.get("reference"):
                    raise ClientError(422, "VALIDATION_FAILED", "say where the permission can be found")
                new = {"st": "declared", "ref": body["reference"], "m": "off"}
            elif step == "verify":
                why = self._why_not_proof(True, {**cur, "account_connected": True},  # the account itself is read right after
                                          own_accounts(conn, tid, p, [cur["evidence_by"], cur["created_by"]]))
                if why == "NOT_OPEN":
                    raise ClientError(409, "NOT_DECLARED", "first somebody says where the permission can be found")
                if why is not None:
                    raise ClientError(403, "SELF_APPROVAL", "another person confirms the permission")
                if not self._account(conn, tid, r, cur["platform"], cur["account_id"])["connected"]:
                    raise ClientError(409, "ACCOUNT_NOT_CONNECTED", "this account is not connected")
                new = {"st": "verified", "ref": cur["evidence_ref"], "m": cur["mode"]}
            conn.execute(text("UPDATE property_routes SET evidence_state=:st, evidence_ref=:ref, mode=:m, evidence_by=:by,"
                              " evidence_at=now(), updated_by=:by, updated_at=now(), version=version+1 WHERE route_id=:r"),
                         {**new, "by": p.actor_id, "r": rid})
            self._record(conn, p, tid, r, f"route_{new['st']}", {"route_id": str(rid)})
            return self._view(conn, p, tid, pid)

    # ---- what would happen -------------------------------------------------------------------------------------------
    def _function_checks(self, conn: Connection, tid: str, r: dict[str, Any]) -> list[dict[str, Any]]:
        """What each wanted function still needs."""
        q = {"t": tid, "b": r["brand_id"], "p": r["property_id"]}
        want = {f for f in FUNCTIONS if r["switches"].get(f) is True}
        routes = self._routes(conn, tid, r["property_id"])
        places = conn.execute(text("SELECT purpose FROM property_destinations WHERE tenant_id=:t AND property_id=:p AND"
                                   " state='approved'"), q).scalars().all()

        def ready(action: str) -> bool:
            return r["carried_over"] or any(x["action"] == action and x["mode"] != "off" and x["account_connected"] for x in routes)

        out = []
        for f, ok, detail in (
                ("publishing", ready("publish"), "Publishing needs a connected account whose permission a second person confirmed,"
                                                 " set to “a person starts it” or “automatic”."),
                ("analytics", ready("read_analytics"), "Analytics needs a connected account with a confirmed permission to read"
                                                       " its figures."),
                ("seo", r["presence"] == "website" or r["carried_over"], "Search optimisation needs a property with a website."),
                ("website", "website" in places or "article" in places or r["carried_over"],
                 "Website work needs an approved website address."),
                ("cta", bool(places) or r["carried_over"], "A call to action needs an approved address to send people to.")):
            if f in want:
                out.append({"key": f, "label": WORDS[f], "ok": bool(ok), "detail": "Ready." if ok else detail})
        return out

    @staticmethod
    def _affiliation(conn: Connection, tid: str, r: dict[str, Any]) -> affiliation.Finding:
        """What the property says about who runs it, against the client, the brand and the people who have access to it."""
        q = {"t": tid, "b": r["brand_id"]}
        client = conn.execute(text("SELECT display_name, name FROM tenants WHERE tenant_id=:t"), q).one()
        brands = conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t"), q).tuples().all()
        team = conn.execute(text("SELECT actor_id, display_name FROM client_team_members WHERE tenant_id=:t AND display_name IS NOT NULL"), q).tuples().all()
        here = {a for a, _ in team if access_grants.still_has_brand(conn, tid, a, r["brand_id"])}
        return affiliation.judge(r["kind"], {"name": r["name"], **{k: r["identity"].get(k) for k in ("description", "niche", "disclosure")}}, affiliation.Recorded(
            client=tuple(x for x in client if x), brand=tuple(n for b, n in brands if b == r["brand_id"] and n), other_brands=tuple(n for b, n in brands if b != r["brand_id"] and n),
            people=tuple(n for a, n in team if a in here), people_without=tuple(n for a, n in team if a not in here)))

    def _says_the_truth(self, conn: Connection, tid: str, old: dict[str, Any], new: dict[str, Any]) -> None:
        """A property at work changes its words: not to a contradiction, and not to something nobody has confirmed."""
        f = self._affiliation(conn, tid, new)
        if f.state == "contradicts":
            raise ClientError(409, "AFFILIATION_CONTRADICTS", f.detail, {"said": list(f.said)})
        if f.state == "unknown" and f.said != self._affiliation(conn, tid, old).said:
            raise ClientError(409, "AFFILIATION_UNCONFIRMED", f"{f.detail} Pause the property first: these words are confirmed when it is activated again.",
                              {"said": list(f.said)})

    def _checks(self, conn: Connection, tid: str, r: dict[str, Any]) -> list[dict[str, Any]]:
        def item(key: str, label: str, ok: Any, detail: str) -> dict[str, Any]:
            return {"key": key, "label": label, "ok": bool(ok), "detail": "Ready." if ok else detail}

        lost = [a for a in r["approvers"] if not access_grants.still_has_brand(conn, tid, a, r["brand_id"])]
        names = dict(conn.execute(text("SELECT actor_id, display_name FROM client_team_members WHERE tenant_id=:t AND actor_id = ANY(:a)"),
                                  {"t": tid, "a": lost}).tuples().all()) if lost else {}
        brand = conn.execute(text("SELECT status FROM brands WHERE brand_id=:b"), {"b": r["brand_id"]}).scalar()
        idn, rights, goals, runs = r["identity"], r["rights"], self._goal_gaps(conn, tid, r), self._affiliation(conn, tid, r)
        return [
            item("brand", "Brand", brand == "active", "The brand itself is not active."),
            item("identity", "Who it is", r["name"] and idn.get("description") and idn.get("audience"),
                 "Describe the property and who it is for."),
            *([item("disclosure", "Who runs it", idn.get("disclosure"),
                    f"{'A generic property' if r['kind'] == 'generic' else 'A page about a neighbouring subject'} says openly who runs it. Write that sentence.")]
              if r["kind"] != "branded" else []),
            *([item("affiliation", "What it says about who runs it", runs.state != "contradicts", runs.detail)] if runs.state != "nothing" else []),
            *([item("subject", "Its own subject", idn.get("niche"), "Name the subject next to the one of the brand.")] if r["kind"] == "adjacent" else []),
            item("languages", "Languages and regions", r["languages"] and r["regions"], "Choose at least one language and one region."),
            item("goals", "Goals", r["goals"] and not goals, " ".join(goals) or "Set at least one goal with a number."),
            item("approvers", "Approvers", r["approvers"] and not lost,
                 "Choose at least one approver." if not lost else "Cannot decide for this brand at the moment: "
                 + ", ".join(names.get(a) or a for a in lost) + ". Give access to the brand under People and access, or choose somebody else."),
            item("rights", "Rights", rights.get("basis") in RIGHTS_BASIS[:3], "Say whose material this property uses."),
            item("functions", "Functions", any(v is True for v in r["switches"].values()), "Choose at least one function."),
            *self._function_checks(conn, tid, r)]

    def dry_run(self, p: Principal, tenant_id: str | None, pid: str) -> dict[str, Any]:
        """What activation would do. Nothing is changed and nothing is started."""
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            r = self._row(conn, p, tid, pid)
            checks = self._checks(conn, tid, r)
            bad = {c["key"]: c["detail"] for c in checks if not c["ok"]}
            says = {"off": "Nothing happens.", "manual": "A person starts every action.", "automatic": "Runs by itself after the approval."}
            routes = [{"route_id": x["route_id"], "platform": x["platform"], "account": x["account_name"] or x["account_id"],
                       "format": x["format"], "action": x["action"], "mode": x["mode"],
                       "result": says[x["mode"]] if x["account_connected"] or x["mode"] == "off" else
                       "Stays closed: the account is not connected."} for x in self._routes(conn, tid, pid)]
            client = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
            functions = []
            for f in FUNCTIONS:
                want = r["switches"].get(f) is True
                functions.append({"function": f, "label": WORDS[f], "wanted": want, "would_run": want and not bad,
                                  "result": "Stays off." if not want else bad.get(f) or (
                                      "Would be open for work." if not bad else "Waits for the open points above.")})
            return {"property_id": pid, "version": r["version"], "status": r["status"], "ready": not bad, "checks": checks,
                    "functions": functions, "routes": routes, "client_active": client == "active", "changed_anything": False,
                    "to_confirm": runs.detail if (runs := self._affiliation(conn, tid, r)).state == "unknown" else None}

    # ---- activation --------------------------------------------------------------------------------------------------
    def move(self, p: Principal, tenant_id: str | None, pid: str, body: dict[str, Any]) -> dict[str, Any]:
        """``request`` → ``activate`` or ``return`` (a second person), ``pause``, ``archive``."""
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        step = body["step"]
        frm = {"request": ("draft", "paused"), "activate": ("requested",), "return": ("requested",), "pause": ("active",),
               "archive": ("draft", "requested", "active", "paused")}[step]
        with self.db.scoped(tid) as conn:
            r = self._row(conn, p, tid, pid, lock=True)
            self._expect(r, body["expected_version"])
            if r["status"] not in frm:
                raise ClientError(409, "INVALID_STATE_TRANSITION", f"a property that is {r['status']} cannot do this step",
                                  {"status": r["status"]})
            if step in ("request", "activate"):
                self._client_open(conn, tid, r["brand_id"])
                if step == "activate" and self._why_not_activate(True, r, own_accounts(conn, tid, p, [r["requested_by"]])):
                    raise ClientError(403, "SELF_APPROVAL", "another administrator than the one who asked activates")
                missing = [c for c in self._checks(conn, tid, r) if not c["ok"]]
                if missing:
                    raise ClientError(409, "NOT_READY", missing[0]["detail"], {"checks": missing})
            read: dict[str, Any] = {}
            if step == "activate" and (runs := self._affiliation(conn, tid, r)).state == "unknown":
                if not body.get("confirms_who_runs_it"):
                    raise ClientError(409, "AFFILIATION_UNCONFIRMED", f"{runs.detail} Read it and confirm that it is true.", {"said": list(runs.said)})
                read = {"confirmed_who_runs_it": list(runs.said)}
            new: dict[str, Any] = {
                "request": {"status": "requested", "requested_by": p.actor_id, "activated_by": None, "activated_at": None},
                "activate": {"status": "active", "activated_by": p.actor_id},
                "return": {"status": "draft", "requested_by": None, "requested_at": None},
                "pause": {"status": "paused"}, "archive": {"status": "archived"}}[step]
            r = self._set(conn, r, p.actor_id, **new)
            if step in ("request", "activate"):
                conn.execute(text(f"UPDATE properties SET {'requested_at' if step == 'request' else 'activated_at'}=now()"
                                  " WHERE property_id=:p"), {"p": pid})
            if step == "archive":  # the account is free for another property again
                conn.execute(text("UPDATE property_routes SET mode='off', updated_by=:a, updated_at=now(), version=version+1"
                                  " WHERE property_id=:p AND mode <> 'off'"), {"a": p.actor_id, "p": pid})
            self._record(conn, p, tid, r, {"request": "activation_requested", "activate": "activated", "return": "returned",
                                           "pause": "paused", "archive": "archived"}[step], {"reason": body["reason"], **read})
            return self._view(conn, p, tid, pid)

    def places(self, p: Principal, tenant_id: str | None, brand_id: str | None = None) -> dict[str, Any]:
        """Every property on every platform, also where it is off."""
        tid = target_tenant(p, tenant_id)
        items = [i for i in self.list(p, tid, brand_id) if i["status"] != "archived"]
        with self.db.scoped(tid) as conn:
            return places.view(conn, tid, items)

    def launch(self, p: Principal, tenant_id: str | None) -> dict[str, Any]:
        """Where the launch of this client stands: the next open step of every property. The wizard resumes from this."""
        tid = target_tenant(p, tenant_id)
        items = self.list(p, tid)
        with self.db.scoped(tid) as conn:
            t = conn.execute(text("SELECT coalesce(display_name, name) AS name, status FROM tenants WHERE tenant_id=:t"),
                             {"t": tid}).mappings().first()
            if t is None:
                raise ClientError(404, "NOT_FOUND", "client not found")
            brands = [dict(b) for b in conn.execute(text(
                "SELECT brand_id, name, status FROM brands WHERE tenant_id=:t AND (CAST(:b AS text) IS NULL OR brand_id=:b)"
                " ORDER BY name, brand_id"), {"t": tid, "b": p.scope.brand_id}).mappings()]
            limit = conn.execute(text("SELECT max_brands FROM client_entitlements WHERE tenant_id=:t"), {"t": tid}).scalar()
            forms = {r[0]: r[1].removeprefix("onboarding:") for r in conn.execute(text(
                "SELECT property_id, source_ref FROM properties WHERE tenant_id=:t AND source_ref LIKE 'onboarding:%'"), {"t": tid})}
            admin = self._is_admin(p, tid)
            mine = own_accounts(conn, tid, p, [i["requested_by"] for i in items if i["status"] == "requested"] if admin else [])
            out = []
            for i in items:
                missing = [] if i["status"] == "archived" else [
                    c["key"] for c in self._checks(conn, tid, self._row(conn, p, tid, i["property_id"])) if not c["ok"]]
                out.append({**{k: i[k] for k in ("property_id", "brand_id", "brand_name", "name", "kind", "status", "version",
                                                 "requested_by")}, "missing": missing, "from_form": forms.get(i["property_id"]),
                            **verdict(self._why_not_activate(admin, i, mine))})
        return {"tenant_id": tid, "client_name": t["name"], "client_status": t["status"], "brands": brands, "max_brands": limit,
                "properties": out, "may_edit": admin}


__all__ = ["ACTIONS", "FORMATS", "PropertyStore", "STARTS_AS", "event", "insert", "launch_ref"]
