"""Client invitations (Mission 39 lane H; migration 0033; sandbox, pre-T00; PROPOSED beyond RC4).

Flow (deterministic; never an agent):

1. **Create** (human tenant-wide ``tenant_admin`` of the client, or a platform administrator): roles from the client
   team allowlist (``core.team.check_roles``: admin/approver separation, ``client_viewer`` alone), optional brand and
   social-account scope, an expiry (1 h .. 30 days, default 72 h) and the invitee named by e-mail and/or expected IdP
   subject. A 256-bit token is generated and returned ONCE; only its SHA-256 digest is stored. A roster row
   ``invited`` is created in the same transaction. Mission 39 lane J (migration 0036): an optional Idempotency-Key
   makes creation replay-safe: the same key with the same request returns the stored invitation with ``token: null``
   (a replay never re-reveals a token); the same key with a different request is refused (``IDEMPOTENCY_CONFLICT``).
   Without a key, a second pending invitation for the same actor is refused (``INVITATION_EXISTS``).
2. **Accept** (``accept``): the invitee signs in at the configured IdP (authorization code + PKCE); the validated
   claims and the token are presented together. Rules, in order:
   * rate limit: at most ``MAX_REFUSALS_PER_WINDOW`` refused attempts per (client, IdP subject) per
     ``RATE_WINDOW`` -> ``INVITE_RATE_LIMITED`` (429). No client-wide refusal limit on purpose: anyone could then
     lock a client's legitimate invitees out (tokens are 256-bit, so per-client brute force is not the risk);
   * (accept/start) at most ``client_start_limit()`` login starts per client per ``RATE_WINDOW`` ->
     ``INVITE_START_RATE_LIMITED`` (429). Starts are recorded as ``started`` attempts (no subject, no token);
   * token -> invitation by digest under the client's RLS scope; unknown -> ``INVITATION_INVALID``;
   * ``accepted`` -> ``INVITATION_ALREADY_USED`` (single use: replay refused), ``revoked`` / ``expired`` / ``locked``
     -> ``INVITATION_REVOKED`` / ``INVITATION_EXPIRED`` / ``INVITATION_LOCKED``; past ``expires_at`` the
     invitation becomes ``expired``;
   * identity: an expected subject must equal ``sub``; an e-mail requires the ``email`` claim with
     ``email_verified: true`` and equality after normalization (Unicode NFKC, trim, lower-case; no alias or
     sub-address folding). A mismatch counts against the invitation; ``MAX_FAILED_ATTEMPTS`` mismatches lock it;
   * the client must be ``onboarding`` or ``active``; the IdP must assert at least one of the invited roles
     (``IDP_ROLES_MISSING``, the server never grants a role the IdP does not assert);
   * then, in ONE transaction: the user row, a server-side ``tenant_memberships`` row (the invited roles and scope),
     the invitation ``accepted`` (user id + keyed subject hash), the roster ``invited -> active`` with the bound user,
     a lifecycle event, an attempt record and the audit events.
3. **Revoke** (admin, ``expected_version``): ``pending -> revoked``; the roster row ``invited -> removed``.

Refusals are committed (attempt rows, counters, locks) before the error is raised. Tokens never reach logs, audit
records or responses after creation; audit details carry only a keyed hash of the subject and of the e-mail.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core.access_grants import first_mode
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, require_client_admin, row, target_tenant
from brain_nexus.core.identity_admin import subject_hash
from brain_nexus.core.team import TeamStore, check_accounts, check_roles, money_role, release_role
from brain_nexus.infra.db import Database

TOKEN_PREFIX = "bninv1."
DEFAULT_TTL_H = 72
MIN_TTL_H, MAX_TTL_H = 1, 720
MAX_FAILED_ATTEMPTS = 5
MAX_REFUSALS_PER_WINDOW = 10
RATE_WINDOW = timedelta(minutes=15)
DEFAULT_CLIENT_STARTS_PER_WINDOW = 60
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,189}$")
_COLS = ("invitation_id, tenant_id, email_normalized, subject_binding, actor_id, display_name, roles, kind, brand_id,"
         " account_ids, status, expires_at, failed_attempts, created_by, created_at, accepted_at, revoked_at,"
         " revoked_by, revoked_reason, version")
STATUS_CODES = {"accepted": (409, "INVITATION_ALREADY_USED", "this invitation was already accepted (single use)"),
                "revoked": (410, "INVITATION_REVOKED", "this invitation was revoked"),
                "expired": (410, "INVITATION_EXPIRED", "this invitation expired"),
                "locked": (423, "INVITATION_LOCKED", "this invitation is locked after repeated identity mismatches")}


def _bounded_env(name: str, default: int, lo: int, hi: int) -> int:
    import os

    try:
        v = int((os.environ.get(name) or "").strip() or default)
    except ValueError:
        v = default
    return max(lo, min(hi, v))


def client_start_limit() -> int:
    """``BN_INVITE_CLIENT_STARTS_PER_WINDOW`` (5..1000, default 60) accept/start calls per client per window."""
    return _bounded_env("BN_INVITE_CLIENT_STARTS_PER_WINDOW", DEFAULT_CLIENT_STARTS_PER_WINDOW, 5, 1000)


def request_digest(body: dict[str, Any]) -> str:
    import json

    keys = ("actor_id", "display_name", "roles", "brand_id", "account_ids", "email", "subject", "expires_in_hours")
    material = {k: body.get(k) for k in keys}
    if body.get("choose_access"):  # Mission 45; older requests keep their digest
        material["choose_access"] = True
    if isinstance(material.get("roles"), list):
        material["roles"] = sorted(material["roles"])
    if isinstance(material.get("account_ids"), list):
        material["account_ids"] = sorted(material["account_ids"])
    return hashlib.sha256(json.dumps(material, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def normalize_email(raw: str | None) -> str | None:
    if raw is None:
        return None
    e = unicodedata.normalize("NFKC", raw).strip().lower()
    if not EMAIL.match(e) or len(e) > 254:
        raise ClientError(422, "VALIDATION_FAILED", "email is not a valid address")
    return e


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _email_hash(key: bytes | None, email: str | None) -> str | None:
    if not email or not key:
        return None
    return "eh1:" + hmac.new(key, f"bn-email-v1|{email}".encode(), hashlib.sha256).hexdigest()[:24]


def _view(r: Any) -> dict[str, Any]:
    out = row(r)
    out["roles"] = sorted(out["roles"])
    return out


@dataclass(frozen=True)
class Accepted:
    tenant_id: str
    brand_id: str | None
    actor_id: str
    roles: frozenset[str]
    membership_id: str
    user_id: str
    invitation_id: str


class InvitationStore:
    def __init__(self, db: Database, settings: Settings):
        self.db, self.settings = db, settings

    def _team(self) -> TeamStore:
        return TeamStore(self.db, self.settings)

    def _audit(self, conn: Connection, p: Principal | None, tid: str, event: str, detail: dict[str, Any],
               brand: str | None) -> None:
        if p is not None:
            ClientStore(self.db, self.settings)._audit_both(conn, p, tid, event, detail, brand=brand)
            return
        from brain_nexus.core import audit
        from brain_nexus.core.contracts import EventStatus

        corr = f"invitation:{uuid.uuid4()}"
        env = audit.audit_envelope(tenant_id=tid, brand_id=brand, property_id=None, actor_id=detail.get("member")
                                   or "anonymous", event_type=event, task_id=corr, correlation_id=corr,
                                   idempotency_key=f"{corr}:{event}", payload_ref=f"invitation:{detail.get('ref')}",
                                   status=EventStatus.accepted)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    # ---- create / list / revoke ------------------------------------------------------------------------------
    def _replay(self, conn: Connection, tid: str, key: str, digest: str) -> dict[str, Any] | None:
        r = conn.execute(text(f"SELECT {_COLS}, request_sha256 FROM client_invitations WHERE tenant_id=:t AND"
                              " idempotency_key=:k"), {"t": tid, "k": key}).mappings().first()
        if r is None:
            return None
        if r["request_sha256"] != digest:
            raise ClientError(409, "IDEMPOTENCY_CONFLICT", "idempotency key reused with a different request")
        out = _view({k: v for k, v in dict(r).items() if k != "request_sha256"})
        if out["status"] == "pending" and r["expires_at"] <= conn.execute(text("SELECT now()")).scalar_one():
            out["status"] = "expired"
        # Never re-reveal the token: it existed only in the first response.
        return {**out, "token": None, "replayed": True,
                "accept": {"start": "/sandbox/v1/invitations/accept/start",
                           "complete": "/sandbox/v1/invitations/accept/complete"}}

    def replay(self, p: Principal, tenant_id: str, body: dict[str, Any], key: str | None) -> dict[str, Any] | None:
        """The stored answer for a repeated request, or None."""
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        if not key:
            return None
        with self.db.scoped(tid) as conn:
            return self._replay(conn, tid, key, request_digest(body))

    def may_invite(self, p: Principal, tenant_id: str, body: dict[str, Any]) -> str:
        """The rules that need no other record, before anything outside the application is asked."""
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        roles = check_roles(body["roles"], body.get("brand_id"))
        money_role(p, roles, body.get("brand_id"))
        release_role(p, roles)
        if body["actor_id"] == p.actor_id:
            raise ClientError(403, "SELF_ESCALATION", "a member cannot invite itself")
        return tid

    def create(self, p: Principal, tenant_id: str, body: dict[str, Any], *,
               idempotency_key: str | None = None) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        digest = request_digest(body) if idempotency_key else None
        if idempotency_key:  # Mission 39 lane J: replay before any other check (a replay is read-only)
            with self.db.scoped(tid) as conn:
                prior = self._replay(conn, tid, idempotency_key, digest or "")
            if prior is not None:
                return prior
        brand = body.get("brand_id")
        roles = check_roles(body["roles"], brand)
        money_role(p, roles, brand)
        release_role(p, roles)
        email = normalize_email(body.get("email"))
        subject = body.get("subject")
        if not email and not subject:
            raise ClientError(422, "VALIDATION_FAILED", "name the invitee by email and/or subject")
        if body["actor_id"] == p.actor_id:
            raise ClientError(403, "SELF_ESCALATION", "a member cannot invite itself")
        ttl = int(body.get("expires_in_hours") or DEFAULT_TTL_H)
        if not MIN_TTL_H <= ttl <= MAX_TTL_H:
            raise ClientError(422, "VALIDATION_FAILED", f"expires_in_hours must be {MIN_TTL_H}..{MAX_TTL_H}")
        kind = "client" if roles == ["client_viewer"] else "internal"
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        iid = uuid.uuid4()
        with self.db.scoped(tid) as conn:
            st = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
            if st is None:
                raise ClientError(404, "NOT_FOUND", "client not found")
            if st in ("suspended", "archived"):
                raise ClientError(403, f"CLIENT_{st.upper()}", f"a {st} client cannot invite members")
            TeamStore._lock(conn, tid)
            if idempotency_key:  # under the client's team lock: a concurrent duplicate sees the first insert
                prior = self._replay(conn, tid, idempotency_key, digest or "")
                if prior is not None:
                    return prior
            TeamStore._brand_ok(conn, tid, brand)
            accts = check_accounts(conn, tid, brand, body.get("account_ids"))
            if conn.execute(text("SELECT 1 FROM client_team_members WHERE tenant_id=:t AND actor_id=:a"),
                            {"t": tid, "a": body["actor_id"]}).first():
                raise ClientError(409, "MEMBER_EXISTS", "this actor id is already on the team (removed ids are"
                                                        " never reused)")
            if conn.execute(text("SELECT 1 FROM tenant_memberships WHERE tenant_id=:t AND actor_id=:a"),
                            {"t": tid, "a": body["actor_id"]}).first():
                raise ClientError(409, "ACTOR_TAKEN", "this actor id belongs to an existing membership")
            now = conn.execute(text("SELECT now()")).scalar_one()
            try:
                with conn.begin_nested():
                    conn.execute(text(
                        "INSERT INTO client_invitations (invitation_id, tenant_id, token_sha256, email_normalized,"
                        " subject_binding, actor_id, display_name, roles, kind, brand_id, account_ids, expires_at,"
                        " created_by, created_at, idempotency_key, request_sha256) VALUES (:i, :t, :d, :e, :s, :a, :n,"
                        " :r, :k, :b, :acc, :x, :by, :now, :ik, :rs)"),
                        {"i": iid, "t": tid, "d": token_digest(token), "e": email, "s": subject,
                         "a": body["actor_id"], "n": body["display_name"], "r": roles, "k": kind, "b": brand,
                         "acc": accts, "x": now + timedelta(hours=ttl), "by": p.actor_id, "now": now,
                         "ik": idempotency_key, "rs": digest})
                    conn.execute(text(
                        "INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, brand_id,"
                        " account_ids, status, created_by, updated_by, access_mode, include_new_brands) VALUES (:t, :a, :n, :r,"
                        " :b, :acc, 'invited', :by, :by, :m, :all)"),
                                       {**dict(zip(("m", "all"), first_mode(roles, brand))), "t": tid, "a": body["actor_id"], "n": body["display_name"], "r": roles,
                                        "b": brand, "acc": accts, "by": p.actor_id})
            except IntegrityError:
                raise ClientError(409, "INVITATION_EXISTS", "a pending invitation for this actor exists") from None
            TeamStore._event(conn, tid, body["actor_id"], None, "invited", 0, p.actor_id, "invitation created",
                             {"invitation_id": str(iid)})
            TeamStore.first_access(conn, tid, body["actor_id"], roles, brand, p.actor_id, closed=bool(body.get("choose_access")))
            self._audit(conn, p, tid, "team.member_invited", {
                "member": body["actor_id"], "invitation_id": str(iid), "roles": roles, "brand_id": brand,
                "account_ids": accts, "kind": kind, "expires_in_hours": ttl,
                "email_hash": _email_hash(self.settings.audit_hmac_key, email),
                "subject_hash": subject_hash(self.settings.audit_hmac_key, "invite", subject)}, brand)
            out = _view(conn.execute(text(f"SELECT {_COLS} FROM client_invitations WHERE invitation_id=:i"),
                                     {"i": iid}).mappings().one())
        # The raw token is returned exactly once, here. It is never stored, logged or audited.
        return {**out, "token": token, "replayed": False,
                "accept": {"start": "/sandbox/v1/invitations/accept/start",
                                                  "complete": "/sandbox/v1/invitations/accept/complete"}}

    def list(self, p: Principal, tenant_id: str, *, status: str | None = None) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        with self.db.scoped(tid) as conn:
            items = [_view(r) for r in conn.execute(text(
                f"SELECT {_COLS} FROM client_invitations WHERE tenant_id=:t AND (CAST(:s AS text) IS NULL OR"
                f" status=:s) ORDER BY created_at DESC LIMIT 500"), {"t": tid, "s": status}).mappings()]
        now = datetime.now(timezone.utc)
        for it in items:  # read-time view: a pending invitation past its expiry is reported as expired
            if it["status"] == "pending" and datetime.fromisoformat(it["expires_at"].replace("Z", "+00:00")) <= now:
                it["status"] = "expired"
        return {"items": items, "total": len(items)}

    def revoke(self, p: Principal, tenant_id: str, invitation_id: str, expected_version: int,
               reason: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        try:
            iid = uuid.UUID(invitation_id)
        except ValueError:
            raise ClientError(404, "NOT_FOUND", "invitation not found") from None
        with self.db.scoped(tid) as conn:
            cur = conn.execute(text(f"SELECT {_COLS} FROM client_invitations WHERE invitation_id=:i FOR UPDATE"),
                               {"i": iid}).mappings().first()
            if cur is None:
                raise ClientError(404, "NOT_FOUND", "invitation not found")
            if cur["status"] != "pending":
                raise ClientError(409, "INVITATION_FINAL", f"a {cur['status']} invitation cannot be revoked")
            if cur["version"] != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "invitation changed since it was read",
                                  {"version": cur["version"]})
            conn.execute(text("UPDATE client_invitations SET status='revoked', revoked_at=now(), revoked_by=:by,"
                              " revoked_reason=:r, version=version+1 WHERE invitation_id=:i"),
                         {"by": p.actor_id, "r": reason[:500], "i": iid})
            m = conn.execute(text("SELECT status, version FROM client_team_members WHERE tenant_id=:t AND actor_id=:a"
                                  " FOR UPDATE"), {"t": tid, "a": cur["actor_id"]}).mappings().first()
            if m is not None and m["status"] == "invited":
                conn.execute(text("UPDATE client_team_members SET status='removed', status_reason=:r,"
                                  " version=version+1, updated_by=:by, updated_at=now() WHERE tenant_id=:t AND"
                                  " actor_id=:a"), {"r": "invitation revoked", "by": p.actor_id, "t": tid,
                                                    "a": cur["actor_id"]})
                TeamStore._event(conn, tid, cur["actor_id"], "invited", "removed", m["version"] + 1, p.actor_id,
                                 "invitation revoked", {"invitation_id": invitation_id})
            self._audit(conn, p, tid, "team.invitation_revoked",
                        {"member": cur["actor_id"], "invitation_id": invitation_id, "reason": reason[:500]},
                        cur["brand_id"])
            return _view(conn.execute(text(f"SELECT {_COLS} FROM client_invitations WHERE invitation_id=:i"),
                                      {"i": iid}).mappings().one())

    # ---- accept --------------------------------------------------------------------------------------------
    def _attempt(self, conn: Connection, tid: str, iid: Any, sh: str | None, outcome: str, reason: str) -> None:
        conn.execute(text("INSERT INTO client_invitation_attempts (tenant_id, invitation_id, subject_hash, outcome,"
                          " reason) VALUES (:t, :i, :s, :o, :r)"),
                     {"t": tid, "i": iid, "s": sh, "o": outcome, "r": reason})

    def _client_count(self, conn: Connection, tid: str, outcome: str) -> int:
        return int(conn.execute(text(
            "SELECT count(*) FROM client_invitation_attempts WHERE tenant_id=:t AND outcome=:o AND"
            " created_at > clock_timestamp() - make_interval(secs => :w)"),
            {"t": tid, "o": outcome, "w": RATE_WINDOW.total_seconds()}).scalar_one())

    def record_start(self, tenant_id: str) -> None:
        """Mission 39 lane J: client-wide limit on invitation login starts (``accept/start`` needs no account, so it
        is the cheapest call to flood). A start for an unknown client records nothing (no chain for invented
        tenants) and is not refused here: the later ``complete`` refuses it (``INVITATION_INVALID``)."""
        if not isinstance(tenant_id, str) or not 1 <= len(tenant_id) <= 128:
            return
        refused = False
        with self.db.scoped(tenant_id) as conn:
            if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": tenant_id}).first() is None:
                return
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('invite-start:' || :t))"), {"t": tenant_id})
            # A refused start records nothing: start floods must never consume the client's acceptance-refusal
            # budget (that would let anyone lock legitimate invitees out).
            if self._client_count(conn, tenant_id, "started") >= client_start_limit():
                refused = True
            else:
                self._attempt(conn, tenant_id, None, None, "started", "ACCEPT_STARTED")
        if refused:
            raise ClientError(429, "INVITE_START_RATE_LIMITED",
                              "too many invitation sign-in starts for this client; try again later")

    def accept(self, *, tenant_id: str, token: str, claims: dict[str, Any], issuer: str,
               idp_roles: frozenset[str]) -> Accepted:
        """Bind the authenticated IdP identity (validated ``claims``) to the invited membership. Raises
        ``ClientError`` on refusal AFTER committing the refusal's bookkeeping."""
        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub:
            raise ClientError(401, "UNAUTHENTICATED", "no authenticated subject")
        if not isinstance(token, str) or not token.startswith(TOKEN_PREFIX) or len(token) > 200:
            token = ""
        sh = subject_hash(self.settings.audit_hmac_key, issuer, sub)
        refusal: tuple[int, str, str] | None = None
        result: Accepted | None = None
        with self.db.scoped(tenant_id) as conn:
            tstatus = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tenant_id}).scalar()
            if tstatus is None:  # an unknown client: nothing to record (no chain for invented tenants)
                raise ClientError(404, "INVITATION_INVALID", "unknown, used or invalid invitation")
            recent = conn.execute(text(
                "SELECT count(*) FROM client_invitation_attempts WHERE tenant_id=:t AND subject_hash=:s AND"
                " outcome='refused' AND created_at > clock_timestamp() - make_interval(secs => :w)"),
                {"t": tenant_id, "s": sh, "w": RATE_WINDOW.total_seconds()}).scalar_one()
            inv = None
            if recent >= MAX_REFUSALS_PER_WINDOW:
                refusal = (429, "INVITE_RATE_LIMITED", "too many refused invitation attempts; try again later")
            else:
                inv = conn.execute(text(f"SELECT {_COLS} FROM client_invitations WHERE token_sha256=:d FOR UPDATE"),
                                   {"d": token_digest(token)}).mappings().first() if token else None
                refusal = self._check(conn, inv, claims, sub, tstatus, idp_roles)
            if refusal is not None:
                self._attempt(conn, tenant_id, inv["invitation_id"] if inv else None, sh, "refused", refusal[1])
            else:
                assert inv is not None
                result = self._bind(conn, inv, issuer, sub, sh)
        if refusal is not None:  # bookkeeping above is committed; then refuse
            raise ClientError(refusal[0], refusal[1], refusal[2])
        assert result is not None
        return result

    def _check(self, conn: Connection, inv: Any, claims: dict[str, Any], sub: str, tstatus: str,
               idp_roles: frozenset[str]) -> tuple[int, str, str] | None:
        if inv is None:
            return 404, "INVITATION_INVALID", "unknown, used or invalid invitation"
        if inv["status"] != "pending":
            return STATUS_CODES.get(inv["status"], (409, "INVITATION_FINAL", "this invitation is final"))
        if inv["expires_at"] <= conn.execute(text("SELECT now()")).scalar_one():
            conn.execute(text("UPDATE client_invitations SET status='expired', version=version+1 WHERE"
                              " invitation_id=:i"), {"i": inv["invitation_id"]})
            return STATUS_CODES["expired"]
        mismatch = None
        if inv["subject_binding"] is not None and inv["subject_binding"] != sub:
            mismatch = "IDENTITY_MISMATCH"
        if mismatch is None and inv["email_normalized"] is not None:
            raw = claims.get("email")
            if not isinstance(raw, str) or claims.get("email_verified") is not True:
                mismatch = "EMAIL_NOT_VERIFIED"
            else:
                try:
                    if normalize_email(raw) != inv["email_normalized"]:
                        mismatch = "EMAIL_MISMATCH"
                except ClientError:
                    mismatch = "EMAIL_MISMATCH"
        if mismatch is not None:
            n = inv["failed_attempts"] + 1
            conn.execute(text("UPDATE client_invitations SET failed_attempts=:n, status=:s, version=version+1 WHERE"
                              " invitation_id=:i"), {"n": n, "s": "locked" if n >= MAX_FAILED_ATTEMPTS else "pending",
                                                     "i": inv["invitation_id"]})
            return 403, mismatch, "the signed-in identity does not match this invitation"
        if tstatus not in ("onboarding", "active"):
            return 403, "CLIENT_SUSPENDED", "this client organization is not accepting members"
        if not set(inv["roles"]) & idp_roles:
            return 403, "IDP_ROLES_MISSING", "the identity provider asserts none of the invited roles"
        return None

    def _bind(self, conn: Connection, inv: Any, issuer: str, sub: str, sh: str | None) -> Accepted:
        tid = inv["tenant_id"]
        conn.execute(text("SELECT set_config('app.oidc_issuer', :i, true), set_config('app.oidc_subject', :s, true)"),
                     {"i": issuer, "s": sub})
        conn.execute(text("INSERT INTO users (issuer, subject) VALUES (:i, :s) ON CONFLICT (issuer, subject) DO NOTHING"),
                     {"i": issuer, "s": sub})
        uid = conn.execute(text("SELECT user_id FROM users WHERE issuer=:i AND subject=:s"),
                           {"i": issuer, "s": sub}).scalar_one()
        if conn.execute(text("SELECT 1 FROM tenant_memberships WHERE tenant_id=:t AND actor_id=:a AND user_id<>:u"),
                        {"t": tid, "a": inv["actor_id"], "u": uid}).first():
            raise ClientError(409, "ACTOR_TAKEN", "this actor id belongs to another user")
        try:
            with conn.begin_nested():
                mid = conn.execute(text(
                    "INSERT INTO tenant_memberships (user_id, tenant_id, brand_id, property_id, actor_id, roles, kind,"
                    " human, created_by) VALUES (:u, :t, :b, NULL, :a, :r, :k, true, :c) RETURNING membership_id"),
                    {"u": uid, "t": tid, "b": inv["brand_id"], "a": inv["actor_id"], "r": sorted(inv["roles"]),
                     "k": inv["kind"], "c": f"invitation:{inv['invitation_id']}"}).scalar_one()
        except IntegrityError:
            raise ClientError(409, "MEMBERSHIP_EXISTS", "an active membership for this user and scope exists") from None
        conn.execute(text("UPDATE client_invitations SET status='accepted', accepted_at=now(), accepted_user_id=:u,"
                          " accepted_subject_hash=:sh, version=version+1 WHERE invitation_id=:i"),
                     {"u": uid, "sh": sh, "i": inv["invitation_id"]})
        m = conn.execute(text("SELECT status, version FROM client_team_members WHERE tenant_id=:t AND actor_id=:a"
                              " FOR UPDATE"), {"t": tid, "a": inv["actor_id"]}).mappings().one()
        conn.execute(text("UPDATE client_team_members SET status='active', user_id=:u, status_reason=NULL,"
                          " version=version+1, updated_by=:by, updated_at=now() WHERE tenant_id=:t AND actor_id=:a"),
                     {"u": uid, "by": inv["actor_id"], "t": tid, "a": inv["actor_id"]})
        TeamStore._event(conn, tid, inv["actor_id"], m["status"], "active", m["version"] + 1, inv["actor_id"],
                         "invitation accepted", {"invitation_id": str(inv["invitation_id"])})
        self._attempt(conn, tid, inv["invitation_id"], sh, "accepted", "ACCEPTED")
        self._audit(conn, None, tid, "team.invitation_accepted",
                    {"member": inv["actor_id"], "ref": str(inv["invitation_id"]),
                     "invitation_id": str(inv["invitation_id"]), "membership_id": str(mid), "subject_hash": sh,
                     "roles": sorted(inv["roles"])}, inv["brand_id"])
        return Accepted(tenant_id=tid, brand_id=inv["brand_id"], actor_id=inv["actor_id"],
                        roles=frozenset(inv["roles"]), membership_id=str(mid), user_id=str(uid),
                        invitation_id=str(inv["invitation_id"]))


__all__ = ["InvitationStore", "Accepted", "normalize_email", "token_digest", "TOKEN_PREFIX", "MAX_FAILED_ATTEMPTS",
           "MAX_REFUSALS_PER_WINDOW", "client_start_limit", "request_digest"]
