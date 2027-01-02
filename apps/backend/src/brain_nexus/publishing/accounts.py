"""Social account registry (Mission 37 lane E; migration 0023 ``social_accounts``; sandbox, pre-T00; PROPOSED).

Authorized administrators add any number of accounts under a brand without code changes. Deterministic rules:

* Who: a human ``tenant_admin`` (tenant-wide) or ``publisher`` of that brand, or a platform administrator. Client
  principals and machine principals never change accounts.
* Limits: the client's ``client_entitlements.max_accounts``; an archived/suspended client cannot add accounts.
* Platforms: only ``ENABLED_PLANNING`` platforms (``publishing.platforms.descriptors.require_enabled``; today
  WhatsApp + YouTube) can leave ``draft``. An account on a disabled / excluded / pending-scope platform can only be
  recorded as ``disabled`` and every activation attempt is refused with the descriptor's own code.
* Credentials: only a ``vault://`` *reference* is stored (DB CHECK); raw tokens/keys are refused on input and never
  returned. ``live_enabled`` is pinned false in the DB.
* Connection: ``draft -> pending_authorization`` (needs a credential reference) ``-> connected_synthetic`` (synthetic
  authorization: WhatsApp via the manual-administrator receipt path, YouTube OAuth exchange stays disabled). Any state
  ``-> disabled``; ``disabled -> draft``; ``archived`` is terminal.
* Property: one of the same brand that is not archived. It is never chosen by the system. It cannot change while a publication
  of the account still waits (that one was approved for the property it was planned for), nor while another property posts
  through the account.
* Somebody limited to one property adds and changes only accounts of that property. An account without one is for people of the whole
  brand, except for giving it its first property, and nothing else with it.
* Mission 47: ``connection_state`` says what is really there, read from the platform's own record and never from what somebody typed: a connection of
  the stand-in is ``test``, a channel of WhatsApp is ``by_hand``. A really connected account can be paused and goes on without a new sign-in. It is
  disconnected before it is archived, so no key stays behind.
* Every change is optimistic (``expected_version``) and audited in the client's chain in the same transaction.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import audit, limit_refusals
from brain_nexus.core.authz import NOT_YOUR_PROPERTY, Principal, is_client, property_in_scope
from brain_nexus.core.clients import ClientError, _json, is_platform_admin, row, target_tenant
from brain_nexus.core.commercial import subscriptions
from brain_nexus.core.contracts import EventStatus
from brain_nexus.infra.db import Database
from brain_nexus.publishing.platforms import switches
from brain_nexus.publishing.platforms.descriptors import CLOSED, DESCRIPTORS, PlatformDenied, require_enabled

ACCOUNT_ROLES = frozenset({"tenant_admin", "publisher"})
STATUSES = ("draft", "pending_authorization", "connected_synthetic", "suspended", "disabled", "archived")
TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"pending_authorization", "disabled", "archived"}),
    "pending_authorization": frozenset({"connected_synthetic", "draft", "disabled", "archived"}),
    "connected_synthetic": frozenset({"suspended", "disabled", "archived"}),
    # Mission 38 lane E: temporary suspension keeps the synthetic authorization; resuming needs a live client and an
    # enabled platform again. Schedules of a suspended account are paused (cause ``CASCADE:ACCOUNT_SUSPENDED``);
    # Mission 39 lane J: they resume automatically once every cascade cause has cleared (core.schedule_resume).
    "suspended": frozenset({"connected_synthetic", "disabled", "archived"}),
    "disabled": frozenset({"draft", "archived"}),
    "archived": frozenset(),
}
# Accounts in these states are never eligible for automation runs or schedules (workflows.automation.store).
INELIGIBLE_STATUSES = ("suspended", "disabled", "archived")
_NOTIFY_SEVERITY = {"suspended": "warning", "disabled": "warning", "archived": "warning"}
FORMATS = frozenset({"whatsapp_text", "whatsapp_image", "whatsapp_carousel", "youtube_short", "youtube_longform",
                     "static_graphic", "carousel", "presenter_video", "article"})
EDITABLE = ("display_name", "owner_actor_id", "language", "timezone", "target_audience", "content_categories",
            "posting_frequency", "approved_formats", "instructions", "approval_required", "budget_microcredits",
            "credential_ref", "property_id")
SECRETISH = re.compile(r"(sk-[A-Za-z0-9]{16,}|ya29\.|EAA[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}|-----BEGIN)")
ACCOUNT_ID = re.compile(r"^[a-z0-9][a-z0-9_.:-]{1,63}$")


# connection_state -> what a person reads
SAYS = {
    "archived": "Kept for the record.",
    "unavailable": "There is no connection to this platform yet.",
    "off": "Somebody switched it off. Nothing goes out here.",
    "paused": "Paused. Nothing goes out here until somebody lets it go on; the connection stays.",
    "test": "A connection for testing: nothing reaches the channel.",
    "disconnected": "The channel was disconnected. Connect it again before anything can go out.",
    "permission_missing": "YouTube does not allow everything any more that publishing needs. Connect it again and allow all that is asked.",
    "needs_sign_in": "The permission ended. The owner of the channel has to sign in again.",
    "renewal_failed": "Connected, but the last renewal of the permission failed. It is tried again by itself.",
    "connected": "Connected. The permission is renewed by itself; YouTube does not say when it ends.",
    "waiting": "The owner of the channel has to sign in to it.",
    "not_connected": "Connect it when you want to publish there; planning works without it.",
    "channel_problem": "The platform does not let the application post here any more. The page of the connection says what a person has to do.",
    "channel_connected": "Connected. The platform confirmed the channel and the right to post when it was last checked.",
    "by_hand": "A person posts here by hand and records the link. WhatsApp offers no official way for a program to post in a channel.",
    "not_ready": "Say that a person posts here by hand; then the channel can be used."}


def connection_state(a: dict[str, Any], platform_state: str, yt: dict[str, Any] | None) -> str:
    """``yt``: the newest record of the connection to YouTube, Telegram or Facebook, or ``None``."""
    if a["status"] == "archived":
        return "archived"
    if platform_state != "ENABLED_PLANNING":
        return "closed" if platform_state == CLOSED else "unavailable"
    if a["status"] in ("disabled", "suspended"):
        return "off" if a["status"] == "disabled" else "paused"
    if a["platform"] == "whatsapp":
        return "by_hand" if a["status"] == "connected_synthetic" else "not_ready"
    if yt is not None:
        code = yt["last_health_code"] or ""
        if yt["status"] == "revoked":
            return "disconnected"
        if a["platform"] in ("telegram", "facebook"):
            return "channel_problem" if yt["status"] == "needs_reauth" else "test" if yt["synthetic"] else "channel_connected"
        if yt["status"] == "needs_reauth":
            return "permission_missing" if code.startswith("SCOPES_") else "needs_sign_in"
        return "test" if yt["synthetic"] else "renewal_failed" if code.startswith("REFRESH_") else "connected"
    return "test" if a["status"] == "connected_synthetic" else "waiting" if a["status"] == "pending_authorization" else "not_connected"


def _really(yt: dict[str, Any] | None) -> bool:
    return yt is not None and yt["status"] != "revoked" and not yt["synthetic"]


def next_statuses(a: dict[str, Any], yt: dict[str, Any] | None) -> frozenset[str]:
    """Where this account can go from here. A real connection never turns into one of the stand-in; it is paused and goes on as it was."""
    may = TRANSITIONS[a["status"]]
    if a["platform"] == "whatsapp" and a["status"] == "draft":
        may |= {"connected_synthetic"}  # nobody signs in to a channel of WhatsApp: a person says that somebody posts by hand
    if _really(yt):
        may = (may | {"suspended"} if a["status"] in ("draft", "pending_authorization") else
               may | {"draft"} if a["status"] == "suspended" else may) - {"pending_authorization", "connected_synthetic"}
    return may


def _connections(conn: Connection, tenant: str, ids: list[str]) -> dict[str, dict[str, Any]]:
    return {r["account_id"]: dict(r) for r in conn.execute(text(
        "SELECT DISTINCT ON (account_id) account_id, status, synthetic, last_health_code, last_refresh_at FROM (SELECT account_id, status, synthetic,"
        " last_health_code, last_refresh_at, connected_at FROM youtube_connections WHERE tenant_id=:t AND account_id = ANY(:a) UNION ALL SELECT account_id,"
        " status, synthetic, last_health_code, last_checked_at, connected_at FROM channel_connections WHERE tenant_id=:t AND account_id = ANY(:a)) c"
        " ORDER BY account_id, (status <> 'revoked') DESC, connected_at DESC"),
        {"t": tenant, "a": ids}).mappings()}


def _authorize(p: Principal, tenant: str, brand: str) -> None:
    if is_platform_admin(p):
        return
    if is_client(p) or not p.human:
        raise ClientError(403, "FORBIDDEN", "only a human internal administrator manages accounts")
    if p.scope.tenant_id != tenant or p.scope.brand_id not in (None, brand):
        raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
    if not p.roles & ACCOUNT_ROLES:
        raise ClientError(403, "FORBIDDEN", f"one of the roles {sorted(ACCOUNT_ROLES)} is required")


def _validate(body: dict[str, Any]) -> None:
    for k in ("display_name", "instructions", "target_audience", "handle"):
        v = body.get(k)
        if isinstance(v, str) and SECRETISH.search(v):
            raise ClientError(422, "SECRET_REFUSED", f"{k} looks like a credential; store a vault:// reference only")
    tz = body.get("timezone")
    if tz is not None:
        try:
            ZoneInfo(tz)
        except Exception:  # noqa: BLE001
            raise ClientError(422, "VALIDATION_FAILED", "timezone is not an IANA time zone") from None
    fmts = set(body.get("approved_formats") or [])
    if fmts - FORMATS:
        raise ClientError(422, "VALIDATION_FAILED", "unknown content formats", {"unknown": sorted(fmts - FORMATS)})
    freq = body.get("posting_frequency")
    if freq is not None:
        per_day = freq.get("per_day")
        if per_day is not None and not (isinstance(per_day, int) and 0 <= per_day <= 48):
            raise ClientError(422, "VALIDATION_FAILED", "posting_frequency.per_day must be 0..48")
    ref = body.get("credential_ref")
    if ref is not None and not re.match(r"^vault://[A-Za-z0-9/_.-]{3,250}$", ref):
        raise ClientError(422, "CREDENTIAL_REF_INVALID", "credential_ref must be a vault:// reference")


@dataclass
class AccountStore:
    db: Database
    settings: Settings

    def _audit(self, conn: Connection, tenant: str, brand: str, actor: str, event: str, ref: str,
               detail: dict[str, Any]) -> None:
        env = audit.audit_envelope(
            tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type=event, task_id=ref,
            correlation_id=ref, idempotency_key=f"{ref}:{event}:{uuid.uuid4()}", payload_ref=f"account:{ref}",
            status=EventStatus.accepted)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    @staticmethod
    def _property(conn: Connection, p: Principal, tenant: str, brand: str, pid: str | None) -> None:
        """An account belongs to a property of its own brand that is in use and open to this person, or to none."""
        if not property_in_scope(p, pid):
            raise ClientError(403, "SCOPE_DENIED", "you work for one property: the account has to belong to that one")
        if pid is None:
            return
        status = conn.execute(text("SELECT status FROM properties WHERE property_id=:p AND brand_id=:b AND tenant_id=:t"),
                              {"p": pid, "b": brand, "t": tenant}).scalar()
        if status is None:
            raise ClientError(422, "VALIDATION_FAILED", "property does not belong to the brand")
        if status == "archived":
            raise ClientError(409, "PROPERTY_ARCHIVED", "an archived property cannot take an account")

    @staticmethod
    def _may_move(conn: Connection, tenant: str, account_id: str, pid: str | None) -> None:
        """Called with the account locked. A publication keeps the property it was approved for, so none may be under way."""
        from brain_nexus.publishing.engine.service import CLOSED

        waits = conn.execute(text("SELECT count(*) FROM publication_jobs WHERE tenant_id=:t AND account_id=:a AND property_id IS NOT NULL"
                                  " AND property_id IS DISTINCT FROM CAST(:p AS text) AND NOT state = ANY(:c)"),
                             {"t": tenant, "a": account_id, "p": pid, "c": list(CLOSED)}).scalar_one()
        if waits:
            raise ClientError(409, "PUBLICATION_WAITS", "a publication of this account still waits and was approved for the present"
                              " property: finish or cancel it first", {"waiting": waits})
        other = pid and conn.execute(text(
            "SELECT coalesce(p.name, p.slug) FROM property_routes r JOIN properties p ON p.property_id=r.property_id WHERE r.tenant_id=:t"
            " AND r.account_id=:a AND r.mode<>'off' AND r.property_id<>:p LIMIT 1"), {"t": tenant, "a": account_id, "p": pid}).scalar()
        if other:
            raise ClientError(409, "OTHER_PROPERTY_USES_ACCOUNT", f"“{other}” still works through this account: switch that off first")

    def _get(self, conn: Connection, tenant: str, account_id: str) -> dict[str, Any]:
        r = conn.execute(text("SELECT * FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                         {"t": tenant, "a": account_id}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "account not found")
        return self.view(row(r), switches.states(conn, tenant), _connections(conn, tenant, [account_id]).get(account_id))

    @staticmethod
    def view(a: dict[str, Any], platforms: dict[str, Any] = DESCRIPTORS, yt: dict[str, Any] | None = None) -> dict[str, Any]:
        d = platforms.get(a["platform"])
        state = connection_state(a, d.state if d else "UNKNOWN", yt)
        return {**a, "platform_state": d.state if d else "UNKNOWN",
                "publishing_method": d.publishing_method if d else "NONE",
                "credential_configured": a.get("credential_ref") is not None,
                "connection_state": state, "connection_text": d.reason if state == "closed" and d else SAYS[state],
                "next_statuses": sorted(next_statuses(a, yt))}

    def list(self, p: Principal, tenant_id: str | None, brand_id: str | None = None, *, platform: str | None = None,
             status: str | None = None, q: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        b = p.scope.brand_id or brand_id
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        where, args = ["tenant_id=:t"], {"t": tid, "lim": max(1, min(limit, 200)), "off": max(0, offset)}
        for col, val in (("brand_id", b), ("platform", platform), ("status", status)):
            if val:
                where.append(f"{col}=:{col}")
                args[col] = val
        if q:
            where.append("(handle ILIKE :q OR display_name ILIKE :q)")
            args["q"] = f"%{q[:100]}%"
        if p.accounts is not None:  # Mission 39 lane H: an account-scoped member sees only its accounts
            where.append("account_id = ANY(:mine)")
            args["mine"] = sorted(p.accounts)
        w = " AND ".join(where)
        with self.db.scoped(tid, b) as conn:
            total = conn.execute(text(f"SELECT count(*) FROM social_accounts WHERE {w}"), args).scalar_one()
            rows = [row(r) for r in conn.execute(text(
                f"SELECT * FROM social_accounts WHERE {w} ORDER BY brand_id, platform, account_id"
                f" LIMIT :lim OFFSET :off"), args).mappings()]
            platforms, yt = switches.states(conn, tid), _connections(conn, tid, [r["account_id"] for r in rows])
            items = [self.view(r, platforms, yt.get(r["account_id"])) for r in rows]
        return {"items": items, "total": total, "limit": args["lim"], "offset": args["off"]}

    def get(self, p: Principal, tenant_id: str | None, account_id: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            a = self._get(conn, tid, account_id)
        if p.scope.brand_id not in (None, a["brand_id"]) or (p.accounts is not None and account_id not in p.accounts):
            raise ClientError(404, "NOT_FOUND", "account not found")
        return a

    def create(self, p: Principal, tenant_id: str | None, body: dict[str, Any]) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        brand = body["brand_id"]
        _authorize(p, tid, brand)
        if p.accounts is not None:  # Mission 39 lane H: an account-scoped member cannot add accounts
            raise ClientError(403, "ACCOUNT_SCOPE_DENIED", "an account-scoped member cannot register new accounts")
        _validate(body)
        platform = body["platform"]
        if platform not in DESCRIPTORS:
            raise ClientError(422, "UNKNOWN_PLATFORM", f"unknown platform {platform!r}")
        status = "draft"
        reason = None
        try:
            require_enabled(platform)
        except PlatformDenied as e:
            status, reason = "disabled", e.code
        aid = body.get("account_id") or f"{brand}-{platform}-{uuid.uuid4().hex[:8]}"
        if not ACCOUNT_ID.match(aid):
            raise ClientError(422, "VALIDATION_FAILED", "account_id must be a lowercase id")
        with limit_refusals.noted(self.db, self.settings, tid, brand, p.actor_id, "max_accounts"), self.db.scoped(tid, brand) as conn:
            st = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
            if st in ("suspended", "archived"):
                raise ClientError(403, f"CLIENT_{st.upper()}", f"client is {st}: accounts cannot be added")
            b = conn.execute(text("SELECT status FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                             {"b": brand, "t": tid}).scalar()
            if b is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            if b == "archived":
                raise ClientError(409, "BRAND_ARCHIVED", "an archived brand cannot add accounts")
            subscriptions.check_platform(subscriptions.advance(conn, tid), body["platform"])
            lim = conn.execute(text("SELECT max_accounts FROM client_entitlements WHERE tenant_id=:t"),
                               {"t": tid}).scalar()
            have = conn.execute(text("SELECT count(*) FROM social_accounts WHERE tenant_id=:t AND status<>'archived'"),
                                {"t": tid}).scalar_one()
            if lim is not None and have >= lim:
                raise ClientError(422, "LIMIT_EXCEEDED", "account limit reached", {"max_accounts": lim})
            self._property(conn, p, tid, brand, body.get("property_id") or None)
            try:
                with conn.begin_nested():
                    conn.execute(text(
                        "INSERT INTO social_accounts (account_id, tenant_id, brand_id, property_id, platform, handle,"
                        " display_name, owner_actor_id, status, credential_ref, language, timezone, target_audience,"
                        " content_categories, posting_frequency, approved_formats, instructions, approval_required,"
                        " budget_microcredits, created_by) VALUES (:id, :t, :b, :prop, :pl, :h, :dn, :own, :st, :cr,"
                        " :lang, :tz, :aud, :cats, CAST(:freq AS jsonb), :fmts, :ins, :appr, :bud, :a)"),
                        {"id": aid, "t": tid, "b": brand, "prop": body.get("property_id"), "pl": platform,
                         "h": body["handle"], "dn": body["display_name"], "own": body.get("owner_actor_id"),
                         "st": status, "cr": body.get("credential_ref"), "lang": body.get("language") or "en",
                         "tz": body.get("timezone") or "UTC", "aud": body.get("target_audience"),
                         "cats": list(body.get("content_categories") or []),
                         "freq": _json(body.get("posting_frequency") or {}),
                         "fmts": list(body.get("approved_formats") or []), "ins": body.get("instructions"),
                         "appr": body.get("approval_required", True), "bud": body.get("budget_microcredits"),
                         "a": p.actor_id})
            except IntegrityError:
                raise ClientError(409, "ACCOUNT_EXISTS", "an account with this id or platform handle exists") from None
            self._audit(conn, tid, brand, p.actor_id, "account.created", aid,
                        {"platform": platform, "status": status, "disabled_reason": reason})
            out = self._get(conn, tid, aid)
        out["disabled_reason"] = reason
        return out

    def update(self, p: Principal, tenant_id: str | None, account_id: str, body: dict[str, Any]) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        _validate(body)
        with self.db.scoped(tid) as conn:
            cur = conn.execute(text("SELECT * FROM social_accounts WHERE tenant_id=:t AND account_id=:a FOR UPDATE"),
                               {"t": tid, "a": account_id}).mappings().first()
            if cur is None or (p.accounts is not None and account_id not in p.accounts):  # Mission 39 lane H
                raise ClientError(404, "NOT_FOUND", "account not found")
            _authorize(p, tid, cur["brand_id"])
            if cur["status"] == "archived":
                raise ClientError(409, "ACCOUNT_ARCHIVED", "an archived account cannot be changed")
            if cur["version"] != body["expected_version"]:
                raise ClientError(409, "VERSION_CONFLICT", "account changed since it was read",
                                  {"version": cur["version"]})
            changes = {k: body[k] for k in EDITABLE if k in body and body[k] != cur[k]}
            first = cur["property_id"] is None and set(changes) == {"property_id"}  # its first property, and nothing else with it
            if not first and not property_in_scope(p, cur["property_id"]):
                raise ClientError(403, "SCOPE_DENIED", NOT_YOUR_PROPERTY)
            if "credential_ref" in changes and cur["status"] == "connected_synthetic":
                raise ClientError(409, "RECONNECT_REQUIRED", "disable the account before changing its credential")
            if "property_id" in changes:
                self._property(conn, p, tid, cur["brand_id"], changes["property_id"])
                self._may_move(conn, tid, account_id, changes["property_id"])
            sets = []
            args: dict[str, Any] = {"t": tid, "a": account_id}
            for k, v in changes.items():
                if k == "posting_frequency":
                    sets.append(f"{k}=CAST(:{k} AS jsonb)")
                    args[k] = _json(v)
                else:
                    sets.append(f"{k}=:{k}")
                    args[k] = list(v) if isinstance(v, (list, tuple)) else v
            if sets:
                conn.execute(text(f"UPDATE social_accounts SET {', '.join(sets)}, version=version+1, updated_at=now()"
                                  f" WHERE tenant_id=:t AND account_id=:a"), args)
                self._audit(conn, tid, cur["brand_id"], p.actor_id, "account.updated", account_id,
                            {"fields": sorted(changes), "credential_ref_changed": "credential_ref" in changes,
                             **({"property_from": cur["property_id"], "property_to": changes["property_id"]} if "property_id" in changes else {})})
            return self._get(conn, tid, account_id)

    def transition(self, p: Principal, tenant_id: str | None, account_id: str, to: str, expected_version: int,
                   reason: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        if to not in STATUSES:
            raise ClientError(422, "VALIDATION_FAILED", "unknown account status")
        with self.db.scoped(tid) as conn:
            cur = conn.execute(text("SELECT * FROM social_accounts WHERE tenant_id=:t AND account_id=:a FOR UPDATE"),
                               {"t": tid, "a": account_id}).mappings().first()
            if cur is None or (p.accounts is not None and account_id not in p.accounts):  # Mission 39 lane H
                raise ClientError(404, "NOT_FOUND", "account not found")
            _authorize(p, tid, cur["brand_id"])
            if not property_in_scope(p, cur["property_id"]):
                raise ClientError(403, "SCOPE_DENIED", NOT_YOUR_PROPERTY)
            if cur["version"] != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "account changed since it was read",
                                  {"version": cur["version"]})
            yt = _connections(conn, tid, [account_id]).get(account_id)
            if to not in (may := next_statuses(dict(cur), yt)):
                raise ClientError(409, "INVALID_TRANSITION", f"{cur['status']} -> {to} is not allowed", {"allowed": sorted(may)})
            if to == "archived" and yt is not None and yt["status"] != "revoked":
                raise ClientError(409, "DISCONNECT_FIRST", "this account is still connected to its channel: disconnect it first, then archive it")
            if to in ("draft", "pending_authorization", "connected_synthetic"):
                try:
                    require_enabled(cur["platform"], conn, tid)
                except PlatformDenied as e:
                    raise ClientError(403, e.code, e.message) from None
                if to == "connected_synthetic" or _really(yt):
                    ClientStoreGuard.require_live_client(conn, tid)
            if to == "pending_authorization" and not cur["credential_ref"] and cur["platform"] != "whatsapp":
                raise ClientError(422, "CREDENTIAL_REF_REQUIRED", "set a vault:// credential reference first")
            auth = {"pending_authorization": "pending", "connected_synthetic": "authorized_synthetic",
                    "suspended": cur["authorization_state"],
                    "disabled": "revoked" if cur["authorization_state"] != "none" else "none",
                    "draft": "none", "archived": "revoked" if cur["authorization_state"] != "none" else "none"}[to]
            if _really(yt) and yt["status"] == "connected":
                auth = "authorized"  # the permission of the owner is still there, whether something may go out now or not
            conn.execute(text("UPDATE social_accounts SET status=:s, authorization_state=:au, version=version+1,"
                              " updated_at=now() WHERE tenant_id=:t AND account_id=:a"),
                         {"s": to, "au": auth, "t": tid, "a": account_id})
            paused_ids: list[str] = []
            if to in INELIGIBLE_STATUSES:
                # Mission 39 lane J: the cause is recorded so the pause can be lifted when it clears
                paused_ids = [str(r[0]) for r in conn.execute(text(
                    "UPDATE automation_schedules SET status='paused', status_reason=:cause, version=version+1,"
                    " updated_at=now() WHERE tenant_id=:t AND account_id=:a AND status='active'"
                    " RETURNING schedule_id"), {"t": tid, "a": account_id, "cause": f"CASCADE:ACCOUNT_{to.upper()}"}
                ).all()]
            elif cur["status"] in INELIGIBLE_STATUSES:  # eligible again: resume what this cascade paused
                from brain_nexus.core.schedule_resume import resume_cleared

                paused_ids = resume_cleared(
                    conn, tid, actor=p.actor_id, account_id=account_id,
                    audit_fn=lambda c, b, ev, ref, d: self._audit(c, tid, b, p.actor_id, ev, ref, d))
            paused = len(paused_ids) if to in INELIGIBLE_STATUSES else 0
            self._audit(conn, tid, cur["brand_id"], p.actor_id, f"account.{to}", account_id,
                        {"from": cur["status"], "reason": reason[:500], "synthetic": not _really(yt), "paused_schedules": paused})
            from brain_nexus.core.notifications import notify  # Mission 38 lane E: in-app record only

            notify(conn, tid, f"account.{to}", _NOTIFY_SEVERITY.get(to, "info"),
                   f"Account {cur['handle'][:120]} is now {to.replace('_', ' ')}",
                   f"{cur['platform']}: {cur['status']} -> {to}"
                   + (f"; {paused} schedule(s) paused" if paused else ""), "social_account", account_id,
                   cur["brand_id"])
            out = self._get(conn, tid, account_id)
        from brain_nexus.core.schedule_sync import sync_after_cascade  # after commit; never blocks the change

        sync_after_cascade(self.db, self.settings, tid, paused_ids)
        return out


class ClientStoreGuard:
    @staticmethod
    def require_live_client(conn: Connection, tenant_id: str) -> None:
        st = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tenant_id}).scalar()
        if st not in ("active", "onboarding"):
            raise ClientError(403, f"CLIENT_{str(st).upper()}", f"client is {st}")
