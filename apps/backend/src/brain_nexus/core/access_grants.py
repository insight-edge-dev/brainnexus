"""A person of a client works with chosen brands or single properties (Mission 45; tasks T17, T42; migration 0067; sandbox).

``client_team_members`` says who belongs to the client and in which roles. With ``access_mode = 'selected'`` the person sees
nothing of it by that alone: each brand (or one property of a brand) needs a grant in force, with a role and, if wanted, an
end date. A grant only narrows: its role can never give a power that the team list (and the membership behind it) does not.

``resolve`` runs on every request, so a withdrawal, an end date or a changed role counts from the next request of an open
session. A new brand is closed for everybody with chosen access, unless an administrator switched on "new brands join by
themselves" for that person; then each new brand gets its own recorded grant.

Who changes access: a human administrator of the client or a platform administrator, never for themselves.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.config.settings import Settings
from brain_nexus.core.access_scope import Asked, Reading, whole_client
from brain_nexus.core.authz import Principal, is_client, property_in_scope
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, operator_tenant, require_client_admin, row, target_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.core.separation import is_same_person
from brain_nexus.infra.db import Database

ROLES = ("viewer", "analyst", "approver", "editor", "publisher", "full")
PROPERTY_ROLES = ("viewer", "analyst", "approver")
# the team role(s) a grant role needs; viewing needs none
NEEDS: dict[str, frozenset[str]] = {
    "approver": frozenset({"sandbox_approver", "sandbox_reviewer", "financial_reviewer"}),
    "editor": frozenset({"brand_editor"}), "publisher": frozenset({"publisher"})}
# what a person whose access is a single property may write: decide what is put before them, and nothing brand-wide
PROPERTY_WRITES = ("/sandbox/v1/approvals/",)
IN_FORCE = ("g.revoked_at IS NULL AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp())")
_COLS = ("grant_id, actor_id, brand_id, property_id, role, source, expires_at, created_by, created_at, revoked_at,"
         " revoked_by, revoked_reason")


def roles_of(role: str, team: frozenset[str]) -> frozenset[str]:
    """The roles of a session in one brand. Empty: the team list no longer has the power this grant names."""
    if role == "full":
        return team
    look = frozenset({"client_viewer"}) if "client_viewer" in team else frozenset({"viewer"})
    if role in ("viewer", "analyst"):
        return look
    own = team & NEEDS[role]
    return look | own if own else frozenset()


def _refuse(code: str, message: str, status: int = 403) -> ClientError:
    return ClientError(status, code, message)


# An address that names one record and no brand: the record says which brand (and property) the request is about.
_UUID = r"([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"
RECORDS = tuple((re.compile(f"^/sandbox/v1/{path}(?:/|$)"), sql) for path, sql in (
    (f"approvals/{_UUID}", "SELECT brand_id, property_id FROM approvals WHERE tenant_id=:t AND approval_id=CAST(:i AS uuid)"),
    (f"automations/runs/{_UUID}", "SELECT brand_id, NULL FROM automation_runs WHERE tenant_id=:t AND run_id=CAST(:i AS uuid)"),
    (f"automations/{_UUID}", "SELECT brand_id, NULL FROM automations WHERE tenant_id=:t AND automation_id=CAST(:i AS uuid)"),
    (f"content/items/ar-{_UUID}", "SELECT brand_id, NULL FROM automation_runs WHERE tenant_id=:t AND run_id=CAST(:i AS uuid)"),
    (f"(?:content/items/pr-|production/runs/|brain/executions/){_UUID}",
     "SELECT brand_id, property_id FROM brain_executions WHERE tenant_id=:t AND execution_id=CAST(:i AS uuid)"),
    (r"accounts/([A-Za-z0-9_.:-]{1,128})", "SELECT brand_id, property_id FROM social_accounts WHERE tenant_id=:t AND account_id=:i"),
    (r"clients/[^/]+/properties/([A-Za-z0-9_.:-]{1,128})",
     "SELECT brand_id, property_id FROM properties WHERE tenant_id=:t AND property_id=:i")))


def _record(conn: Connection, tid: str, asked: Asked) -> Asked:
    for rx, sql in RECORDS:
        if (m := rx.match(asked.path)) is not None:
            r = conn.execute(text(sql), {"t": tid, "i": m.group(1)}).first()
            return replace(asked, brand=r[0], prop=r[1] or asked.prop) if r is not None and r[0] else asked
    return asked


def resolve(conn: Connection, p: Principal, member: Any, asked: Asked | None) -> tuple[Principal, Reading | None]:
    """``p`` as the grants in force allow it, for the brand the request names. Everybody else comes back unchanged."""
    if member["access_expires_at"] is not None and member["access_expires_at"] <= datetime.now(timezone.utc):
        raise _refuse("ACCESS_EXPIRED", "your access to this client has ended")
    if member["access_mode"] != "selected":
        return p, None
    asked = asked or Asked(method="POST")  # without a request there is nothing that says "only reading"
    if not asked.by_address:
        asked = _record(conn, p.scope.tenant_id, asked)
    grants = [g for g in conn.execute(text(
        f"SELECT g.brand_id, g.property_id, g.role FROM member_access_grants g WHERE g.tenant_id=:t AND g.actor_id=:a AND"
        f" {IN_FORCE}"), {"t": p.scope.tenant_id, "a": p.actor_id}).mappings()
        if p.scope.brand_id in (None, g["brand_id"]) and (g["property_id"] is None or property_in_scope(p, g["property_id"]))
        and roles_of(g["role"], p.roles)]
    if not grants:
        raise _refuse("ACCESS_NONE", "no brand is open to you at the moment; ask an administrator of your organization")
    if asked.conflict:
        raise _refuse("SCOPE_DENIED", "the request names two brands")
    brands = {g["brand_id"] for g in grants}
    brand = asked.brand
    if brand is not None and brand not in brands:
        if asked.by_address or not asked.reads:
            raise _refuse("SCOPE_DENIED", "brand is outside the authenticated scope")
        brand = None  # the page still shows a brand that was withdrawn: its lists must keep working
    if brand is None and len(brands) == 1:
        brand = next(iter(brands))
    if brand is None:
        return _overview(p, grants, brands, asked)
    return _one_brand(p, [g for g in grants if g["brand_id"] == brand], brand, asked)


def _overview(p: Principal, grants: list[Any], brands: set[str], asked: Asked) -> tuple[Principal, Reading]:
    if not asked.reads:
        raise _refuse("BRAND_REQUIRED", "name the brand this is for", 422)
    full = frozenset(g["brand_id"] for g in grants if g["property_id"] is None)
    props = frozenset(g["property_id"] for g in grants if g["property_id"] is not None)
    # across several brands with different roles only looking is certain
    return (replace(p, roles=roles_of("viewer", p.roles), brands=full, properties=props,
                    access_role="viewer" if any(g["role"] == "viewer" for g in grants) else "analyst"),
            Reading(full, props, frozenset(brands)))


def _one_brand(p: Principal, grants: list[Any], brand: str, asked: Asked) -> tuple[Principal, Reading | None]:
    whole = next((g for g in grants if g["property_id"] is None), None)
    single = {g["property_id"]: g for g in grants if g["property_id"] is not None}
    if whole is not None:
        me = replace(p, roles=roles_of(whole["role"], p.roles), brands=frozenset({brand}), access_role=whole["role"],
                     # Mission 46: an account that is limited to one property stays limited to it, whatever is granted
                     scope=Scope(tenant_id=p.scope.tenant_id, brand_id=brand, property_id=p.scope.property_id))
        return me, Reading(frozenset({brand}), frozenset(), frozenset({brand})) if asked.reads else None
    prop = asked.prop
    if prop is not None and prop not in single:
        raise _refuse("SCOPE_DENIED", "property is outside the authenticated scope")
    if prop is None and len(single) == 1:
        prop = next(iter(single))
    if not asked.reads:
        if prop is None:
            raise _refuse("PROPERTY_REQUIRED", "name the property this is for", 422)
        if not asked.path.startswith(PROPERTY_WRITES):
            raise _refuse("PROPERTY_ACCESS_ONLY", "your access is one property; this change concerns the whole brand")
    used = [single[prop]] if prop else list(single.values())
    role = used[0]["role"] if len(used) == 1 else "viewer"
    return (replace(p, roles=roles_of(role, p.roles), brands=frozenset(), properties=frozenset(g["property_id"] for g in used),
                    access_role=role, scope=Scope(tenant_id=p.scope.tenant_id, brand_id=brand, property_id=prop)),
            Reading(frozenset(), frozenset(g["property_id"] for g in used), frozenset({brand})) if asked.reads else None)


def without_entry(p: Principal) -> Principal:
    """An account that is not in the client's team list. It never gets more than ``first_mode`` would give it: an
    administrator works for the whole client, an account for one brand (its membership names it) works for that brand, and
    everybody else works for chosen brands, of which nobody has chosen any yet. The operator's own people are no client's team."""
    if p.scope.tenant_id == operator_tenant() or "tenant_admin" in p.roles or p.scope.brand_id is not None:
        return p
    raise _refuse("ACCESS_NONE", "no brand is open to you at the moment; ask an administrator of your organization")


def may_analyse(p: Principal) -> bool:
    """Figures and downloads: everybody the roles allow, except a person who was given access only to look."""
    return p.access_role != "viewer"


def require_analyst(p: Principal) -> None:
    if not may_analyse(p):
        raise _refuse("ANALYST_REQUIRED", "your access is for viewing only; figures and downloads need the analyst role")


def still_has_brand(conn: Connection, tenant_id: str, actor_id: str, brand_id: str) -> bool:
    """Background work a person started: may that person still work for this brand now? Somebody without a team entry is judged
    by the membership as in ``without_entry``; the system's own identities have neither and are not limited here."""
    m = conn.execute(text("SELECT status, brand_id, access_mode, access_expires_at <= clock_timestamp() AS over FROM"
                          " client_team_members WHERE tenant_id=:t AND actor_id=:a"),
                     {"t": tenant_id, "a": actor_id}).mappings().first()
    if m is None:
        known, may = conn.execute(text(
            "SELECT count(*) > 0, coalesce(bool_or(active AND (brand_id=:b OR (brand_id IS NULL AND 'tenant_admin'=ANY(roles)))), false)"
            " FROM tenant_memberships WHERE tenant_id=:t AND actor_id=:a"), {"t": tenant_id, "a": actor_id, "b": brand_id}).one()
        return may or not known or tenant_id == operator_tenant()
    if m["status"] != "active" or m["over"] or m["brand_id"] not in (None, brand_id):
        return False
    return m["access_mode"] != "selected" or conn.execute(text(
        f"SELECT 1 FROM member_access_grants g WHERE g.tenant_id=:t AND g.actor_id=:a AND g.brand_id=:b AND"
        f" g.property_id IS NULL AND g.role NOT IN ('viewer', 'analyst') AND {IN_FORCE}"),
        {"t": tenant_id, "a": actor_id, "b": brand_id}).first() is not None


# ---- inside the caller's transaction (team list, new brand) ----------------------------------------------------------
def _check_role(role: str, team: Any, property_id: str | None) -> None:
    if role not in ROLES:
        raise _refuse("VALIDATION_FAILED", "unknown access role", 422)
    if property_id is not None and role not in PROPERTY_ROLES:
        raise _refuse("PROPERTY_ROLE_NOT_ALLOWED", "for a single property a person can look, analyse or approve", 422)
    if not roles_of(role, frozenset(team)):
        raise ClientError(409, "ROLE_NOT_HELD", f"this person has no team role that covers {role!r}; change the team roles first",
                          {"role": role, "one_of": sorted(NEEDS[role])})


def _give(conn: Connection, tid: str, actor: str, brand: str, prop: str | None, role: str, expires: Any, by: str,
          source: str = "person") -> None:
    conn.execute(text("INSERT INTO member_access_grants (tenant_id, actor_id, brand_id, property_id, role, expires_at,"
                      " created_by, source) VALUES (:t, :a, :b, :p, :r, :x, :by, :s)"),
                 {"t": tid, "a": actor, "b": brand, "p": prop, "r": role, "x": expires, "by": by, "s": source})


def open_brands(conn: Connection, tid: str) -> list[str]:
    return list(conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t AND status <> 'archived' ORDER BY brand_id"),
                             {"t": tid}).scalars())


def for_whole_client(roles: Iterable[str]) -> bool:
    """An administrator, and (Mission 47) a billing approver, who settles and allows the money of a whole client: that right never
    counts for a single brand. Together with other roles it does not open every brand to them (``team.money_role`` refuses that)."""
    rs = set(roles)
    return "tenant_admin" in rs or rs == {"billing_approver"}


def first_mode(roles: Iterable[str], brand: str | None) -> tuple[str, bool]:
    """(access_mode, include_new_brands) of a new entry in the team list: an administrator or a billing approver works for the
    whole client, now and later; one brand is one brand; everybody else works for the brands that are chosen."""
    if for_whole_client(roles):
        return "all", True
    return ("all", False) if brand else ("selected", False)


def start_all_of_today(conn: Connection, tid: str, actor: str, by: str, *, closed: bool = False) -> list[str]:
    """A person for "all brands": every brand there is now, each as its own grant. A later brand stays closed.
    The entry in the team list already says so (``first_mode``)."""
    have = set(conn.execute(text(f"SELECT g.brand_id FROM member_access_grants g WHERE g.tenant_id=:t AND g.actor_id=:a AND"
                                 f" g.property_id IS NULL AND g.revoked_at IS NULL"), {"t": tid, "a": actor}).scalars())
    todo = [] if closed else [b for b in open_brands(conn, tid) if b not in have]
    for b in todo:
        _give(conn, tid, actor, b, None, "full", None, by)
    return todo


def withdraw_all(conn: Connection, tid: str, actor: str, by: str, reason: str) -> int:
    return conn.execute(text("UPDATE member_access_grants SET revoked_at=clock_timestamp(), revoked_by=:by, revoked_reason=:r"
                             " WHERE tenant_id=:t AND actor_id=:a AND revoked_at IS NULL"),
                        {"t": tid, "a": actor, "by": by, "r": reason[:500]}).rowcount


def include_new_brand(conn: Connection, tid: str, brand: str, by: str) -> list[str]:
    """The new brand joins for the people for whom an administrator switched that on, one recorded grant each."""
    people = conn.execute(text(
        "SELECT actor_id, include_role, access_expires_at FROM client_team_members WHERE tenant_id=:t AND"
        " access_mode='selected' AND include_new_brands AND status IN ('active', 'invited') ORDER BY actor_id"),
        {"t": tid}).mappings().all()
    for m in people:
        _give(conn, tid, m["actor_id"], brand, None, m["include_role"], m["access_expires_at"], by, "new_brand")
    return [m["actor_id"] for m in people]


@dataclass
class AccessStore:
    db: Database
    settings: Settings

    def _member(self, conn: Connection, tid: str, actor: str, *, lock: bool = False) -> dict[str, Any]:
        m = conn.execute(text("SELECT actor_id, display_name, roles, brand_id, status, version, access_mode, include_new_brands,"
                              " include_role, access_expires_at FROM client_team_members WHERE tenant_id=:t AND actor_id=:a"
                              + (" FOR UPDATE" if lock else "")), {"t": tid, "a": actor}).mappings().first()
        if m is None:
            raise ClientError(404, "MEMBER_NOT_FOUND", "team member not found")
        return dict(m)

    def _view(self, conn: Connection, tid: str, m: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        names = {r[0]: r[1] for r in conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t"), {"t": tid})}
        items = []
        for g in conn.execute(text(f"SELECT {_COLS} FROM member_access_grants WHERE tenant_id=:t AND actor_id=:a"
                                   " ORDER BY revoked_at IS NOT NULL, created_at DESC, grant_id LIMIT 200"),
                              {"t": tid, "a": m["actor_id"]}).mappings():
            state = "withdrawn" if g["revoked_at"] else "ended" if g["expires_at"] and g["expires_at"] <= now else "active"
            items.append({**row(g), "brand_name": names.get(g["brand_id"], g["brand_id"]), "state": state})
        # Mission 46: the limit of the account itself; no grant goes beyond it
        limits = conn.execute(text(
            "SELECT DISTINCT s.brand_id, s.property_id, coalesce(q.name, q.slug, s.property_id) AS name FROM tenant_memberships s LEFT JOIN"
            " properties q ON q.property_id=s.property_id AND q.tenant_id=s.tenant_id WHERE s.tenant_id=:t AND s.actor_id=:a AND s.active"),
            {"t": tid, "a": m["actor_id"]}).mappings().all()
        only = limits[0] if len(limits) == 1 and limits[0]["property_id"] is not None else None
        out = {k: v for k, v in row(m).items()}
        return {**out, "roles": sorted(m["roles"]), "grants": items,
                "ended": m["access_expires_at"] is not None and m["access_expires_at"] <= now,
                "possible_roles": [r for r in ROLES if roles_of(r, frozenset(m["roles"]))],
                "whole_client": m["access_mode"] == "all" and m["brand_id"] is None and only is None,
                "only_property": dict(only) if only else None}

    def get(self, p: Principal, tenant_id: str, actor: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        if actor != p.actor_id:
            require_client_admin(p, tid)
            with self.db.scoped(tid) as conn:
                return self._view(conn, tid, self._member(conn, tid, actor))
        with whole_client(), self.db.scoped(tid) as conn:  # only the rows about this person, whichever brand is open
            return self._view(conn, tid, self._member(conn, tid, actor))

    def set(self, p: Principal, tenant_id: str, actor: str, body: dict[str, Any]) -> dict[str, Any]:
        """The person's access exactly as given: what is missing is withdrawn, what is new is granted, the rest stays."""
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        with self.db.scoped(tid) as conn:
            client = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
            if client in (None, "archived"):
                raise ClientError(409, "CLIENT_ARCHIVED", "an archived client cannot change its team")
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('team:' || :t))"), {"t": tid})
            if is_same_person(conn, tid, p, actor):
                raise ClientError(403, "SELF_ESCALATION", "somebody else changes your own access")
            m = self._member(conn, tid, actor, lock=True)
            self._changeable(m, body["expected_version"])
            now = datetime.now(timezone.utc)
            ends = body.get("access_expires_at")
            wanted = self._wanted(conn, tid, m, body["grants"], now)
            if ends is not None and ends <= now:
                raise ClientError(422, "END_IN_THE_PAST", "the end date is in the past; withdraw the access instead")
            if body["include_new_brands"]:
                _check_role(body.get("include_role") or "", m["roles"], None)
            have = {(g["brand_id"], g["property_id"]): dict(g) for g in conn.execute(text(
                "SELECT grant_id, brand_id, property_id, role, expires_at FROM member_access_grants WHERE tenant_id=:t AND"
                " actor_id=:a AND revoked_at IS NULL"), {"t": tid, "a": actor}).mappings()}
            gone = [g for k, g in have.items() if k not in wanted or (g["role"], g["expires_at"]) != wanted[k]]
            new = {k: v for k, v in wanted.items() if k not in have or (have[k]["role"], have[k]["expires_at"]) != v}
            if client == "suspended" and (new or body["include_new_brands"]):
                raise ClientError(403, "CLIENT_SUSPENDED", "a suspended client can only take access away")
            for g in gone:
                self._withdraw(conn, g["grant_id"], p.actor_id, body["reason"])
            for (b, prop), (role, x) in new.items():
                _give(conn, tid, actor, b, prop, role, x, p.actor_id)
            conn.execute(text("UPDATE client_team_members SET access_mode='selected', brand_id=NULL, include_new_brands=:n,"
                              " include_role=:ir, access_expires_at=:x, version=version+1, updated_by=:by, updated_at=now()"
                              " WHERE tenant_id=:t AND actor_id=:a"),
                         {"n": body["include_new_brands"], "ir": body.get("include_role") if body["include_new_brands"] else None,
                          "x": ends, "by": p.actor_id, "t": tid, "a": actor})
            ClientStore(self.db, self.settings)._audit_both(conn, p, tid, "team.access_changed", {
                "member": actor, "reason": body["reason"], "given": [[b, x, r[0]] for (b, x), r in new.items()],
                "withdrawn": [[g["brand_id"], g["property_id"], g["role"]] for g in gone],
                "include_new_brands": body["include_new_brands"], "access_expires_at": ends.isoformat() if ends else None})
        with self.db.scoped(tid) as conn:
            return self._view(conn, tid, self._member(conn, tid, actor))

    def withdraw(self, p: Principal, tenant_id: str, actor: str, grant_id: Any, reason: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        with self.db.scoped(tid) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('team:' || :t))"), {"t": tid})
            m = self._member(conn, tid, actor, lock=True)
            g = conn.execute(text("SELECT grant_id, brand_id, property_id, role, revoked_at FROM member_access_grants WHERE"
                                  " tenant_id=:t AND actor_id=:a AND grant_id=:g"),
                             {"t": tid, "a": actor, "g": grant_id}).mappings().first()
            if g is None:
                raise ClientError(404, "NOT_FOUND", "access not found")
            if g["revoked_at"] is not None:
                raise ClientError(409, "ALREADY_WITHDRAWN", "this access was already withdrawn")
            self._withdraw(conn, g["grant_id"], p.actor_id, reason)
            conn.execute(text("UPDATE client_team_members SET version=version+1, updated_by=:by, updated_at=now() WHERE"
                              " tenant_id=:t AND actor_id=:a"), {"by": p.actor_id, "t": tid, "a": actor})
            ClientStore(self.db, self.settings)._audit_both(conn, p, tid, "team.access_withdrawn", {
                "member": actor, "brand": g["brand_id"], "property": g["property_id"], "role": g["role"], "reason": reason},
                brand=g["brand_id"])
            conn.execute(text("SELECT set_config('app.brand_id', '', true)"))
            return self._view(conn, tid, self._member(conn, tid, m["actor_id"]))

    @staticmethod
    def _withdraw(conn: Connection, grant_id: Any, by: str, reason: str) -> None:
        conn.execute(text("UPDATE member_access_grants SET revoked_at=clock_timestamp(), revoked_by=:by, revoked_reason=:r"
                          " WHERE grant_id=:g AND revoked_at IS NULL"), {"by": by, "r": reason[:500], "g": grant_id})

    @staticmethod
    def _changeable(m: dict[str, Any], expected: int) -> None:
        if m["version"] != expected:
            raise ClientError(409, "VERSION_CONFLICT", "somebody else changed this person's access; read it again",
                              {"version": m["version"]})
        if m["status"] == "removed":
            raise ClientError(409, "MEMBER_NOT_EDITABLE", "a removed member cannot be edited")
        if "tenant_admin" in m["roles"]:
            raise ClientError(409, "ADMIN_SEES_EVERYTHING", "an administrator works for the whole client, new brands included;"
                                                            " change the team role first")
        if for_whole_client(m["roles"]):
            raise ClientError(409, "ADMIN_SEES_EVERYTHING", "a billing approver works for the whole client; change the team role first")

    @staticmethod
    def _wanted(conn: Connection, tid: str, m: dict[str, Any], grants: list[dict[str, Any]], now: datetime
                ) -> dict[tuple[str, str | None], tuple[str, datetime | None]]:
        brands = set(open_brands(conn, tid))
        props = {r[0]: r[1] for r in conn.execute(text("SELECT property_id, brand_id FROM properties WHERE tenant_id=:t"),
                                                  {"t": tid})}
        out: dict[tuple[str, str | None], tuple[str, datetime | None]] = {}
        for g in grants:
            b, prop, x = g["brand_id"], g.get("property_id"), g.get("expires_at")
            if b not in brands or (prop is not None and props.get(prop) != b):
                raise ClientError(404, "NOT_FOUND", "brand or property not found in this client")
            _check_role(g["role"], m["roles"], prop)
            if x is not None and x <= now:
                raise ClientError(422, "END_IN_THE_PAST", "the end date is in the past; leave this access out instead")
            if (b, prop) in out:
                raise ClientError(422, "VALIDATION_FAILED", "the same brand or property is named twice")
            out[(b, prop)] = (g["role"], x)
        if any((b, None) in out for b, prop in out if prop is not None):
            raise ClientError(422, "VALIDATION_FAILED", "a person has either the whole brand or single properties of it")
        return out


__all__ = ["AccessStore", "PROPERTY_ROLES", "ROLES", "include_new_brand", "may_analyse", "open_brands", "require_analyst",
           "resolve", "roles_of", "first_mode", "for_whole_client", "start_all_of_today", "still_has_brand", "withdraw_all", "without_entry"]
