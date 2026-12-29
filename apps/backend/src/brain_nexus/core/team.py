"""Client team management (Mission 38 lane E; migration 0027 ``client_team_members``; sandbox, pre-T00; PROPOSED).

Why a roster table and not ``tenant_memberships`` directly: a membership (0013) is bound to an IdP identity
(``issuer`` + ``subject``), its roles and scope are immutable (revoke + new grant) and only an MFA-proven OIDC
``tenant_admin`` session may change it (``core.identity_admin``). The client dashboard manages people by
``actor_id``, display name, roles and brand. So the roster is a separate, tenant-scoped table that can only
**narrow** what a membership already allows:

* ``overlay(db, principal)`` runs on every OIDC-session request (``SandboxService.principal``). When a roster row
  exists for the session's ``(tenant, actor_id)``: ``disabled`` -> refused (``TEAM_MEMBER_DISABLED``); effective roles
  = session roles AND roster roles (empty -> ``TEAM_ROLES_EXCLUDED``); a roster brand pins a tenant-wide session to
  that brand, and a session scoped to another brand is refused (``TEAM_SCOPE_MISMATCH``). No row -> what a new row
  would start with (``access_grants.without_entry``): an administrator and a one-brand membership as they are, anybody else
  nothing (``ACCESS_NONE``); with the client setting ``team_roster_required`` everybody is refused (``TEAM_MEMBER_REQUIRED``).
* The roster can never add a role, a tenant or a brand: authority stays with the IdP claims AND the server-side
  membership. Dev bearer tokens (``DevTokenAuthenticator``, development/test only) are not overlaid.

Deterministic rules for changes (never an agent):
* Who: a human tenant-wide ``tenant_admin`` of that client, or a platform administrator (``require_client_admin``).
* Roles: closed allowlist ``TEAM_ROLES`` (no ``platform_admin``, no ``agent``/``automation_runner``); refused with
  ``ROLE_NOT_ALLOWED``. ``client_viewer`` stands alone; ``tenant_admin`` is tenant-wide and never combined with an
  approval power (``sandbox_approver``, ``billing_approver``: admin/approver separation, as in ``identity_admin``).
  The DB CHECKs pin the same rules.
* The two people of a release (``release_reviewer``, ``release_human``; ADR-0075, ADR-0083; migration 0135) are appointed by a
  platform administrator alone, and one member never holds both (``release_role``). Which of them may act on one publication is
  still decided there, person by person (``publishing.manual_release``).
* No self-escalation: a caller may only remove roles from / narrow / disable its own row, never add a role or widen
  its brand (``SELF_ESCALATION``).
* The last active ``tenant_admin`` of a roster can never be removed, demoted or disabled (``LAST_ADMIN``);
  changes serialize per client on an advisory lock.
* Suspended client: members can be narrowed or disabled (security response) but not added, widened or
  re-enabled (``CLIENT_SUSPENDED``); archived clients refuse every change (``CLIENT_ARCHIVED``).
* Optimistic versions (``expected_version``); every change is audited in the client's HMAC chain.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import access_grants
from brain_nexus.core.access_scope import Asked, Reading
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, operator_tenant, require_client_admin, row, target_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.core.platform_admins import not_in_a_team_list
from brain_nexus.core.separation import is_same_person
from brain_nexus.infra.db import Database

TEAM_ROLES = frozenset({"tenant_admin", "brand_editor", "publisher", "sandbox_reviewer", "sandbox_approver", "viewer",
                        "billing_approver", "client_viewer",
                        "financial_reviewer",  # Mission 39 lane H: financial/regulated sign-off (approval power)
                        "release_reviewer", "release_human"})  # the independent review and the GO of a real publication
RELEASE = frozenset({"release_reviewer", "release_human"})
APPROVAL_POWERS = frozenset({"sandbox_approver", "billing_approver", "financial_reviewer"}) | RELEASE
ADMIN, MONEY = "tenant_admin", "billing_approver"
BY_PLATFORM = RELEASE | {MONEY}  # roles only a platform administrator gives
_COLS = ("actor_id, display_name, roles, brand_id, account_ids, status, status_reason, version, created_at,"
         " updated_at, access_mode, include_new_brands, access_expires_at")
# Mission 39 lane H: member lifecycle (invited -> active -> suspended -> removed; Mission 38 "disabled" stays valid).
LIFECYCLE: dict[str, frozenset[str]] = {
    "invited": frozenset({"removed"}),  # invited -> active happens only by accepting the invitation
    "active": frozenset({"suspended", "removed"}),
    "suspended": frozenset({"active", "removed"}),
    "disabled": frozenset({"active", "suspended", "removed"}),
    "removed": frozenset(),
}
STATUS_REFUSAL = {"disabled": "TEAM_MEMBER_DISABLED", "suspended": "TEAM_MEMBER_SUSPENDED",
                  "removed": "TEAM_MEMBER_REMOVED", "invited": "TEAM_MEMBER_NOT_ACTIVE"}


def _view(r: Any) -> dict[str, Any]:
    out = row(r)
    out["roles"] = sorted(out["roles"])
    if out.get("account_ids") is not None:
        out["account_ids"] = sorted(out["account_ids"])
    return out


def check_accounts(conn: Connection, tid: str, brand_id: str | None, account_ids: list[str] | None) -> list[str] | None:
    """Account scope (Mission 39 lane H): every account must exist in the client (and in the member's brand)."""
    if account_ids is None:
        return None
    ids = sorted(set(account_ids))
    if not ids:
        raise ClientError(422, "VALIDATION_FAILED", "account_ids must be null (all accounts) or a non-empty list")
    found = {r[0]: r[1] for r in conn.execute(text(
        "SELECT account_id, brand_id FROM social_accounts WHERE tenant_id=:t AND account_id = ANY(:a)"),
        {"t": tid, "a": ids})}
    bad = [a for a in ids if a not in found or (brand_id is not None and found[a] != brand_id)]
    if bad:
        raise ClientError(404, "ACCOUNT_NOT_FOUND", "account not found in this client / brand", {"accounts": bad})
    return ids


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
    if ADMIN in rs and rs & APPROVAL_POWERS:  # includes financial_reviewer (Mission 39 lane H)
        raise ClientError(422, "ADMIN_APPROVER_SEPARATION",
                          "one member cannot hold tenant administration and an approval power")
    if RELEASE <= rs:
        raise ClientError(422, "RELEASE_SEPARATION", "the review and the GO of a publication belong to two different people: choose one of the two roles")
    return sorted(rs)


def money_role(p: Principal, roles: Iterable[str], brand: str | None) -> None:
    """Mission 47: a billing approver decides about money the platform pays, so an administrator of the client cannot appoint one;
    taking the role away stays open to them. It counts for a whole client only (``access_grants.for_whole_client``), so it is given
    alone: with a brand or beside other roles it would look given and do nothing."""
    if MONEY not in roles:
        return
    if not is_platform_admin(p):
        raise ClientError(403, "ROLE_BY_PLATFORM", "only the platform administrator makes somebody a billing approver")
    if set(roles) != {MONEY} or brand is not None:
        raise ClientError(422, "ROLE_ALONE", "a billing approver has no other role and is there for the whole client: choose this role alone, and all brands")


def release_role(p: Principal, roles: Iterable[str]) -> None:
    """Whoever reviews or gives the GO stands between a client's content and the public. An administrator of the client cannot appoint
    that person; taking the role away stays open to them."""
    if RELEASE & set(roles) and not is_platform_admin(p):
        raise ClientError(403, "ROLE_BY_PLATFORM", "only the platform administrator makes somebody a release reviewer or a release approver")


def overlay(db: Database, p: Principal, asked: Asked | None = None) -> Principal:
    """``narrowed`` without what the request may read."""
    return narrowed(db, p, asked)[0]


def narrowed(db: Database, p: Principal, asked: Asked | None = None) -> tuple[Principal, Reading | None]:
    """Narrow an authenticated session principal by the client's team roster (see module docstring), and, for a person with
    chosen access, by the grants in force (Mission 45, ``core.access_grants``)."""
    with db.scoped(p.scope.tenant_id) as conn:
        r = conn.execute(text("SELECT roles, brand_id, status, account_ids, access_mode, access_expires_at FROM"
                              " client_team_members WHERE tenant_id=:t AND actor_id=:a"),
                         {"t": p.scope.tenant_id, "a": p.actor_id}).mappings().first()
        required = r is None and conn.execute(text(
            "SELECT coalesce((settings->>'team_roster_required')::boolean, false) FROM tenants WHERE tenant_id=:t"),
            {"t": p.scope.tenant_id}).scalar()
    if r is None:
        if required:
            raise ClientError(403, "TEAM_MEMBER_REQUIRED", "this client requires a team roster entry")
        return access_grants.without_entry(p), None
    if r["status"] != "active":
        raise ClientError(403, STATUS_REFUSAL.get(r["status"], "TEAM_MEMBER_DISABLED"),
                          f"this team member is {r['status']} for the client")
    roles = p.roles & frozenset(r["roles"])
    if not roles:
        raise ClientError(403, "TEAM_ROLES_EXCLUDED", "the team roster permits none of this session's roles")
    scope = p.scope
    if r["brand_id"] is not None:
        if scope.brand_id is None:
            scope = Scope(tenant_id=scope.tenant_id, brand_id=r["brand_id"], property_id=None)
        elif scope.brand_id != r["brand_id"]:
            raise ClientError(403, "TEAM_SCOPE_MISMATCH", "the session's brand is outside the member's brand")
    accounts = p.accounts
    if r["account_ids"] is not None:  # Mission 39 lane H: account scope only narrows
        mine = frozenset(r["account_ids"])
        accounts = mine if accounts is None else accounts & mine
    p = replace(p, roles=roles, scope=scope, accounts=accounts)
    # chosen brands are for a client's team; the operator's own organization has no brands (as in ``access_grants.without_entry``)
    if r["access_expires_at"] is None and (r["access_mode"] != "selected" or p.scope.tenant_id == operator_tenant()):
        return p, None
    with db.scoped(p.scope.tenant_id) as conn:
        return access_grants.resolve(conn, p, r, asked)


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
        money_role(p, roles, brand)
        release_role(p, roles)
        if body["actor_id"] == p.actor_id and not is_platform_admin(p) and not set(roles) <= p.roles:
            raise ClientError(403, "SELF_ESCALATION", "a member cannot grant itself roles it does not hold")
        with self.db.scoped(tid) as conn:
            if self._writable(conn, tid) == "suspended":
                raise ClientError(403, "CLIENT_SUSPENDED", "a suspended client cannot add team members")
            self._lock(conn, tid)
            not_in_a_team_list(conn, tid, body["actor_id"])
            self._brand_ok(conn, tid, brand)
            accts = check_accounts(conn, tid, brand, body.get("account_ids"))
            try:
                with conn.begin_nested():
                    conn.execute(text(
                        "INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, brand_id,"
                        " account_ids, created_by, updated_by, access_mode, include_new_brands) VALUES (:t, :a, :n, :r, :b,"
                        " :acc, :by, :by, :m, :all)"),
                        {**dict(zip(("m", "all"), access_grants.first_mode(roles, brand))), "t": tid, "a": body["actor_id"], "n": body["display_name"], "r": roles, "b": brand,
                         "acc": accts, "by": p.actor_id})
            except IntegrityError:
                raise ClientError(409, "MEMBER_EXISTS", "this actor is already on the team") from None
            self._event(conn, tid, body["actor_id"], None, "active", 0, p.actor_id, "added by an administrator")
            self.first_access(conn, tid, body["actor_id"], roles, brand, p.actor_id, closed=bool(body.get("choose_access")))
            self._clients()._audit_both(conn, p, tid, "team.member_added",
                                        {"member": body["actor_id"], "roles": roles, "brand_id": brand,
                                         "account_ids": accts}, brand=brand)
            return _view(conn.execute(text(f"SELECT {_COLS} FROM client_team_members WHERE tenant_id=:t AND"
                                           f" actor_id=:a"), {"t": tid, "a": body["actor_id"]}).mappings().one())

    @staticmethod
    def first_access(conn: Connection, tid: str, actor_id: str, roles: list[str], brand: str | None, by: str, *,
                     closed: bool = False) -> None:
        """Mission 45: a new person for "all brands" gets the brands there are now; a later brand stays closed. An
        administrator works for the whole client, and the record says that new brands are included. ``closed``: the person
        starts with no brand at all, until somebody chooses them."""
        if not access_grants.for_whole_client(roles) and brand is None:
            access_grants.start_all_of_today(conn, tid, actor_id, by, closed=closed)

    def status_of(self, tenant_id: str, actor_id: str) -> str:
        with self.db.scoped(tenant_id) as conn:
            st = conn.execute(text("SELECT status FROM client_team_members WHERE tenant_id=:t AND actor_id=:a"), {"t": tenant_id, "a": actor_id}).scalar()
        if st is None:
            raise ClientError(404, "MEMBER_NOT_FOUND", "team member not found")
        return st

    def is_self(self, p: Principal, tenant_id: str, actor_id: str) -> bool:
        with self.db.scoped(tenant_id) as conn:
            return is_same_person(conn, tenant_id, p, actor_id)

    def set_roles(self, p: Principal, tenant_id: str, actor_id: str, roles: list[str], expected_version: int) -> dict[str, Any]:
        """Mission 47 (PROPOSED ADR-0086): exactly these roles from now on, more or fewer. The team list alone can only take away; here the
        membership is replaced too, in the same transaction, and the open sessions end. Never for oneself."""
        ended: list[int] = []
        out = self.update(p, tenant_id, actor_id, {"roles": roles, "expected_version": expected_version}, _replaced=ended)
        return {"actor_id": actor_id, "roles": out["roles"], "version": out["version"], "revoked_sessions": sum(ended)}

    def _replace_memberships(self, conn: Connection, p: Principal, tid: str, actor_id: str, roles: list[str]) -> int:
        from brain_nexus.core.identity_store import revoke_sessions_where

        rows = conn.execute(text("SELECT membership_id, user_id, brand_id, property_id, roles FROM tenant_memberships WHERE tenant_id=:t AND"
                                 " actor_id=:a AND active FOR UPDATE"), {"t": tid, "a": actor_id}).mappings().all()
        whole = access_grants.for_whole_client(roles)
        scopes = {(None, None)} if whole and rows else {(r["brand_id"], r["property_id"]) for r in rows}
        if all(sorted(r["roles"]) == roles for r in rows) and scopes == {(r["brand_id"], r["property_id"]) for r in rows}:
            return 0
        conn.execute(text("UPDATE tenant_memberships SET active=false, revoked_at=now(), revoked_by=:by WHERE tenant_id=:t AND actor_id=:a AND"
                          " active"), {"by": p.actor_id, "t": tid, "a": actor_id})
        n = revoke_sessions_where(conn, self.settings, tid, user_id=str(rows[0]["user_id"]), by=p.actor_id, cause="role change")
        for b, prop in sorted(scopes, key=str):
            conn.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, brand_id, property_id, actor_id, roles, kind, human, created_by)"
                              " VALUES (:u, :t, :b, :p, :a, :r, :k, true, :c)"),
                         {"u": rows[0]["user_id"], "t": tid, "b": b, "p": prop, "a": actor_id, "r": roles,
                          "k": "client" if roles == ["client_viewer"] else "internal", "c": p.actor_id})
        self._clients()._audit_both(conn, p, tid, "identity.membership_roles_changed", {
            "member": actor_id, "previous_roles": sorted({x for r in rows for x in r["roles"]}), "roles": roles, "revoked_sessions": n})
        return n

    def update(self, p: Principal, tenant_id: str, actor_id: str, body: dict[str, Any], *, _replaced: list[int] | None = None) -> dict[str, Any]:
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
            not_in_a_team_list(conn, tid, actor_id)
            brand = body["brand_id"] if "brand_id" in body else cur["brand_id"]
            roles = check_roles(body["roles"], brand) if body.get("roles") is not None else sorted(cur["roles"])
            if body.get("roles") is None and "brand_id" in body:
                check_roles(roles, brand)
            if cur["status"] in ("removed", "invited"):
                raise ClientError(409, "MEMBER_NOT_EDITABLE", f"a {cur['status']} member cannot be edited")
            status = body.get("status") or cur["status"]
            accts = (check_accounts(conn, tid, brand, body["account_ids"]) if "account_ids" in body
                     else (sorted(cur["account_ids"]) if cur["account_ids"] is not None else None))
            if "account_ids" not in body and accts is not None:
                check_accounts(conn, tid, brand, accts)  # a brand change must keep the accounts inside the brand
            added = set(roles) - set(cur["roles"])
            widened = (cur["brand_id"] is not None and brand != cur["brand_id"]) or (
                cur["account_ids"] is not None and (accts is None or not set(accts) <= set(cur["account_ids"])))
            reactivated = cur["status"] != "active" and status == "active"
            if added or widened:
                money_role(p, roles, brand)
                release_role(p, roles if widened else added)
            if reactivated:
                release_role(p, roles)
            if client_status == "suspended" and (added or widened or reactivated):
                raise ClientError(403, "CLIENT_SUSPENDED",
                                  "a suspended client can only narrow or disable team access")
            if _replaced is not None and is_same_person(conn, tid, p, actor_id):
                raise ClientError(403, "SELF_ESCALATION", "nobody changes their own roles; another administrator does it")
            if not is_platform_admin(p) and is_same_person(conn, tid, p, actor_id):
                if added or widened or reactivated:
                    raise ClientError(403, "SELF_ESCALATION", "a member cannot widen its own access",
                                      {"added_roles": sorted(added), "brand_widened": widened})
            self._brand_ok(conn, tid, brand)
            admins = self._active_admins(conn, tid)
            stays_admin = status == "active" and ADMIN in roles
            if actor_id in admins and not stays_admin and admins == {actor_id}:
                raise ClientError(409, "LAST_ADMIN", "the last active tenant_admin cannot be removed or demoted")
            chosen = cur["access_mode"] == "selected"
            # one brand or the whole client is a rule by itself; from there to "all brands" means the brands of today
            whole = access_grants.for_whole_client(roles)
            starts = brand is None and not whole and not chosen and (cur["brand_id"] is not None or access_grants.for_whole_client(cur["roles"]))
            mode, all_new = (access_grants.first_mode(roles, brand) if starts or brand is not None or whole else
                             (cur["access_mode"], cur["include_new_brands"]))
            conn.execute(text("UPDATE client_team_members SET roles=:r, brand_id=:b, account_ids=:acc, status=:s,"
                              " access_mode=:m, include_new_brands=:all, include_role = CASE WHEN :m = 'all' THEN NULL ELSE"
                              " include_role END,"
                              " version=version+1, updated_by=:by, updated_at=now() WHERE tenant_id=:t AND"
                              " actor_id=:a"),
                         {"r": roles, "b": brand, "acc": accts, "s": status, "by": p.actor_id, "t": tid,
                          "a": actor_id, "m": mode, "all": all_new})
            if chosen and (brand is not None or whole):  # Mission 45: one brand, or the whole client, instead
                access_grants.withdraw_all(conn, tid, actor_id, p.actor_id, "access changed in the team list")
            if starts:
                self.first_access(conn, tid, actor_id, roles, None, p.actor_id)
            if status != cur["status"]:
                self._event(conn, tid, actor_id, cur["status"], status, cur["version"] + 1, p.actor_id, None)
            if _replaced is not None:
                _replaced.append(self._replace_memberships(conn, p, tid, actor_id, roles))
            # (narrowing takes effect on the member's next request: ``overlay`` runs on every request)
            self._clients()._audit_both(conn, p, tid, "team.member_updated", {
                "member": actor_id, "roles_before": sorted(cur["roles"]), "roles": roles,
                "brand_before": cur["brand_id"], "brand_id": brand, "status_before": cur["status"],
                "status": status, "account_ids": accts}, brand=brand)
            return _view(conn.execute(text(f"SELECT {_COLS} FROM client_team_members WHERE tenant_id=:t AND"
                                           f" actor_id=:a"), {"t": tid, "a": actor_id}).mappings().one())

    # ---- Mission 39 lane H: member lifecycle -----------------------------------------------------------------
    @staticmethod
    def _event(conn: Connection, tid: str, actor_id: str, frm: str | None, to: str, version: int, by: str,
               reason: str | None, detail: dict[str, Any] | None = None) -> None:
        import json

        conn.execute(text("INSERT INTO client_member_events (tenant_id, actor_id, from_status, to_status,"
                          " member_version, changed_by, reason, detail) VALUES (:t, :a, :f, :s, :v, :by, :r,"
                          " CAST(:d AS jsonb))"),
                     {"t": tid, "a": actor_id, "f": frm, "s": to, "v": version, "by": by,
                      "r": (reason or None) and reason[:500], "d": json.dumps(detail or {})})

    def transition(self, p: Principal, tenant_id: str, actor_id: str, to: str, expected_version: int,
                   reason: str) -> dict[str, Any]:
        """invited -> removed; active <-> suspended; any -> removed (terminal). Versioned, audited, last-admin safe.
        Suspension and removal revoke the member's sessions in the same transaction; removal also revokes the
        member's server-side memberships (and a pending invitation)."""
        from brain_nexus.core.identity_store import revoke_sessions_where

        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        with self.db.scoped(tid) as conn:
            client_status = self._writable(conn, tid)
            self._lock(conn, tid)
            cur = conn.execute(text(f"SELECT {_COLS}, user_id FROM client_team_members WHERE tenant_id=:t AND"
                                    f" actor_id=:a FOR UPDATE"), {"t": tid, "a": actor_id}).mappings().first()
            if cur is None:
                raise ClientError(404, "MEMBER_NOT_FOUND", "team member not found")
            if cur["version"] != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "team member changed since it was read",
                                  {"version": cur["version"]})
            not_in_a_team_list(conn, tid, actor_id, cur["user_id"])
            if to not in LIFECYCLE.get(cur["status"], frozenset()):
                raise ClientError(409, "INVALID_TRANSITION", f"{cur['status']} -> {to} is not allowed",
                                  {"allowed": sorted(LIFECYCLE.get(cur["status"], frozenset()))})
            if to == "active":
                if client_status == "suspended":
                    raise ClientError(403, "CLIENT_SUSPENDED", "a suspended client can only narrow team access")
                if not is_platform_admin(p) and is_same_person(conn, tid, p, actor_id):
                    raise ClientError(403, "SELF_ESCALATION", "a member cannot reactivate itself")
                release_role(p, cur["roles"])
            admins = self._active_admins(conn, tid)
            if to != "active" and actor_id in admins and admins == {actor_id}:
                raise ClientError(409, "LAST_ADMIN", "the last active tenant_admin cannot be suspended or removed")
            conn.execute(text("UPDATE client_team_members SET status=:s, status_reason=:r, version=version+1,"
                              " updated_by=:by, updated_at=now() WHERE tenant_id=:t AND actor_id=:a"),
                         {"s": to, "r": reason[:500], "by": p.actor_id, "t": tid, "a": actor_id})
            detail: dict[str, Any] = {"revoked_sessions": 0, "revoked_memberships": 0, "revoked_invitations": 0}
            if to in ("suspended", "removed"):
                n = revoke_sessions_where(conn, self.settings, tid, actor_id=actor_id, by=p.actor_id,
                                          cause=f"team member {to}")
                if cur["user_id"] is not None:
                    n += revoke_sessions_where(conn, self.settings, tid, user_id=str(cur["user_id"]), by=p.actor_id,
                                               cause=f"team member {to}")
                detail["revoked_sessions"] = n
            if to == "removed":
                detail["revoked_memberships"] = conn.execute(text(
                    "UPDATE tenant_memberships SET active=false, revoked_at=now(), revoked_by=:by WHERE tenant_id=:t"
                    " AND active AND (actor_id=:a OR user_id = CAST(:u AS uuid)) RETURNING membership_id"),
                    {"by": p.actor_id, "t": tid, "a": actor_id,
                     "u": str(cur["user_id"]) if cur["user_id"] else None}).rowcount
                detail["revoked_invitations"] = conn.execute(text(
                    "UPDATE client_invitations SET status='revoked', revoked_at=now(), revoked_by=:by,"
                    " revoked_reason='member removed', version=version+1 WHERE tenant_id=:t AND actor_id=:a"
                    " AND status='pending'"), {"by": p.actor_id, "t": tid, "a": actor_id}).rowcount
            self._event(conn, tid, actor_id, cur["status"], to, cur["version"] + 1, p.actor_id, reason, detail)
            self._clients()._audit_both(conn, p, tid, f"team.member_{to}", {
                "member": actor_id, "status_before": cur["status"], "status": to, "reason": reason[:500], **detail},
                brand=cur["brand_id"])
            out = _view(conn.execute(text(f"SELECT {_COLS} FROM client_team_members WHERE tenant_id=:t AND"
                                          f" actor_id=:a"), {"t": tid, "a": actor_id}).mappings().one())
        return {**out, "effects": detail}

    def events(self, p: Principal, tenant_id: str, actor_id: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        with self.db.scoped(tid) as conn:
            items = [row(r) for r in conn.execute(text(
                "SELECT event_id, actor_id, from_status, to_status, member_version, changed_by, reason, detail,"
                " created_at FROM client_member_events WHERE tenant_id=:t AND actor_id=:a ORDER BY created_at,"
                " event_id"), {"t": tid, "a": actor_id}).mappings()]
        return {"items": items, "total": len(items)}


__all__ = ["TeamStore", "TEAM_ROLES", "LIFECYCLE", "RELEASE", "BY_PLATFORM", "overlay", "money_role", "release_role", "check_roles",
           "check_accounts"]
