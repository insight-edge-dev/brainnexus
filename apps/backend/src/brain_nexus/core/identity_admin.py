"""Tenant identity administration (batch 8 lane D; sandbox, pre-T00).

Deterministic rules (no LLM) for who may change memberships, roles, account status and sessions of a tenant:

* Only a **tenant admin** acts: a human, internal, OIDC-session principal holding ``tenant_admin`` on a tenant-wide
  membership (no brand), with MFA proven on that session. Dev bearer tokens never administer (``ADMIN_SESSION_
  REQUIRED``). Every check runs on every request, not only at login.
* **No self-administration**: an admin cannot grant, change, remove or suspend their own user/actor
  (``SELF_ADMINISTRATION``), so nobody can elevate themselves.
* **Configured maxima**: assignable roles are ``BN_AUTH_ADMIN_ASSIGNABLE_ROLES`` (JSON list; default below, which
  excludes ``tenant_admin``, ``founder`` and ``agent``). A role outside it is refused (``ROLE_NOT_ASSIGNABLE``), never
  silently dropped. Privileged roles are granted but only usable with MFA (``core.oidc.MfaPolicy``, enforced at login
  and again on every session request).
* **Admin/approver separation**: one membership never holds ``tenant_admin`` together with an approval power
  (``ADMIN_APPROVER_SEPARATION``); per-item operator/approver separation (``SELF_APPROVAL``) is unchanged.
* Role change = revoke + new grant in one transaction (0013 keeps roles immutable); removal, role change, suspension
  and disabling revoke the affected sessions in the same transaction. Every mutation and every denied login is
  appended to the HMAC-chained ``audit_log`` (subject only as a keyed hash; never token contents).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import audit
from brain_nexus.core.authz import APPROVER_ROLES, CLIENT_ROLES
from brain_nexus.core.contracts import EventStatus

log = logging.getLogger("brain_nexus.identity_admin")

ADMIN_ROLE = "tenant_admin"
DEFAULT_ASSIGNABLE_ROLES = frozenset({"publisher", "brand_editor", "sandbox_reviewer", "sandbox_approver", "viewer",
                                      "client_viewer"})
# agent: non-human service identity. platform_admin (Mission 41 lane I): bootstrapped server-side only, so no
# tenant admin (not even one of the operator tenant) can grant platform administration through the admin API.
# billing_approver (Mission 47): given on the team page by a platform administrator alone.
NEVER_ASSIGNABLE = frozenset({"agent", "platform_admin", "billing_approver"})
APPROVAL_POWERS = APPROVER_ROLES | frozenset({"approver", "billing_approver", "account_owner",
                                              "financial_reviewer",  # Mission 39 lane H
                                              "release_reviewer", "release_human"})  # Mission 44, ADR-0075
STATUSES = ("active", "suspended", "disabled")
DENIED_EVENT = "auth.login_denied"


class AdminError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass(frozen=True)
class AdminContext:
    """The authenticated administrator (from a validated, MFA-proven session)."""

    actor_id: str
    tenant_id: str
    user_id: str | None
    session_id: str


@dataclass(frozen=True)
class AdminPolicy:
    issuer: str | None
    assignable_roles: frozenset[str] = DEFAULT_ASSIGNABLE_ROLES
    privileged_roles: frozenset[str] = frozenset()

    @classmethod
    def from_sources(cls, src: Any, authenticator: Any) -> "AdminPolicy":
        from brain_nexus.config.environment import ConfigError
        from brain_nexus.core.oidc import INTERNAL_ROLES

        raw = src.get("BN_AUTH_ADMIN_ASSIGNABLE_ROLES") if src is not None else None
        roles = DEFAULT_ASSIGNABLE_ROLES
        if raw:
            try:
                val = json.loads(raw)
            except ValueError:
                val = None
            if not isinstance(val, list) or not all(isinstance(x, str) and x for x in val):
                raise ConfigError("BN_AUTH_ADMIN_ASSIGNABLE_ROLES must be a JSON list of role names")
            roles = frozenset(val)
            if roles - (INTERNAL_ROLES | CLIENT_ROLES) or roles & NEVER_ASSIGNABLE:
                raise ConfigError("BN_AUTH_ADMIN_ASSIGNABLE_ROLES names unknown or never-assignable roles")
        cfg = getattr(authenticator, "config", None)
        return cls(issuer=cfg.issuer if cfg else None, assignable_roles=roles,
                   privileged_roles=frozenset(cfg.mfa.privileged_roles) if cfg else frozenset())


def _ms(d: Any) -> Any:
    """DB instant -> UTC with millisecond precision (the canonical wire form); None stays None."""
    from datetime import timezone

    if d is None:
        return None
    d = d.astimezone(timezone.utc)
    return d.replace(microsecond=(d.microsecond // 1000) * 1000)


def subject_hash(key: bytes | None, issuer: str | None, subject: str | None) -> str | None:
    """Keyed, truncated hash of (issuer, subject): correlates denials without storing the identifier."""
    if not subject or not key:
        return None
    mac = hmac.new(key, f"bn-subject-v1|{issuer or ''}|{subject}".encode(), hashlib.sha256).hexdigest()
    return f"sh1:{mac[:24]}"


def _scope(conn: Connection, tenant_id: str) -> None:
    conn.execute(text("SELECT set_config('app.tenant_id', :t, true), set_config('app.brand_id', '', true)"),
                 {"t": tenant_id})


def _identity(conn: Connection, issuer: str, subject: str) -> None:
    conn.execute(text("SELECT set_config('app.oidc_issuer', :i, true), set_config('app.oidc_subject', :s, true)"),
                 {"i": issuer, "s": subject})


def _audit(conn: Connection, settings: Any, *, tenant_id: str, actor_id: str, event_type: str, ref: str,
           detail: dict[str, Any], status: EventStatus = EventStatus.accepted) -> None:
    corr = f"identity-admin:{uuid.uuid4()}"
    env = audit.audit_envelope(tenant_id=tenant_id, brand_id=None, property_id=None, actor_id=actor_id or "anonymous",
                               event_type=event_type, task_id=f"identity-admin:{ref}", correlation_id=corr,
                               idempotency_key=f"{corr}:{event_type}", payload_ref=f"identity:{ref}", status=status)
    audit.append(conn, settings.audit_hmac_key, settings.audit_key_id, env, detail)


_M_COLS = ("m.membership_id, m.user_id, m.tenant_id, m.brand_id, m.property_id, m.actor_id, m.roles, m.kind,"
           " m.human, m.active, m.created_by, m.created_at, m.revoked_at, m.revoked_by, u.issuer, u.subject,"
           " u.last_login_at, coalesce(s.status, 'active') AS status, s.reason AS status_reason")
_M_FROM = ("FROM tenant_memberships m JOIN users u ON u.user_id = m.user_id LEFT JOIN tenant_account_status s"
           " ON s.tenant_id = m.tenant_id AND s.user_id = m.user_id")


def _membership_view(r: Any, privileged: frozenset[str]) -> dict[str, Any]:
    roles = sorted(r["roles"])
    return {"membership_id": str(r["membership_id"]), "user_id": str(r["user_id"]), "tenant_id": r["tenant_id"],
            "brand_id": r["brand_id"], "property_id": r["property_id"], "actor_id": r["actor_id"], "roles": roles,
            "kind": r["kind"], "human": r["human"], "active": r["active"], "created_by": r["created_by"],
            "created_at": _ms(r["created_at"]), "revoked_at": _ms(r["revoked_at"]), "revoked_by": r["revoked_by"],
            "subject": r["subject"], "last_login_at": _ms(r["last_login_at"]), "account_status": r["status"],
            "account_status_reason": r["status_reason"],
            "mfa_required_roles": sorted(set(roles) & privileged)}


def bootstrap_platform_admin(db: Any, settings: Any, *, issuer: str, subject: str, actor_id: str) -> dict[str, Any]:
    """The first platform administrator of a server (``scripts/deploy_identity.py``; no API reaches this).

    One time only (further ones: ``core.platform_admins``): refused (``PLATFORM_ADMIN_EXISTS``) as soon as the operator tenant holds, or ever held, a
    ``platform_admin`` membership. One transaction, serialized by an advisory lock, on the application role under
    forced RLS: membership and audit record are written together or not at all. It grants no session and no sign-in:
    the person still signs in at the identity provider, which must assert the role and prove MFA."""
    from brain_nexus.core.clients import PLATFORM_ADMIN_ROLE, ClientStore, operator_tenant
    from brain_nexus.core.oidc import Membership

    op, by = operator_tenant(), "deploy-identity-bootstrap"
    Membership(issuer=issuer, subject=subject, actor_id=actor_id, tenant_id=op, brand_id=None, property_id=None,
               roles=frozenset({PLATFORM_ADMIN_ROLE}))  # same validation as every other grant
    ClientStore(db, settings).ensure_operator()  # idempotent: the operator tenant row only
    with db.engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('platform-admin-bootstrap'))"))
        _scope(conn, op)
        if conn.execute(text("SELECT 1 FROM tenant_memberships WHERE tenant_id = :t AND :r = ANY(roles) LIMIT 1"),
                        {"t": op, "r": PLATFORM_ADMIN_ROLE}).first() is not None:
            raise AdminError(409, "PLATFORM_ADMIN_EXISTS", "this server already had its first platform administrator")
        _identity(conn, issuer, subject)
        conn.execute(text("INSERT INTO users (issuer, subject) VALUES (:i, :s) ON CONFLICT (issuer, subject)"
                          " DO NOTHING"), {"i": issuer, "s": subject})
        uid = conn.execute(text("SELECT user_id FROM users WHERE issuer = :i AND subject = :s"),
                           {"i": issuer, "s": subject}).scalar_one()
        mid = conn.execute(text(
            "INSERT INTO tenant_memberships (user_id, tenant_id, actor_id, roles, kind, human, created_by)"
            " VALUES (:u, :t, :a, :r, 'internal', true, :c) RETURNING membership_id"),
            {"u": uid, "t": op, "a": actor_id, "r": [PLATFORM_ADMIN_ROLE], "c": by}).scalar_one()
        _audit(conn, settings, tenant_id=op, actor_id=by, event_type="identity.platform_admin_bootstrapped",
               ref=str(mid), detail={"membership_id": str(mid), "granted_actor_id": actor_id,
                                     "roles": [PLATFORM_ADMIN_ROLE],
                                     "subject_hash": subject_hash(settings.audit_hmac_key, issuer, subject)})
    return {"membership_id": str(mid), "tenant_id": op, "actor_id": actor_id, "roles": [PLATFORM_ADMIN_ROLE]}


class IdentityAdmin:
    def __init__(self, db: Any, settings: Any, sessions: Any, policy: AdminPolicy):
        self.db, self.settings, self.sessions, self.policy = db, settings, sessions, policy

    # ---- rules ---------------------------------------------------------------------------------------------
    def _check_roles(self, roles: Iterable[str], kind: str) -> frozenset[str]:
        rs = frozenset(roles)
        if not rs:
            raise AdminError(422, "VALIDATION_FAILED", "at least one role is required")
        bad = rs - self.policy.assignable_roles
        if bad:
            raise AdminError(422, "ROLE_NOT_ASSIGNABLE",
                             f"roles outside the configured assignable maxima: {', '.join(sorted(bad))}")
        if kind == "client" and rs - CLIENT_ROLES:
            raise AdminError(422, "CLIENT_ROLES_ONLY", "a client membership may only hold client roles")
        if kind == "internal" and rs & CLIENT_ROLES:
            raise AdminError(422, "VALIDATION_FAILED", "client roles need a client membership")
        if ADMIN_ROLE in rs and rs & APPROVAL_POWERS:
            raise AdminError(422, "ADMIN_APPROVER_SEPARATION",
                             "one membership cannot hold tenant administration and an approval power")
        return rs

    @staticmethod
    def _not_self(admin: AdminContext, *, actor_id: str | None = None, user_id: str | None = None) -> None:
        if (actor_id and actor_id == admin.actor_id) or (user_id and admin.user_id and user_id == admin.user_id):
            raise AdminError(403, "SELF_ADMINISTRATION", "an administrator cannot change their own access")

    @staticmethod
    def _keep_one(conn: Connection, admin: AdminContext, user_id: str) -> None:
        """Mission 45: an administrator of the platform organization cannot take away its last platform administrator."""
        from brain_nexus.core.platform_admins import keep_one

        keep_one(conn, admin.tenant_id, user_id)

    @staticmethod
    def _check_scope(conn: Connection, tenant_id: str, brand_id: str | None, property_id: str | None) -> None:
        if property_id and not brand_id:
            raise AdminError(422, "VALIDATION_FAILED", "a property scope needs its brand")
        if brand_id and conn.execute(text("SELECT 1 FROM brands WHERE brand_id = :b AND tenant_id = :t"),
                                     {"b": brand_id, "t": tenant_id}).first() is None:
            raise AdminError(404, "NOT_FOUND", "brand not found in this tenant")
        if property_id and conn.execute(text(
                "SELECT 1 FROM properties WHERE property_id = :p AND brand_id = :b AND tenant_id = :t"),
                {"p": property_id, "b": brand_id, "t": tenant_id}).first() is None:
            raise AdminError(404, "NOT_FOUND", "property not found in this brand")

    def _membership(self, conn: Connection, membership_id: str, *, lock: bool = False) -> Any:
        try:
            uuid.UUID(membership_id)
        except ValueError:
            raise AdminError(404, "NOT_FOUND", "membership not found") from None
        r = conn.execute(text(f"SELECT {_M_COLS} {_M_FROM} WHERE m.membership_id = :m"
                              + (" FOR UPDATE OF m" if lock else "")), {"m": membership_id}).mappings().first()
        if r is None:  # RLS: another tenant's membership does not exist here
            raise AdminError(404, "NOT_FOUND", "membership not found")
        return r

    def _revoke_where(self, conn: Connection, where: str, params: dict[str, Any], *, reason: str, by: str,
                      cause: str) -> int:
        from brain_nexus.core.identity_store import _COLS

        rows = conn.execute(text(f"SELECT {_COLS} FROM auth_sessions WHERE revoked_at IS NULL AND {where}"
                                 " FOR UPDATE"), params).mappings().all()
        for r in rows:
            self.sessions._revoke_row(conn, r, reason, "auth.session_revoked" if reason == "revoked"
                                      else "auth.actor_sessions_revoked", by)
        if rows:
            log.info("identity admin revoked %d session(s): %s", len(rows), cause)
        return len(rows)

    # ---- memberships ---------------------------------------------------------------------------------------
    def list_memberships(self, tenant_id: str, *, include_inactive: bool = False) -> list[dict[str, Any]]:
        with self.db.engine.begin() as conn:
            _scope(conn, tenant_id)
            rows = conn.execute(text(
                f"SELECT {_M_COLS} {_M_FROM} WHERE m.tenant_id = :t" + ("" if include_inactive else " AND m.active")
                + " ORDER BY m.active DESC, m.created_at DESC LIMIT 500"), {"t": tenant_id}).mappings().all()
        return [_membership_view(r, self.policy.privileged_roles) for r in rows]

    def _insert_membership(self, conn: Connection, admin: AdminContext, *, issuer: str, subject: str, actor_id: str,
                           brand_id: str | None, property_id: str | None, roles: frozenset[str], kind: str) -> str:
        _identity(conn, issuer, subject)
        conn.execute(text("INSERT INTO users (issuer, subject) VALUES (:i, :s) ON CONFLICT (issuer, subject)"
                          " DO NOTHING"), {"i": issuer, "s": subject})
        uid = conn.execute(text("SELECT user_id FROM users WHERE issuer = :i AND subject = :s"),
                           {"i": issuer, "s": subject}).scalar_one()
        self._not_self(admin, user_id=str(uid))
        if conn.execute(text("SELECT 1 FROM tenant_memberships WHERE tenant_id = :t AND actor_id = :a"
                             " AND user_id <> :u"), {"t": admin.tenant_id, "a": actor_id, "u": uid}).first():
            raise AdminError(409, "ACTOR_TAKEN", "this actor id belongs to another user in this tenant")
        if conn.execute(text("SELECT 1 FROM tenant_memberships WHERE user_id = :u AND tenant_id = :t AND active"
                             " AND coalesce(brand_id, '') = coalesce(:b, '') AND coalesce(property_id, '') ="
                             " coalesce(:p, '')"), {"u": uid, "t": admin.tenant_id, "b": brand_id,
                                                    "p": property_id}).first():
            raise AdminError(409, "MEMBERSHIP_EXISTS", "an active membership for this user and scope exists")
        return str(conn.execute(text(
            "INSERT INTO tenant_memberships (user_id, tenant_id, brand_id, property_id, actor_id, roles, kind, human,"
            " created_by) VALUES (:u, :t, :b, :p, :a, :r, :k, true, :c) RETURNING membership_id"),
            {"u": uid, "t": admin.tenant_id, "b": brand_id, "p": property_id, "a": actor_id, "r": sorted(roles),
             "k": kind, "c": admin.actor_id}).scalar_one())

    def grant(self, admin: AdminContext, *, subject: str, actor_id: str, brand_id: str | None,
              property_id: str | None, roles: Iterable[str], kind: str = "internal",
              issuer: str | None = None) -> dict[str, Any]:
        if not self.policy.issuer:
            raise AdminError(503, "IDP_DECISION_PENDING", "no identity provider is configured")
        if issuer is not None and issuer != self.policy.issuer:
            raise AdminError(422, "ISSUER_NOT_CONFIGURED", "memberships can only name the configured issuer")
        self._not_self(admin, actor_id=actor_id)
        rs = self._check_roles(roles, kind)
        with self.db.engine.begin() as conn:
            _scope(conn, admin.tenant_id)
            self._check_scope(conn, admin.tenant_id, brand_id, property_id)
            mid = self._insert_membership(conn, admin, issuer=self.policy.issuer, subject=subject,
                                          actor_id=actor_id, brand_id=brand_id, property_id=property_id, roles=rs,
                                          kind=kind)
            _audit(conn, self.settings, tenant_id=admin.tenant_id, actor_id=admin.actor_id,
                   event_type="identity.membership_granted", ref=mid,
                   detail={"membership_id": mid, "target_actor_id": actor_id, "roles": sorted(rs), "kind": kind,
                           "brand_id": brand_id, "property_id": property_id,
                           "subject_hash": subject_hash(self.settings.audit_hmac_key, self.policy.issuer, subject)})
            row = self._membership(conn, mid)
        return _membership_view(row, self.policy.privileged_roles)

    def update_roles(self, admin: AdminContext, membership_id: str, roles: Iterable[str]) -> dict[str, Any]:
        with self.db.engine.begin() as conn:
            _scope(conn, admin.tenant_id)
            old = self._membership(conn, membership_id, lock=True)
            self._not_self(admin, actor_id=old["actor_id"], user_id=str(old["user_id"]))
            if not old["active"]:
                raise AdminError(409, "MEMBERSHIP_INACTIVE", "a removed membership cannot be changed")
            rs = self._check_roles(roles, old["kind"])
            if rs == frozenset(old["roles"]):
                return _membership_view(old, self.policy.privileged_roles)
            self._keep_one(conn, admin, str(old["user_id"]))
            conn.execute(text("UPDATE tenant_memberships SET active = false, revoked_at = now(), revoked_by = :by"
                              " WHERE membership_id = :m AND active"), {"m": membership_id, "by": admin.actor_id})
            revoked = self._revoke_where(conn, "membership_id = :m", {"m": membership_id}, reason="revoked",
                                         by=admin.actor_id, cause="role change")
            mid = self._insert_membership(conn, admin, issuer=old["issuer"], subject=old["subject"],
                                          actor_id=old["actor_id"], brand_id=old["brand_id"],
                                          property_id=old["property_id"], roles=rs, kind=old["kind"])
            _audit(conn, self.settings, tenant_id=admin.tenant_id, actor_id=admin.actor_id,
                   event_type="identity.membership_roles_changed", ref=mid,
                   detail={"previous_membership_id": membership_id, "membership_id": mid,
                           "target_actor_id": old["actor_id"], "previous_roles": sorted(old["roles"]),
                           "roles": sorted(rs), "revoked_sessions": revoked})
            row = self._membership(conn, mid)
        return {**_membership_view(row, self.policy.privileged_roles), "revoked_sessions": revoked,
                "previous_membership_id": membership_id}

    def remove(self, admin: AdminContext, membership_id: str) -> dict[str, Any]:
        with self.db.engine.begin() as conn:
            _scope(conn, admin.tenant_id)
            old = self._membership(conn, membership_id, lock=True)
            self._not_self(admin, actor_id=old["actor_id"], user_id=str(old["user_id"]))
            if not old["active"]:
                raise AdminError(409, "MEMBERSHIP_INACTIVE", "membership already removed")
            self._keep_one(conn, admin, str(old["user_id"]))
            conn.execute(text("UPDATE tenant_memberships SET active = false, revoked_at = now(), revoked_by = :by"
                              " WHERE membership_id = :m AND active"), {"m": membership_id, "by": admin.actor_id})
            revoked = self._revoke_where(conn, "user_id = :u", {"u": old["user_id"]}, reason="actor_revoked",
                                         by=admin.actor_id, cause="membership removed")
            _audit(conn, self.settings, tenant_id=admin.tenant_id, actor_id=admin.actor_id,
                   event_type="identity.membership_removed", ref=membership_id,
                   detail={"membership_id": membership_id, "target_actor_id": old["actor_id"],
                           "revoked_sessions": revoked})
            row = self._membership(conn, membership_id)
        return {**_membership_view(row, self.policy.privileged_roles), "revoked_sessions": revoked}

    # ---- account status ------------------------------------------------------------------------------------
    def set_status(self, admin: AdminContext, user_id: str, status: str, reason: str) -> dict[str, Any]:
        if status not in STATUSES:
            raise AdminError(422, "VALIDATION_FAILED", "status must be active, suspended or disabled")
        try:
            uuid.UUID(user_id)
        except ValueError:
            raise AdminError(404, "NOT_FOUND", "user not found in this tenant") from None
        self._not_self(admin, user_id=user_id)
        with self.db.engine.begin() as conn:
            _scope(conn, admin.tenant_id)
            actors = [r[0] for r in conn.execute(text(
                "SELECT DISTINCT actor_id FROM tenant_memberships WHERE user_id = :u AND tenant_id = :t"),
                {"u": user_id, "t": admin.tenant_id}).all()]
            if not actors:  # RLS: a user of another tenant is unknown here
                raise AdminError(404, "NOT_FOUND", "user not found in this tenant")
            if admin.actor_id in actors:
                raise AdminError(403, "SELF_ADMINISTRATION", "an administrator cannot change their own access")
            if status != "active":
                self._keep_one(conn, admin, user_id)
            cur = conn.execute(text("SELECT status FROM tenant_account_status WHERE tenant_id = :t AND user_id = :u"
                                    " FOR UPDATE"), {"t": admin.tenant_id, "u": user_id}).scalar()
            previous = cur or "active"
            if previous == "disabled":
                raise AdminError(409, "ACCOUNT_DISABLED_TERMINAL", "a disabled account cannot be re-enabled here")
            conn.execute(text(
                "INSERT INTO tenant_account_status (tenant_id, user_id, status, reason, changed_by) VALUES"
                " (:t, :u, :s, :r, :by) ON CONFLICT (tenant_id, user_id) DO UPDATE SET status = EXCLUDED.status,"
                " reason = EXCLUDED.reason, changed_by = EXCLUDED.changed_by, changed_at = now()"),
                {"t": admin.tenant_id, "u": user_id, "s": status, "r": reason, "by": admin.actor_id})
            revoked = 0
            if status != "active":
                revoked = self._revoke_where(conn, "user_id = :u", {"u": user_id}, reason="actor_revoked",
                                             by=admin.actor_id, cause=f"account {status}")
            _audit(conn, self.settings, tenant_id=admin.tenant_id, actor_id=admin.actor_id,
                   event_type="identity.account_status_changed", ref=user_id,
                   detail={"user_id": user_id, "previous_status": previous, "status": status,
                           "revoked_sessions": revoked})
        return {"user_id": user_id, "tenant_id": admin.tenant_id, "status": status, "previous_status": previous,
                "revoked_sessions": revoked}

    # ---- sessions ------------------------------------------------------------------------------------------
    def list_sessions(self, tenant_id: str) -> list[dict[str, Any]]:
        from datetime import datetime, timezone

        now = datetime.fromtimestamp(self.sessions.clock(), timezone.utc)
        with self.db.engine.begin() as conn:
            _scope(conn, tenant_id)
            rows = conn.execute(text(
                "SELECT session_id, actor_id, user_id, brand_id, property_id, roles, auth_method, mfa, created_at,"
                " last_seen_at, absolute_expires_at, idle_timeout_s FROM auth_sessions WHERE tenant_id = :t AND"
                " revoked_at IS NULL AND absolute_expires_at > :n AND last_seen_at + make_interval(secs =>"
                " idle_timeout_s) > :n ORDER BY last_seen_at DESC LIMIT 500"), {"t": tenant_id, "n": now}
            ).mappings().all()
        from datetime import timedelta

        return [{"session_id": r["session_id"], "actor_id": r["actor_id"],
                 "user_id": str(r["user_id"]) if r["user_id"] else None, "brand_id": r["brand_id"],
                 "property_id": r["property_id"], "roles": sorted(r["roles"]), "auth_method": r["auth_method"],
                 "mfa": r["mfa"], "created_at": _ms(r["created_at"]), "last_seen_at": _ms(r["last_seen_at"]),
                 "idle_expires_at": _ms(r["last_seen_at"] + timedelta(seconds=r["idle_timeout_s"])),
                 "absolute_expires_at": _ms(r["absolute_expires_at"])} for r in rows]

    def revoke_session(self, admin: AdminContext, session_id: str) -> int:
        with self.db.engine.begin() as conn:
            _scope(conn, admin.tenant_id)
            n = self._revoke_where(conn, "session_id = :s", {"s": session_id}, reason="revoked", by=admin.actor_id,
                                   cause="admin revoke session")
            if n == 0:
                raise AdminError(404, "NOT_FOUND", "no active session with this id in this tenant")
        return n

    def revoke_actor(self, admin: AdminContext, actor_id: str) -> int:
        with self.db.engine.begin() as conn:
            _scope(conn, admin.tenant_id)
            return self._revoke_where(conn, "actor_id = :a", {"a": actor_id}, reason="actor_revoked",
                                      by=admin.actor_id, cause="admin revoke actor")

    # ---- denied logins -------------------------------------------------------------------------------------
    def list_denials(self, tenant_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        with self.db.engine.begin() as conn:
            _scope(conn, tenant_id)
            rows = conn.execute(text(
                "SELECT chain_index, created_at, event FROM audit_log WHERE tenant_id = :t AND"
                " event->'envelope'->>'event_type' = :e ORDER BY chain_index DESC LIMIT :l"),
                {"t": tenant_id, "e": DENIED_EVENT, "l": max(1, min(limit, 500))}).mappings().all()
        out = []
        for r in rows:
            d = (r["event"] or {}).get("detail", {})
            out.append({"chain_index": r["chain_index"], "recorded_at": _ms(r["created_at"]),
                        "reason": d.get("reason"), "subject_hash": d.get("subject_hash"),
                        "brand_id": d.get("brand_id"), "property_id": d.get("property_id")})
        return out


def record_login_denied(db: Any, settings: Any, *, reason: str, tenant_id: str | None, brand_id: str | None,
                        property_id: str | None, issuer: str | None, subject: str | None) -> bool:
    """Append ``auth.login_denied`` to the tenant's audit chain. Only for a tenant that exists (an attacker cannot
    create chains for invented tenant ids); otherwise only a log line without identifiers. Never raises: the login
    is refused either way. No token contents; the subject only as a keyed hash."""
    sh = subject_hash(getattr(settings, "audit_hmac_key", None), issuer, subject)
    if not tenant_id:
        log.warning("login denied: %s (no login transaction)", reason)
        return False
    try:
        with db.engine.begin() as conn:
            _scope(conn, tenant_id)
            if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id = :t"), {"t": tenant_id}).first() is None:
                log.warning("login denied: %s (unknown tenant)", reason)
                return False
            _audit(conn, settings, tenant_id=tenant_id, actor_id="anonymous", event_type=DENIED_EVENT,
                   ref=f"login:{uuid.uuid4().hex[:12]}", status=EventStatus.rejected,
                   detail={"reason": reason, "subject_hash": sh, "brand_id": brand_id, "property_id": property_id})
        return True
    except Exception as e:  # noqa: BLE001 - the denial stands; never leak details (no exception text)
        log.warning("login denied: %s (audit append failed: %s)", reason, type(e).__name__)
        return False


__all__ = ["ADMIN_ROLE", "DEFAULT_ASSIGNABLE_ROLES", "APPROVAL_POWERS", "AdminError", "AdminContext", "AdminPolicy",
           "IdentityAdmin", "record_login_denied", "subject_hash", "DENIED_EVENT", "STATUSES"]
