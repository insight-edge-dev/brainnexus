"""One account, one Telegram channel or Facebook Page (Mission 48, T07; PROPOSED, beyond RC4). Migration 0137.

What the two platforms share: who may connect, the exact binding (one account to one channel, one channel once in the whole installation, a renewed
connection only to the same channel), the key in the encrypted vault, the state people see, and taking the access back. ``telegram.connections`` and
``facebook.connections`` add how a person connects and what the platform is asked about the right to post.

A connection is ``connected`` only after the platform itself confirmed the key, the channel and the right to post. ``needs_reauth`` means that a person
has to do something at the platform or here; ``last_health_code`` says what, and ``check`` asks again. Every step is in the audit chain, without any key.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, ClassVar

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.environment import PRODUCTION, canonical_env
from brain_nexus.config.settings import Settings
from brain_nexus.core import audit
from brain_nexus.core.authz import (
    NOT_YOUR_PROPERTY,
    Principal,
    account_in_scope,
    is_client,
    property_in_scope,
)
from brain_nexus.core.contracts import EventStatus, format_utc
from brain_nexus.core.schedule_resume import CHANNEL_REVOKED, resume_cleared
from brain_nexus.infra.db import Database
from brain_nexus.publishing.platforms import switches
from brain_nexus.publishing.platforms.channel_transport import (
    ChannelApiError,
    ChannelConfig,
    ChannelTransport,
)
from brain_nexus.publishing.platforms.descriptors import (
    CLOSED_CODE,
    PlatformDenied,
    require_enabled,
)
from brain_nexus.publishing.youtube.config import YouTubeConfig, YouTubeConfigError
from brain_nexus.publishing.youtube.vault import REF, TokenVault, VaultError

MANAGE_ROLES = frozenset({"tenant_admin", "publisher"})
COLS = ("connection_id, account_id, brand_id, platform, external_id, title, username, operator_id, operator_name, status, granted, token_expires_at,"
        " data_access_expires_at, synthetic, transport, live_enabled, connected_by, connected_at, last_checked_at, last_health_code, revoked_by, revoked_at,"
        " version, updated_at")
NEEDS_REAUTH, RIGHT_MISSING, OTHER_CHANNEL = "ACCOUNT_NEEDS_REAUTH", "ACCOUNT_RIGHT_MISSING", "ACCOUNT_CHANNEL_MISMATCH"
HELD = "ACCOUNT_POLICY_BLOCKED"


class ChannelError(Exception):
    """``retry_after_s``: the platform named a time to wait. ``again``: the same may work later without a person."""

    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None, *, again: bool = False, retry_after_s: float | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details, self.again, self.retry_after_s = status, code, message, details, again, retry_after_s


def make_ref(tenant: str, platform: str, kind: str, object_id: str) -> str:
    ref = f"vault://bn/{re.sub(r'[^a-z0-9_.-]', '-', tenant.lower())[:60]}/{platform}/{kind}/{object_id.lower()}"
    if not REF.match(ref):
        raise VaultError("VAULT_REF_INVALID", "could not build a valid vault reference")
    return ref


def view(r: Any) -> dict[str, Any]:
    d = {k: list(v) if isinstance(v, (list, tuple)) else format_utc(v) if isinstance(v, datetime) else str(v) if isinstance(v, uuid.UUID) else v
         for k, v in dict(r).items()}
    return d | {"token_stored": d["status"] != "revoked"}  # a reference exists; the key itself is never returned


@dataclass(frozen=True)
class Found:
    """What the platform itself said about the channel and our right there."""

    external_id: str
    title: str | None
    username: str | None
    operator_id: str
    operator_name: str | None
    granted: tuple[str, ...]
    token_expires_at: datetime | None = None
    data_access_expires_at: datetime | None = None


@dataclass
class ChannelStore:
    db: Database
    settings: Settings
    config: ChannelConfig
    transport: ChannelTransport
    keys: YouTubeConfig  # holds the one key of the vault (``BN_YOUTUBE_TOKEN_KEY``)
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    platform = ""
    label = ""
    unit = "channel"

    # ---- what a platform says itself --------------------------------------------------------------------------
    def look(self, token: str, c: dict[str, Any]) -> Found:
        """Ask the platform about the bound channel. ``ChannelError`` with ``ACCOUNT_…`` when the key, the channel or the right is not there."""
        raise NotImplementedError

    def held_because(self, c: dict[str, Any] | None) -> list[dict[str, str]]:
        """What is still missing outside this application, in plain words."""
        return []

    # ---- helpers ------------------------------------------------------------------------------------------------
    def vault(self) -> TokenVault:
        try:
            return TokenVault(self.keys.token_key(), self.keys.token_key_id)
        except YouTubeConfigError as e:
            raise ChannelError(409, e.code, "the key of the vault is not set on this installation, so no access can be stored") from None

    def _audit(self, conn: Connection, tenant: str, brand: str, actor: str, event: str, ref: str, detail: dict[str, Any], ok: bool = True) -> None:
        env = audit.audit_envelope(
            tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type=event, task_id=ref, correlation_id=ref,
            idempotency_key=f"{ref}:{event}:{uuid.uuid4()}", payload_ref=f"{self.platform}:{ref}", status=EventStatus.accepted if ok else EventStatus.rejected)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    @staticmethod
    def _manager(p: Principal, acct: dict[str, Any]) -> None:
        if is_client(p) or not p.human:
            raise ChannelError(403, "HUMAN_REQUIRED", "only a person of the team connects channels")
        if p.scope.brand_id not in (None, acct["brand_id"]):
            raise ChannelError(403, "SCOPE_DENIED", "the brand is outside your access")
        if not p.roles & MANAGE_ROLES:
            raise ChannelError(403, "FORBIDDEN", f"one of the roles {sorted(MANAGE_ROLES)} is required")
        if not property_in_scope(p, acct["property_id"]):
            raise ChannelError(403, "SCOPE_DENIED", NOT_YOUR_PROPERTY)

    def account(self, conn: Connection, tenant: str, account_id: str, p: Principal | None = None) -> dict[str, Any]:
        r = conn.execute(text("SELECT account_id, brand_id, platform, handle, status, property_id FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                         {"t": tenant, "a": account_id}).mappings().first()
        if r is None or (p is not None and p.scope.brand_id not in (None, r["brand_id"])):
            raise ChannelError(404, "ACCOUNT_NOT_FOUND", "account not found")
        if p is not None and not account_in_scope(p, account_id):
            raise ChannelError(403, "ACCOUNT_SCOPE_DENIED", "the account is outside your access")
        try:
            require_enabled(r["platform"])
        except PlatformDenied as e:
            raise ChannelError(403, e.code, e.message) from None
        if r["platform"] != self.platform:
            raise ChannelError(422, "WRONG_PLATFORM", f"this is not a {self.label} account")
        return dict(r)

    def managed(self, p: Principal, account_id: str) -> dict[str, Any]:
        """The account, if this person may change its connection."""
        with self.db.scoped(p.scope.tenant_id) as conn:
            acct = self.account(conn, p.scope.tenant_id, account_id, p)
        self._manager(p, acct)
        return acct

    def to_connect(self, p: Principal, account_id: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """(account, its connection now) when a new connection may begin; every refusal that needs no request to the platform."""
        if self.transport.synthetic and canonical_env(self.settings.env) == PRODUCTION:
            raise ChannelError(409, "REAL_CONNECTION_OFF", f"connecting {self.label} is switched off on this server, and nothing is simulated in production")
        if not self.transport.synthetic and not self.config.connect_flag:
            raise ChannelError(409, "REAL_CONNECTION_OFF", f"connecting {self.label} is switched off on this server")
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            acct = self.account(conn, tenant, account_id, p)
            now = self.live(conn, tenant, account_id)
            closed = switches.closed(conn, tenant, self.platform)
        self._manager(p, acct)
        if closed:
            raise ChannelError(403, CLOSED_CODE, closed)
        if acct["status"] in ("disabled", "archived", "suspended"):
            raise ChannelError(409, "ACCOUNT_NOT_CONNECTABLE", f"the account is {acct['status']}")
        if self.transport.synthetic:
            self._own_kind(now)  # the stand-in never replaces a real connection
        self.vault()  # refuse early when the key could not be stored
        return acct, now

    def live(self, conn: Connection, tenant: str, account_id: str, *, lock: bool = False) -> dict[str, Any] | None:
        r = conn.execute(text(f"SELECT {COLS}, token_ref FROM channel_connections WHERE tenant_id=:t AND account_id=:a AND platform=:p AND status <> 'revoked'"
                              + (" FOR UPDATE" if lock else "")), {"t": tenant, "a": account_id, "p": self.platform}).mappings().first()
        return dict(r) if r else None

    def _own_kind(self, c: dict[str, Any] | None) -> None:
        """A real key is never handed to the stand-in, and a made-up one never to the platform."""
        if c is not None and c["synthetic"] != self.transport.synthetic:
            raise ChannelError(409, "CONNECTION_OF_ANOTHER_KIND", f"this account was connected to the stand-in for {self.label}; connect it again" if c["synthetic"]
                               else f"this account is really connected, but connections to {self.label} are switched off on this server")

    def expected(self, acct: dict[str, Any], cur: dict[str, Any] | None) -> str | None:
        """The channel this account is bound to already: by its connection, or by the exact id in its record."""
        return cur["external_id"] if cur else None

    # ---- connect ------------------------------------------------------------------------------------------------
    def bind(self, p: Principal, account_id: str, token: str, found: Found, *, purpose: str | None = None) -> dict[str, Any]:
        """Store the key and the exact channel. The platform has confirmed both, and the right to post, right before."""
        tenant, vault = p.scope.tenant_id, self.vault()
        try:
            with self.db.scoped(tenant) as conn:
                brand = self.account(conn, tenant, account_id, p)["brand_id"]
            with self.db.scoped(tenant, brand) as conn:
                acct, cur = self.account(conn, tenant, account_id, p), self.live(conn, tenant, account_id, lock=True)
                if self.transport.synthetic:
                    self._own_kind(cur)
                elif cur and cur["synthetic"]:  # the stand-in's connection proves nothing about the real channel
                    self._end(conn, vault, tenant, cur, p.actor_id, "REPLACED_BY_REAL_CONNECTION")
                    cur = None
                if (want := self.expected(acct, cur)) is not None and want != found.external_id:
                    raise ChannelError(409, "CHANNEL_MISMATCH", f"this is not the {self.unit} this account is bound to. Take the old connection back first, or use"
                                       " an account of its own")
                cid = cur["connection_id"] if cur else uuid.uuid4()
                ref = make_ref(tenant, self.platform, "access-token", str(cid))
                vault.put(conn, tenant_id=tenant, brand_id=brand, ref=ref, kind="access_token", secret=token, expires_at=found.token_expires_at)
                said = {"i": cid, "ti": (found.title or "")[:255] or None, "un": (found.username or "")[:100] or None, "oi": found.operator_id,
                        "on": (found.operator_name or "")[:100] or None, "gr": sorted(found.granted), "r": ref, "te": found.token_expires_at,
                        "de": found.data_access_expires_at}
                if cur:
                    conn.execute(text("UPDATE channel_connections SET status='connected', title=:ti, username=:un, operator_id=:oi, operator_name=:on, granted=:gr,"
                                      " token_ref=:r, token_expires_at=:te, data_access_expires_at=:de, last_checked_at=now(), last_health_code='RECONNECTED',"
                                      " version=version+1, updated_at=now() WHERE connection_id=:i"), said)
                else:
                    with conn.begin_nested():
                        conn.execute(text(
                            "INSERT INTO channel_connections (connection_id, tenant_id, brand_id, account_id, platform, external_id, title, username, operator_id,"
                            " operator_name, status, granted, token_ref, token_expires_at, data_access_expires_at, synthetic, transport, connected_by, last_checked_at,"
                            " last_health_code) VALUES (:i, :t, :b, :a, :p, :x, :ti, :un, :oi, :on, 'connected', :gr, :r, :te, :de, :syn, :tr, :u, now(), 'CONNECTED')"),
                            {**said, "t": tenant, "b": brand, "a": account_id, "p": self.platform, "x": found.external_id, "syn": self.transport.synthetic,
                             "tr": "mock" if self.transport.synthetic else "real", "u": p.actor_id})
                # a real access is an authorization, never a permission to publish
                conn.execute(text("UPDATE social_accounts SET credential_ref=:r, authorization_state=:au, status=CASE WHEN status IN ('draft','pending_authorization')"
                                  " AND :syn THEN 'connected_synthetic' ELSE status END, version=version+1, updated_at=now() WHERE tenant_id=:t AND account_id=:a"),
                             {"r": ref, "au": "authorized_synthetic" if self.transport.synthetic else "authorized", "syn": self.transport.synthetic, "t": tenant,
                              "a": account_id})
                self._audit(conn, tenant, brand, p.actor_id, f"{self.platform}.connection.connected", account_id, {
                    "connection_id": str(cid), "channel_id": found.external_id, "rights": sorted(found.granted), "purpose": purpose or ("reconnect" if cur else "connect"),
                    "synthetic": self.transport.synthetic})
                resumed = resume_cleared(conn, tenant, actor=p.actor_id, account_id=account_id,
                                         audit_fn=lambda c, b, ev, r, d: self._audit(c, tenant, b, p.actor_id, ev, r, d))
                out = conn.execute(text(f"SELECT {COLS} FROM channel_connections WHERE connection_id=:i"), {"i": cid}).mappings().one()
        except IntegrityError:
            raise ChannelError(409, "CHANNEL_ALREADY_CONNECTED", f"this {self.unit} is already connected to another account") from None
        self._sync(tenant, resumed)
        return view(out)

    def _sync(self, tenant: str, schedules: list[str]) -> None:
        if schedules:
            try:
                from brain_nexus.core.schedule_sync import sync_after_cascade

                sync_after_cascade(self.db, self.settings, tenant, schedules)
            except Exception:  # noqa: BLE001, S110 - best effort after the commit; the reconcile of schedules repairs a difference
                pass

    # ---- is it still ours ---------------------------------------------------------------------------------------
    def token(self, tenant: str, account_id: str, *, broken: bool = False) -> tuple[str, dict[str, Any]]:
        """(key, connection) for one use in this process. ``broken``: also of a connection that waits for a person, to ask again."""
        vault = self.vault()
        with self.db.scoped(tenant) as conn:
            c = self.live(conn, tenant, account_id)
            if c is None:
                raise ChannelError(409, "ACCOUNT_NOT_CONNECTED", f"no {self.label} connection for this account")
            self._own_kind(c)
            if c["status"] != "connected" and not broken:
                raise ChannelError(409, NEEDS_REAUTH, "the connection waits for a person")
            try:
                return vault.get(conn, tenant_id=tenant, ref=c["token_ref"])[0], c
            except VaultError as e:
                raise ChannelError(409, NEEDS_REAUTH, e.message) from None

    def verified(self, tenant: str, account_id: str, *, broken: bool = False) -> tuple[str, dict[str, Any], Found]:
        """The key, after the platform confirmed it, the exact channel and the right to post just now. What is wrong is written down."""
        token, c = self.token(tenant, account_id, broken=broken)
        try:
            found = self.look(token, c)
            if found.external_id != c["external_id"]:
                raise ChannelError(409, OTHER_CHANNEL, f"the platform answers for another {self.unit} than the one of this account")
        except ChannelApiError as e:
            if e.code == "UNAUTHENTICATED":
                self.mark(tenant, c, "needs_reauth", "KEY_REFUSED")
                raise ChannelError(409, NEEDS_REAUTH, f"{self.label} does not accept the stored access any more; connect the account again") from None
            if e.code != "OFF":
                self.mark(tenant, c, c["status"], f"CHECK_{e.code}")
            raise ChannelError(502, f"CHANNEL_CHECK_{e.code}", str(e.said) if e.code == "OFF" else f"{self.label} did not confirm the {self.unit}",
                               again=True, retry_after_s=e.retry_after_s) from None
        except ChannelError as e:
            if e.code.startswith("ACCOUNT_"):
                self.mark(tenant, c, "needs_reauth", e.code.removeprefix("ACCOUNT_"))
            raise
        with self.db.scoped(tenant, c["brand_id"]) as conn:
            conn.execute(text("UPDATE channel_connections SET status='connected', title=:ti, username=:un, granted=:gr, token_expires_at=:te,"
                              " data_access_expires_at=:de, last_checked_at=now(), last_health_code='CONFIRMED', version=version+1, updated_at=now()"
                              " WHERE connection_id=:i AND status <> 'revoked'"),
                         {"ti": (found.title or "")[:255] or None, "un": (found.username or "")[:100] or None, "gr": sorted(found.granted), "te": found.token_expires_at,
                          "de": found.data_access_expires_at, "i": c["connection_id"]})
            if c["status"] != "connected":
                self._audit(conn, tenant, c["brand_id"], f"system:{self.platform}-check", f"{self.platform}.connection.healthy", account_id,
                            {"connection_id": str(c["connection_id"])})
        return token, c, found

    def mark(self, tenant: str, c: dict[str, Any], status: str, code: str) -> None:
        with self.db.scoped(tenant, c["brand_id"]) as conn:
            conn.execute(text("UPDATE channel_connections SET status=:s, last_health_code=:c, last_checked_at=now(), version=version+1, updated_at=now()"
                              " WHERE connection_id=:i AND status <> 'revoked'"), {"s": status, "c": code[:64], "i": c["connection_id"]})
            self._audit(conn, tenant, c["brand_id"], f"system:{self.platform}-check", f"{self.platform}.connection.unhealthy", c["account_id"],
                        {"connection_id": str(c["connection_id"]), "code": code}, ok=False)

    def open_or_refused(self, tenant: str) -> None:
        """A closed platform is not asked anything, not even read. Only an unclear send is still looked up (``channel_adapter``)."""
        with self.db.scoped(tenant) as conn:
            if closed := switches.closed(conn, tenant, self.platform):
                raise ChannelError(403, CLOSED_CODE, closed)

    def check(self, p: Principal, account_id: str) -> dict[str, Any]:
        """A person asks the platform again, for example after the right was given back there."""
        self.managed(p, account_id)
        self.open_or_refused(p.scope.tenant_id)
        try:
            self.verified(p.scope.tenant_id, account_id, broken=True)
        except ChannelError as e:
            if not e.code.startswith("ACCOUNT_") or e.code == "ACCOUNT_NOT_CONNECTED":
                raise  # what the platform said about the account is told by ``health``
        return self.health(p, account_id)

    def connection(self, tenant: str, account_id: str) -> dict[str, Any] | None:
        with self.db.scoped(tenant) as conn:
            r = conn.execute(text(f"SELECT {COLS} FROM channel_connections WHERE tenant_id=:t AND account_id=:a AND platform=:p ORDER BY connected_at DESC LIMIT 1"),
                             {"t": tenant, "a": account_id, "p": self.platform}).mappings().first()
        return view(r) if r else None

    def listed(self, p: Principal, brand_id: str | None) -> list[dict[str, Any]]:
        tenant, b = p.scope.tenant_id, p.scope.brand_id or brand_id
        with self.db.scoped(tenant, b) as conn:
            return [view(r) for r in conn.execute(text(
                f"SELECT {COLS} FROM channel_connections WHERE tenant_id=:t AND platform=:p AND (CAST(:b AS text) IS NULL OR brand_id=:b)"
                " ORDER BY connected_at DESC LIMIT 500"), {"t": tenant, "b": b, "p": self.platform}).mappings() if account_in_scope(p, r["account_id"])]

    SAYS: ClassVar[dict[str, str]] = {"KEY_REFUSED": "the platform does not accept the stored access any more: connect the account again",
            "NEEDS_REAUTH": "the stored access does not count any more: connect the account again"}

    def health(self, p: Principal, account_id: str) -> dict[str, Any]:
        """The state of the route for the dashboard: what is missing, each with one plain sentence. Asks nobody outside."""
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            acct = self.account(conn, tenant, account_id, p)
            killed = conn.execute(text("SELECT 1 FROM kill_switches WHERE enabled=false AND ((level='global' AND key='*') OR (level='tenant' AND key=:t) OR"
                                       " (level='brand' AND key=:b) OR (level='platform' AND key=:p))"),
                                  {"t": tenant, "b": acct["brand_id"], "p": self.platform}).first()
            tk = conn.execute(text("SELECT active FROM brand_takeovers WHERE tenant_id=:t AND brand_id=:b"), {"t": tenant, "b": acct["brand_id"]}).scalar()
            closed = switches.closed(conn, tenant, self.platform)
        c = self.connection(tenant, account_id)
        out: list[dict[str, str]] = []

        def add(code: str, detail: str) -> None:
            out.append({"code": code, "detail": detail})

        if c is None:
            add("NOT_CONNECTED", f"no {self.unit} is connected to this account yet")
        elif c["status"] == "revoked":
            add("REVOKED", "the access was taken back: connect the account again to publish")
        elif c["status"] == "needs_reauth":
            add("NEEDS_REAUTH", self.SAYS.get(c["last_health_code"] or "", "a person has to connect this account again"))
        if closed:
            add(CLOSED_CODE, closed)
        if acct["status"] in ("suspended", "disabled", "archived"):
            add(f"ACCOUNT_{acct['status'].upper()}", "the account is not in use")
        if killed:
            add("KILL_SWITCH", "a kill switch stops publishing here")
        if tk:
            add("TAKEOVER_ACTIVE", "a person has taken over this brand; automatic work waits")
        if acct["property_id"] is None:
            add("PROPERTY_REQUIRED", "give the account to a property first")
        out += self.held_because(c)
        real = self.transport.synthetic is False
        if real and self.config.publish_flag:
            add("RELEASE_NEEDED", "every post needs a named GO or a standing permission")
        else:
            add("LIVE_PUBLISHING_OFF", f"posting to {self.label} by the application is switched off on this installation")
        healthy = c is not None and c["status"] == "connected"
        stops = {CLOSED_CODE, "KILL_SWITCH", "TAKEOVER_ACTIVE", "PROPERTY_REQUIRED", "HELD_OUTSIDE"}
        ready = healthy and not any(b["code"] in stops or b["code"].startswith("ACCOUNT_") for b in out)
        return {"account_id": account_id, "brand_id": acct["brand_id"], "platform": self.platform, "account_status": acct["status"], "connection": c, "healthy": healthy,
                "readiness": ("UNHEALTHY" if c else "NOT_CONNECTED") if not healthy else "HELD" if not ready else "SANDBOX_PUBLISH_READY" if c["synthetic"] else
                "CONNECTED_RELEASE_NEEDED" if real and self.config.publish_flag else "CONNECTED_PUBLISHING_OFF",
                "live_enabled": False, "blockers": out, "transport": self.transport.name, "synthetic": self.transport.synthetic,
                "can_connect": not closed and (self.transport.synthetic and canonical_env(self.settings.env) != PRODUCTION or not self.transport.synthetic and self.config.connect_flag)}

    # ---- take it back -------------------------------------------------------------------------------------------
    @staticmethod
    def _end(conn: Connection, vault: TokenVault, tenant: str, c: dict[str, Any], actor: str, code: str) -> None:
        vault.destroy(conn, tenant_id=tenant, ref=c["token_ref"])
        conn.execute(text("UPDATE channel_connections SET status='revoked', token_ref=NULL, token_expires_at=NULL, revoked_by=:u, revoked_at=now(),"
                          " last_health_code=:c, version=version+1, updated_at=now() WHERE connection_id=:i"), {"u": actor, "c": code[:64], "i": c["connection_id"]})

    def _revoked(self, conn: Connection, tenant: str, account_id: str) -> None:
        """What else of this account ends with its connection."""

    AT_THE_PLATFORM = ""  # what a person still does there; no request for it exists that would touch only this one channel

    def revoke(self, p: Principal, account_id: str, reason: str) -> dict[str, Any]:
        """The stored key is destroyed at once and the schedules of the account pause. Also possible for a closed platform and with every switch off."""
        tenant, acct, vault = p.scope.tenant_id, self.managed(p, account_id), self.vault()
        with self.db.scoped(tenant, acct["brand_id"]) as conn:
            c = self.live(conn, tenant, account_id, lock=True)
            if c is None:
                raise ChannelError(404, "ACCOUNT_NOT_CONNECTED", "there is no connection to take back")
            self._end(conn, vault, tenant, c, p.actor_id, "REVOKED_HERE")
            conn.execute(text("UPDATE social_accounts SET authorization_state='revoked', credential_ref=NULL, version=version+1, updated_at=now()"
                              " WHERE tenant_id=:t AND account_id=:a"), {"t": tenant, "a": account_id})
            self._revoked(conn, tenant, account_id)
            paused = [str(r) for r in conn.execute(text(
                "UPDATE automation_schedules SET status='paused', status_reason=:cause, version=version+1, updated_at=now() WHERE tenant_id=:t AND account_id=:a"
                " AND status='active' RETURNING schedule_id"), {"t": tenant, "a": account_id, "cause": CHANNEL_REVOKED}).scalars().all()]
            self._audit(conn, tenant, acct["brand_id"], p.actor_id, f"{self.platform}.connection.revoked", account_id,
                        {"connection_id": str(c["connection_id"]), "reason": reason[:500], "paused_schedules": len(paused)})
            out = conn.execute(text(f"SELECT {COLS} FROM channel_connections WHERE connection_id=:i"), {"i": c["connection_id"]}).mappings().one()
        self._sync(tenant, paused)
        return view(out) | {"paused_schedules": len(paused), "at_the_platform": self.AT_THE_PLATFORM}


__all__ = ["COLS", "HELD", "MANAGE_ROLES", "NEEDS_REAUTH", "OTHER_CHANNEL", "RIGHT_MISSING", "ChannelError", "ChannelStore", "Found", "make_ref", "view"]
