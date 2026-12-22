"""Client team management (Mission 38 lane E; migration 0027 ``client_team_members``; sandbox, pre-T00; PROPOSED).

Why a roster table and not ``tenant_memberships`` directly: a membership (0013) is bound to an IdP identity
(``issuer`` + ``subject``), its roles and scope are immutable (revoke + new grant) and only an MFA-proven OIDC
``tenant_admin`` session may change it (``core.identity_admin``). The client dashboard manages people by
``actor_id``, display name, roles and brand. So the roster is a separate, tenant-scoped table that can only
**narrow** what a membership already allows:

* ``overlay(db, principal)`` runs on every OIDC-session request (``SandboxService.principal``). When a roster row
  exists for the session's ``(tenant, actor_id)``: ``disabled`` -> refused (``TEAM_MEMBER_DISABLED``); effective roles
  = session roles AND roster roles (empty -> ``TEAM_ROLES_EXCLUDED``); a roster brand pins a tenant-wide session to
  that brand, and a session scoped to another brand is refused (``TEAM_SCOPE_MISMATCH``). No row -> unchanged,
  unless the client setting ``team_roster_required`` is true (then ``TEAM_MEMBER_REQUIRED``).
* The roster can never add a role, a tenant or a brand: authority stays with the IdP claims AND the server-side
  membership. Dev bearer tokens (``DevTokenAuthenticator``, development/test only) are not overlaid.

Deterministic rules for changes (never an agent):
* Who: a human tenant-wide ``tenant_admin`` of that client, or a platform administrator (``require_client_admin``).
* Roles: closed allowlist ``TEAM_ROLES`` (no ``platform_admin``, no ``agent``/``automation_runner``); refused with
  ``ROLE_NOT_ALLOWED``. ``client_viewer`` stands alone; ``tenant_admin`` is tenant-wide and never combined with an
  approval power (``sandbox_approver``, ``billing_approver``: admin/approver separation, as in ``identity_admin``).
  The DB CHECKs pin the same rules.
* No self-escalation: a caller may only remove roles from / narrow / disable its own row, never add a role or widen
  its brand (``SELF_ESCALATION``).
* The last active ``tenant_admin`` of a roster can never be removed, demoted or disabled (``LAST_ADMIN``);
  changes serialize per client on an advisory lock.
* Suspended client: members can be narrowed or disabled (security response) but not added, widened or
  re-enabled (``CLIENT_SUSPENDED``); archived clients refuse every change (``CLIENT_ARCHIVED``).
* Optimistic versions (``expected_version``); every change is audited in the client's HMAC chain.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, require_client_admin, row, target_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.infra.db import Database

TEAM_ROLES = frozenset({"tenant_admin", "brand_editor", "publisher", "sandbox_reviewer", "sandbox_approver", "viewer",
                        "billing_approver", "client_viewer"})
APPROVAL_POWERS = frozenset({"sandbox_approver", "billing_approver"})
ADMIN = "tenant_admin"
_COLS = "actor_id, display_name, roles, brand_id, status, version, created_at, updated_at"


def _view(r: Any) -> dict[str, Any]:
    out = row(r)
    out["roles"] = sorted(out["roles"])
    return out


def check_roles(roles: list[str] | frozenset[str], brand_id: str | None) -> list[str]:
    rs = set(roles)
    if not rs:
        raise ClientError(422, "VALIDATION_FAILED", "at least one role is required")
    bad = rs - TEAM_ROLES
    if bad:
        raise ClientError(422, "ROLE_NOT_ALLOWED", "roles outside the client team allowlist",
                          {"not_assignable": sorted(bad), "allowed": sorted(TEAM_ROLES)})
    if "client_viewer" in rs and len(rs) > 1:
        raise ClientError(422, "VALIDATION_FAILED", "client_viewer cannot be combined with internal roles")
    if ADMIN in rs and brand_id is not None:
        raise ClientError(422, "ADMIN_SCOPE_REQUIRED", "tenant_admin is tenant-wide (brand_id must be null)")
    if ADMIN in rs and rs & APPROVAL_POWERS:
        raise ClientError(422, "ADMIN_APPROVER_SEPARATION",
                          "one member cannot hold tenant administration and an approval power")
    return sorted(rs)


def overlay(db: Database, p: Principal) -> Principal:
    """Narrow an authenticated session principal by the client's team roster (see module docstring)."""
    with db.scoped(p.scope.tenant_id) as conn:
        r = conn.execute(text("SELECT roles, brand_id, status FROM client_team_members WHERE tenant_id=:t"
                              " AND actor_id=:a"), {"t": p.scope.tenant_id, "a": p.actor_id}).mappings().first()
        required = r is None and conn.execute(text(
            "SELECT coalesce((settings->>'team_roster_required')::boolean, false) FROM tenants WHERE tenant_id=:t"),
            {"t": p.scope.tenant_id}).scalar()
    if r is None:
        if required:
            raise ClientError(403, "TEAM_MEMBER_REQUIRED", "this client requires a team roster entry")
        return p
    if r["status"] != "active":
        raise ClientError(403, "TEAM_MEMBER_DISABLED", "this team member is disabled for the client")
    roles = p.roles & frozenset(r["roles"])
    if not roles:
        raise ClientError(403, "TEAM_ROLES_EXCLUDED", "the team roster permits none of this session's roles")
    scope = p.scope
    if r["brand_id"] is not None:
        if scope.brand_id is None:
            scope = Scope(tenant_id=scope.tenant_id, brand_id=r["brand_id"], property_id=None)
        elif scope.brand_id != r["brand_id"]:
            raise ClientError(403, "TEAM_SCOPE_MISMATCH", "the session's brand is outside the member's brand")
    return replace(p, roles=roles, scope=scope)


@dataclass
class TeamStore:
    db: Database
    settings: Settings

    def _clients(self) -> ClientStore:
        return ClientStore(self.db, self.settings)

    @staticmethod
    def _lock(conn: Connection, tid: str) -> None:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('team:' || :t))"), {"t": tid})

    @staticmethod
    def _brand_ok(conn: Connection, tid: str, brand_id: str | None) -> None:
        if brand_id is not None and conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                                                 {"b": brand_id, "t": tid}).first() is None:
            raise ClientError(404, "NOT_FOUND", "brand not found in this client")

    @staticmethod
    def _writable(conn: Connection, tid: str) -> str:
        st = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
        if st is None:
            raise ClientError(404, "NOT_FOUND", "client not found")
        if st == "archived":
            raise ClientError(409, "CLIENT_ARCHIVED", "an archived client cannot change its team")
        return st

    def list(self, p: Principal, tenant_id: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        if not p.human:
            raise ClientError(403, "FORBIDDEN", "team listing is for human principals")
        b = None if is_platform_admin(p) else p.scope.brand_id
        with self.db.scoped(tid) as conn:
            items = [_view(r) for r in conn.execute(text(
                f"SELECT {_COLS} FROM client_team_members WHERE tenant_id=:t AND (CAST(:b AS text) IS NULL OR"
                f" brand_id IS NULL OR brand_id=:b) ORDER BY status, actor_id"), {"t": tid, "b": b}).mappings()]
        return {"items": items, "total": len(items)}

    def _active_admins(self, conn: Connection, tid: str) -> set[str]:
        return {r[0] for r in conn.execute(text(
            "SELECT actor_id FROM client_team_members WHERE tenant_id=:t AND status='active'"
            " AND 'tenant_admin' = ANY(roles)"), {"t": tid})}

    def add(self, p: Principal, tenant_id: str, body: dict[str, Any]) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        brand = body.get("brand_id")
        roles = check_roles(body["roles"], brand)
        if body["actor_id"] == p.actor_id and not is_platform_admin(p) and not set(roles) <= p.roles:
            raise ClientError(403, "SELF_ESCALATION", "a member cannot grant itself roles it does not hold")
        with self.db.scoped(tid) as conn:
            if self._writable(conn, tid) == "suspended":
                raise ClientError(403, "CLIENT_SUSPENDED", "a suspended client cannot add team members")
            self._lock(conn, tid)
            self._brand_ok(conn, tid, brand)
            try:
                with conn.begin_nested():
                    conn.execute(text(
                        "INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, brand_id,"
                        " created_by, updated_by) VALUES (:t, :a, :n, :r, :b, :by, :by)"),
                        {"t": tid, "a": body["actor_id"], "n": body["display_name"], "r": roles, "b": brand,
                         "by": p.actor_id})
            except IntegrityError:
                raise ClientError(409, "MEMBER_EXISTS", "this actor is already on the team") from None
            self._clients()._audit_both(conn, p, tid, "team.member_added",
                                        {"member": body["actor_id"], "roles": roles, "brand_id": brand}, brand=brand)
            return _view(conn.execute(text(f"SELECT {_COLS} FROM client_team_members WHERE tenant_id=:t AND"
                                           f" actor_id=:a"), {"t": tid, "a": body["actor_id"]}).mappings().one())

    def update(self, p: Principal, tenant_id: str, actor_id: str, body: dict[str, Any]) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        with self.db.scoped(tid) as conn:
            client_status = self._writable(conn, tid)
            self._lock(conn, tid)
            cur = conn.execute(text(f"SELECT {_COLS} FROM client_team_members WHERE tenant_id=:t AND actor_id=:a"
                                    f" FOR UPDATE"), {"t": tid, "a": actor_id}).mappings().first()
            if cur is None:
                raise ClientError(404, "MEMBER_NOT_FOUND", "team member not found")
            if cur["version"] != body["expected_version"]:
                raise ClientError(409, "VERSION_CONFLICT", "team member changed since it was read",
                                  {"version": cur["version"]})
            brand = body["brand_id"] if "brand_id" in body else cur["brand_id"]
            roles = check_roles(body["roles"], brand) if body.get("roles") is not None else sorted(cur["roles"])
            if body.get("roles") is None and "brand_id" in body:
                check_roles(roles, brand)
            status = body.get("status") or cur["status"]
            added = set(roles) - set(cur["roles"])
            widened = cur["brand_id"] is not None and brand != cur["brand_id"]
            reactivated = cur["status"] != "active" and status == "active"
            if client_status == "suspended" and (added or widened or reactivated):
                raise ClientError(403, "CLIENT_SUSPENDED",
                                  "a suspended client can only narrow or disable team access")
            if actor_id == p.actor_id and not is_platform_admin(p):
                if added or widened or reactivated:
                    raise ClientError(403, "SELF_ESCALATION", "a member cannot widen its own access",
                                      {"added_roles": sorted(added), "brand_widened": widened})
            self._brand_ok(conn, tid, brand)
            admins = self._active_admins(conn, tid)
            stays_admin = status == "active" and ADMIN in roles
            if actor_id in admins and not stays_admin and admins == {actor_id}:
                raise ClientError(409, "LAST_ADMIN", "the last active tenant_admin cannot be removed or demoted")
            conn.execute(text("UPDATE client_team_members SET roles=:r, brand_id=:b, status=:s, version=version+1,"
                              " updated_by=:by, updated_at=now() WHERE tenant_id=:t AND actor_id=:a"),
                         {"r": roles, "b": brand, "s": status, "by": p.actor_id, "t": tid, "a": actor_id})
            self._clients()._audit_both(conn, p, tid, "team.member_updated", {
                "member": actor_id, "roles_before": sorted(cur["roles"]), "roles": roles,
                "brand_before": cur["brand_id"], "brand_id": brand, "status_before": cur["status"],
                "status": status}, brand=brand)
            return _view(conn.execute(text(f"SELECT {_COLS} FROM client_team_members WHERE tenant_id=:t AND"
                                           f" actor_id=:a"), {"t": tid, "a": actor_id}).mappings().one())


__all__ = ["TeamStore", "TEAM_ROLES", "overlay", "check_roles"]
