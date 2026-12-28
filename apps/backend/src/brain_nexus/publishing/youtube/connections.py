"""YouTube OAuth + connected channels (migration 0032; Mission 39 lane YT; sandbox, pre-T00).

Deterministic code decides every step (never an agent). One connection binds one social account
(``social_accounts``, platform ``youtube``) to one YouTube channel; a client may hold as many YouTube accounts as its
entitlement allows (no fixed number). A physical channel can be connected only once platform-wide.

Flow:

1. **start** (human ``tenant_admin``/``publisher`` of the brand): least-privilege scope list (``SCOPE_PURPOSE``,
   refused ``REFUSED_SCOPES``), redirect URI exact-match allowlist, state (only its SHA-256 is stored) with a TTL,
   PKCE S256. Returns the Google authorization URL.
2. **callback** (the same human): state must exist, be unconsumed (single use: consumed before any network call),
   unexpired, bound to this brand/account, created by the same actor, and carry the same redirect URI. The code is
   exchanged through the transport (never stored); the granted ``scope`` must contain the publish + read scopes and
   nothing broader; ``channels.list mine=true`` discovers the channel (ownership: the channel belongs to the
   consenting Google account); a reconnect must return the same channel. Tokens go to the encrypted vault.
3. **access token**: refreshed through the transport when expired; ``invalid_grant`` -> ``needs_reauth`` (unhealthy;
   publishing blocked) until a reconnect.
4. **revoke**: token revocation call (best effort), vault entries destroyed, connection ``revoked``, account
   authorization ``revoked``, its active schedules paused.

Every step is audited (HMAC chain) without any token, code or verifier.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.environment import PRODUCTION, canonical_env
from brain_nexus.config.settings import Settings
from brain_nexus.core import audit
from brain_nexus.core.authz import NOT_YOUR_PROPERTY, Principal, account_in_scope, is_client, property_in_scope
from brain_nexus.core.contracts import EventStatus, format_utc
from brain_nexus.infra.db import Database
from brain_nexus.publishing.platforms import oauth as prepared
from brain_nexus.publishing.platforms import switches
from brain_nexus.publishing.platforms.descriptors import CLOSED_CODE, PlatformDenied, require_enabled
from brain_nexus.publishing.youtube.config import YouTubeConfig, YouTubeConfigError
from brain_nexus.publishing.youtube.google_api import GoogleApi, GoogleApiError
from brain_nexus.publishing.youtube.transport import GoogleTransport
from brain_nexus.publishing.youtube.vault import TokenVault, VaultError, make_ref

U = prepared.YT
REQUIRED_SCOPES = frozenset({U + "youtube.upload", U + "youtube.readonly"})
DEFAULT_SCOPES = (U + "youtube.upload", U + "youtube.readonly", U + "yt-analytics.readonly")
ANALYTICS_SCOPE = U + "yt-analytics.readonly"
MANAGE_ROLES = frozenset({"tenant_admin", "publisher"})
SANDBOX_MOCK_CLIENT_ID = "sandbox-mock-client.apps.googleusercontent.com"
SANDBOX_MOCK_REDIRECT = "http://127.0.0.1:3100/oauth/youtube/callback"
REFRESH_SKEW = timedelta(seconds=60)


class YouTubeError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def _iso(v: Any) -> Any:
    return format_utc(v) if isinstance(v, datetime) else (str(v) if isinstance(v, uuid.UUID) else v)


CONN_COLS = ("connection_id, account_id, brand_id, youtube_channel_id, channel_title, status, granted_scopes,"
             " access_expires_at, synthetic, transport, live_enabled, connected_by, connected_at, last_refresh_at,"
             " last_health_code, revoked_by, revoked_at, version, updated_at")


def conn_view(r: Any) -> dict[str, Any]:
    d = {k: (list(v) if isinstance(v, (list, tuple)) else _iso(v)) for k, v in dict(r).items()}
    d["token_stored"] = d["status"] != "revoked"  # a reference exists; the value is never returned
    return d


@dataclass
class YouTubeConnectionStore:
    db: Database
    settings: Settings
    config: YouTubeConfig
    transport: GoogleTransport
    clock: Any = field(default=lambda: datetime.now(timezone.utc))

    # ---- helpers --------------------------------------------------------------------------------------------
    def api(self) -> GoogleApi:
        cid = self.config.secret("GOOGLE_CLIENT_ID")
        if not cid and self.transport.synthetic:
            cid = SANDBOX_MOCK_CLIENT_ID  # mock transport only: a synthetic client identity
        return GoogleApi(self.transport, cid, self.config.secret("GOOGLE_CLIENT_SECRET"))

    def vault(self) -> TokenVault:
        try:
            return TokenVault(self.config.token_key(), self.config.token_key_id)
        except YouTubeConfigError as e:
            raise YouTubeError(409, e.code, e.message) from None

    def redirect_allowlist(self) -> tuple[str, ...]:
        uris = self.config.redirect_uris
        return uris if uris or not self.transport.synthetic else (SANDBOX_MOCK_REDIRECT,)

    def _audit(self, conn: Connection, tenant: str, brand: str, actor: str, event: str, ref: str,
               detail: dict[str, Any], ok: bool = True) -> None:
        env = audit.audit_envelope(
            tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type=event, task_id=ref,
            correlation_id=ref, idempotency_key=f"{ref}:{event}:{uuid.uuid4()}", payload_ref=f"youtube:{ref}",
            status=EventStatus.accepted if ok else EventStatus.rejected)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    @staticmethod
    def _manager(p: Principal, acct: dict[str, Any]) -> None:
        if is_client(p) or not p.human:
            raise YouTubeError(403, "HUMAN_REQUIRED", "only a human internal administrator connects channels")
        if p.scope.brand_id not in (None, acct["brand_id"]):
            raise YouTubeError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        if not p.roles & MANAGE_ROLES:
            raise YouTubeError(403, "FORBIDDEN", f"one of the roles {sorted(MANAGE_ROLES)} is required")
        if not property_in_scope(p, acct["property_id"]):
            raise YouTubeError(403, "SCOPE_DENIED", NOT_YOUR_PROPERTY)

    def managed(self, p: Principal, account_id: str) -> dict[str, Any]:
        """The account, if this person may change its connection."""
        with self.db.scoped(p.scope.tenant_id) as conn:
            acct = self._account(conn, p.scope.tenant_id, account_id, p)
        self._manager(p, acct)
        return acct

    def _account(self, conn: Connection, tenant: str, account_id: str, p: Principal | None = None) -> dict[str, Any]:
        r = conn.execute(text("SELECT account_id, brand_id, platform, handle, status, property_id, approval_required"
                              " FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                         {"t": tenant, "a": account_id}).mappings().first()
        if r is None or (p is not None and p.scope.brand_id not in (None, r["brand_id"])):
            raise YouTubeError(404, "ACCOUNT_NOT_FOUND", "account not found")
        if p is not None and not account_in_scope(p, account_id):  # Mission 39 lane J: account-scoped members
            raise YouTubeError(403, "ACCOUNT_SCOPE_DENIED", "account is outside the member's account scope")
        try:
            require_enabled(r["platform"])
        except PlatformDenied as e:
            raise YouTubeError(403, e.code, e.message) from None
        if r["platform"] != "youtube":
            raise YouTubeError(422, "NOT_A_YOUTUBE_ACCOUNT", "account is not a YouTube account")
        return dict(r)

    def _live_conn(self, conn: Connection, tenant: str, account_id: str, *, lock: bool = False) -> dict | None:
        r = conn.execute(text(f"SELECT {CONN_COLS}, refresh_token_ref, access_token_ref FROM youtube_connections"
                              " WHERE tenant_id=:t AND account_id=:a AND status <> 'revoked'"
                              + (" FOR UPDATE" if lock else "")), {"t": tenant, "a": account_id}).mappings().first()
        return dict(r) if r else None

    def _no_simulation_in_production(self) -> None:
        """Mission 44: on the production server a person must never see a simulated channel as connected."""
        if self.transport.synthetic and canonical_env(self.settings.env) == PRODUCTION:
            raise YouTubeError(409, "REAL_CONNECTION_OFF", "connecting a YouTube channel is switched off on this server:"
                               " the connection to Google is not open yet, and nothing is simulated in production")

    def _own_kind(self, c: dict[str, Any] | None) -> None:
        """A real grant is never handed to the stand-in for Google, and a stand-in's grant never to Google."""
        if c is not None and c["synthetic"] != self.transport.synthetic:
            raise YouTubeError(409, "CONNECTION_OF_ANOTHER_KIND", "this channel was connected to the stand-in for Google; connect"
                               " it again" if c["synthetic"] else "this channel is really connected, but connections to Google"
                               " are switched off on this server")

    # ---- 1. start -------------------------------------------------------------------------------------------
    def start(self, p: Principal, account_id: str, *, redirect_uri: str | None,
              scopes: list[str] | None = None) -> dict[str, Any]:
        self._no_simulation_in_production()
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            acct = self._account(conn, tenant, account_id, p)
            now = self._live_conn(conn, tenant, account_id)
            closed = switches.closed(conn, tenant, "youtube")
        self._manager(p, acct)
        if closed:
            raise YouTubeError(403, CLOSED_CODE, closed)
        if self.transport.synthetic:
            self._own_kind(now)  # the stand-in never replaces a real connection
        if acct["status"] in ("disabled", "archived", "suspended"):
            raise YouTubeError(409, "ACCOUNT_NOT_CONNECTABLE", f"account is {acct['status']}")
        allow = self.redirect_allowlist()
        uri = redirect_uri or (allow[0] if allow else None)
        if not uri:
            raise YouTubeError(409, "REDIRECT_URI_NOT_CONFIGURED", "configure GOOGLE_REDIRECT_URI first")
        try:
            prepared.validate_redirect_uri(uri)
        except prepared.OAuthError as e:
            raise YouTubeError(422, e.code, e.message) from None
        if uri not in allow:
            raise YouTubeError(422, "REDIRECT_URI_NOT_ALLOWLISTED", "redirect URI is not in the configured allowlist")
        try:
            sc = prepared.validate_scopes(list(scopes or DEFAULT_SCOPES))
        except prepared.OAuthError as e:
            raise YouTubeError(422, e.code, e.message) from None
        if not REQUIRED_SCOPES <= set(sc):
            raise YouTubeError(422, "SCOPES_INSUFFICIENT", "publishing needs youtube.upload and youtube.readonly",
                               {"required": sorted(REQUIRED_SCOPES)})
        client_id = self.api().client_id
        if not client_id:
            raise YouTubeError(409, "GOOGLE_CLIENT_ID_ABSENT", "GOOGLE_CLIENT_ID is not configured (NOT READY)")
        if not self.transport.synthetic and not self.config.present("GOOGLE_CLIENT_SECRET"):
            raise YouTubeError(409, "GOOGLE_CLIENT_SECRET_ABSENT", "GOOGLE_CLIENT_SECRET is not configured (NOT READY)")
        self.vault()  # refuse early when tokens could not be stored
        pk, state = prepared.pkce_pair(), prepared.new_state()
        sid = uuid.uuid4()
        expires = self.clock() + timedelta(seconds=prepared.STATE_TTL_SECONDS)
        with self.db.scoped(tenant, acct["brand_id"]) as conn:
            purpose = "reconnect" if self._live_conn(conn, tenant, account_id) else "connect"
            conn.execute(text(
                "INSERT INTO youtube_oauth_sessions (session_id, tenant_id, brand_id, account_id, purpose,"
                " state_sha256, code_verifier, code_challenge, redirect_uri, scopes, created_by, expires_at)"
                " VALUES (:i, :t, :b, :a, :pu, :sh, :v, :ch, :ru, :sc, :u, :e)"),
                {"i": sid, "t": tenant, "b": acct["brand_id"], "a": account_id, "pu": purpose,
                 "sh": prepared.state_hash(state), "v": pk.verifier, "ch": pk.challenge, "ru": uri, "sc": sc,
                 "u": p.actor_id, "e": expires})
            self._audit(conn, tenant, acct["brand_id"], p.actor_id, "youtube.oauth.started", account_id,
                        {"session_id": str(sid), "purpose": purpose, "scopes": sc, "redirect_uri": uri})
        q = urlencode({"client_id": client_id, "response_type": "code", "redirect_uri": uri, "scope": " ".join(sc),
                       "state": state, "code_challenge": pk.challenge, "code_challenge_method": "S256",
                       "access_type": "offline", "include_granted_scopes": "false", "prompt": "consent"})
        return {"session_id": str(sid), "account_id": account_id, "purpose": purpose, "state": state,
                "code_challenge": pk.challenge, "code_challenge_method": "S256", "scopes": sc, "redirect_uri": uri,
                "expires_at": format_utc(expires), "authorization_url": f"{prepared.AUTH_ENDPOINT}?{q}",
                "transport": self.transport.name, "synthetic": self.transport.synthetic}

    def mock_consent(self, p: Principal, state: str) -> dict[str, Any]:
        """Sandbox only (mock transport): simulate the Google consent screen for a started session."""
        self._no_simulation_in_production()
        if not self.transport.synthetic or not hasattr(self.transport, "authorize"):
            raise YouTubeError(409, "MOCK_CONSENT_UNAVAILABLE", "consent simulation exists only with the mock transport")
        with self.db.scoped(p.scope.tenant_id) as conn:
            r = conn.execute(text("SELECT code_challenge, scopes, account_id, created_by FROM youtube_oauth_sessions"
                                  " WHERE state_sha256=:h AND consumed_at IS NULL"),
                             {"h": prepared.state_hash(state)}).first()
        if r is None or r[3] != p.actor_id:
            raise YouTubeError(400, "OAUTH_STATE_INVALID", "unknown or used OAuth state")
        code = self.transport.authorize(code_challenge=r[0], scopes=list(r[1]), seed=f"{p.scope.tenant_id}:{r[2]}")
        return {"code": code, "state": state, "synthetic": True}

    # ---- 2. callback ----------------------------------------------------------------------------------------
    def _consume(self, p: Principal, state: str, redirect_uri: str | None, code: str | None,
                 error: str | None) -> dict[str, Any]:
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            row = conn.execute(text(
                "SELECT session_id, brand_id, account_id, purpose, code_verifier, redirect_uri, scopes, created_by,"
                " expires_at, consumed_at FROM youtube_oauth_sessions WHERE state_sha256=:h FOR UPDATE"),
                {"h": prepared.state_hash(state)}).mappings().first()
            if row is None or p.scope.brand_id not in (None, row["brand_id"]):
                raise YouTubeError(400, "OAUTH_STATE_INVALID", "unknown OAuth state")
            if row["consumed_at"] is not None:
                raise YouTubeError(409, "OAUTH_STATE_REPLAYED", "OAuth state already used (single use)")
            if not property_in_scope(p, conn.execute(text("SELECT property_id FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                                                     {"t": tenant, "a": row["account_id"]}).scalar()):  # it may have moved since the start
                raise YouTubeError(403, "SCOPE_DENIED", NOT_YOUR_PROPERTY)
            if row["created_by"] != p.actor_id:
                outcome = "ACTOR_MISMATCH"
            elif row["expires_at"] <= self.clock():
                outcome = "EXPIRED"
            elif error is not None or not code:
                outcome = "DENIED_BY_USER"
            elif redirect_uri is not None and redirect_uri != row["redirect_uri"]:
                outcome = "REDIRECT_MISMATCH"
            else:
                outcome = "EXCHANGE_FAILED"  # provisional until the exchange and checks succeed
            conn.execute(text("UPDATE youtube_oauth_sessions SET consumed_at=now(), outcome=:o, code_verifier=NULL"
                              " WHERE session_id=:i"), {"o": outcome, "i": row["session_id"]})
            self._audit(conn, tenant, row["brand_id"], p.actor_id, "youtube.oauth.callback", row["account_id"],
                        {"session_id": str(row["session_id"]), "outcome": outcome},
                        ok=outcome == "EXCHANGE_FAILED")
        errors = {"ACTOR_MISMATCH": (403, "OAUTH_ACTOR_MISMATCH", "the OAuth flow was started by another user"),
                  "EXPIRED": (400, "OAUTH_STATE_EXPIRED", "OAuth state expired"),
                  "DENIED_BY_USER": (400, "OAUTH_DENIED", "authorization was not granted"),
                  "REDIRECT_MISMATCH": (400, "REDIRECT_URI_MISMATCH", "redirect URI differs from the started flow")}
        if outcome in errors:
            raise YouTubeError(*errors[outcome])
        return dict(row)

    def _finish_session(self, tenant: str, brand: str, sid: Any, outcome: str, actor: str, account_id: str,
                        detail: dict[str, Any]) -> None:
        with self.db.scoped(tenant, brand) as conn:
            conn.execute(text("UPDATE youtube_oauth_sessions SET outcome=:o WHERE session_id=:i"),
                         {"o": outcome, "i": sid})
            self._audit(conn, tenant, brand, actor, "youtube.oauth.outcome", account_id,
                        {"session_id": str(sid), "outcome": outcome, **detail}, ok=outcome == "CONNECTED")

    def _abandon(self, api: GoogleApi, tokens: Any) -> None:
        for t in (tokens.refresh_token, tokens.access_token):  # do not keep a grant we refuse to use
            if t:
                try:
                    api.revoke(t)
                    return
                except GoogleApiError:
                    continue

    def callback(self, p: Principal, *, state: str, code: str | None, error: str | None,
                 redirect_uri: str | None = None) -> dict[str, Any]:
        row = self._consume(p, state, redirect_uri, code, error)
        tenant, brand, account_id, sid = p.scope.tenant_id, row["brand_id"], row["account_id"], row["session_id"]

        def fail(outcome: str, status: int, err: str, msg: str, details: dict | None = None):
            self._finish_session(tenant, brand, sid, outcome, p.actor_id, account_id, {"code": err})
            return YouTubeError(status, err, msg, details)

        with self.db.scoped(tenant, brand) as conn:
            closed = switches.closed(conn, tenant, "youtube")
        if closed:  # it was closed while the person was at Google: the answer is not even exchanged for a key
            raise fail("EXCHANGE_FAILED", 403, CLOSED_CODE, closed)

        vault = self.vault()
        api = self.api()
        try:
            tokens = api.exchange_code(code=code or "", verifier=row["code_verifier"], redirect_uri=row["redirect_uri"])
        except GoogleApiError as e:
            outcome = "TRANSPORT_DISABLED" if e.code == "TRANSPORT_DISABLED" else "EXCHANGE_FAILED"
            raise fail(outcome, 409 if e.code == "TRANSPORT_DISABLED" else 502, f"OAUTH_{e.code}",
                       "token exchange failed; nothing stored") from None
        granted = set(tokens.scopes)
        if not REQUIRED_SCOPES <= granted:
            self._abandon(api, tokens)
            raise fail("SCOPES_INSUFFICIENT", 422, "SCOPES_INSUFFICIENT",
                       "the grant lacks a scope publishing needs; reconnect and grant every requested scope",
                       {"missing": sorted(REQUIRED_SCOPES - granted)})
        broad = sorted(s for s in granted if s in prepared.REFUSED_SCOPES or (s.startswith(U) and s not in
                                                                                 prepared.SCOPE_PURPOSE))
        if broad:
            self._abandon(api, tokens)
            raise fail("SCOPES_EXCESSIVE", 422, "SCOPES_EXCESSIVE", "the grant carries scopes broader than any planned "
                       "use (least privilege); refused", {"refused": broad})
        if not tokens.refresh_token:
            self._abandon(api, tokens)
            raise fail("EXCHANGE_FAILED", 502, "REFRESH_TOKEN_MISSING", "Google returned no refresh token")
        try:
            channels = api.my_channels(tokens.access_token)
        except GoogleApiError as e:
            self._abandon(api, tokens)
            raise fail("CHANNEL_NOT_FOUND", 502, f"CHANNEL_DISCOVERY_{e.code}", "channel discovery failed") from None
        if len(channels) != 1 or not channels[0].get("id"):
            self._abandon(api, tokens)
            raise fail("CHANNEL_NOT_FOUND", 422, "CHANNEL_NOT_FOUND",
                       "the authorized Google account has no YouTube channel (or more than one was returned)")
        ch = channels[0]
        now = self.clock()
        cid = uuid.uuid4()
        try:
            with self.db.scoped(tenant, brand) as conn:
                acct = self._account(conn, tenant, account_id)
                cur = self._live_conn(conn, tenant, account_id, lock=True)
                if self.transport.synthetic:
                    self._own_kind(cur)
                elif cur and cur["synthetic"]:  # the stand-in's connection proves nothing about the real channel
                    self._end(conn, vault, {**cur, "tenant_id": tenant}, p.actor_id, "REPLACED_BY_REAL_CONNECTION")
                    cur = None
                expected = cur["youtube_channel_id"] if cur else (
                    acct["handle"] if str(acct["handle"]).startswith("UC") and len(acct["handle"]) == 24 else None)
                if expected and expected != ch["id"]:
                    raise _Mismatch()
                rt_ref = make_ref(tenant, "refresh_token", str(cur["connection_id"] if cur else cid))
                at_ref = make_ref(tenant, "access_token", str(cur["connection_id"] if cur else cid))
                vault.put(conn, tenant_id=tenant, brand_id=brand, ref=rt_ref, kind="refresh_token",
                          secret=tokens.refresh_token)
                exp = now + timedelta(seconds=max(0, tokens.expires_in))
                vault.put(conn, tenant_id=tenant, brand_id=brand, ref=at_ref, kind="access_token",
                          secret=tokens.access_token, expires_at=exp)
                if cur:
                    cid = cur["connection_id"]
                    conn.execute(text(
                        "UPDATE youtube_connections SET status='connected', granted_scopes=:sc, channel_title=:ti,"
                        " refresh_token_ref=:rt, access_token_ref=:at, access_expires_at=:e, last_refresh_at=now(),"
                        " last_health_code='RECONNECTED', version=version+1, updated_at=now() WHERE connection_id=:i"),
                        {"sc": sorted(granted), "ti": (ch.get("title") or "")[:200] or None, "rt": rt_ref,
                         "at": at_ref, "e": exp, "i": cid})
                else:
                    with conn.begin_nested():
                        conn.execute(text(
                            "INSERT INTO youtube_connections (connection_id, tenant_id, brand_id, account_id,"
                            " youtube_channel_id, channel_title, status, granted_scopes, refresh_token_ref,"
                            " access_token_ref, access_expires_at, synthetic, transport, connected_by,"
                            " last_refresh_at, last_health_code) VALUES (:i, :t, :b, :a, :ch, :ti, 'connected', :sc,"
                            " :rt, :at, :e, :syn, :tr, :u, now(), 'CONNECTED')"),
                            {"i": cid, "t": tenant, "b": brand, "a": account_id, "ch": ch["id"],
                             "ti": (ch.get("title") or "")[:200] or None, "sc": sorted(granted), "rt": rt_ref,
                             "at": at_ref, "e": exp, "syn": self.transport.synthetic,
                             "tr": "mock" if self.transport.synthetic else "real", "u": p.actor_id})
                # the account now carries the vault reference. A real grant is an authorization, never a permission to publish.
                conn.execute(text(
                    "UPDATE social_accounts SET credential_ref=:r, authorization_state=:au, status=CASE WHEN status IN"
                    " ('draft','pending_authorization') AND :syn THEN 'connected_synthetic' ELSE status END,"
                    " version=version+1, updated_at=now() WHERE tenant_id=:t AND account_id=:a"),
                    {"r": rt_ref, "au": "authorized_synthetic" if self.transport.synthetic else "authorized",
                     "syn": self.transport.synthetic, "t": tenant, "a": account_id})
                conn.execute(text("UPDATE youtube_oauth_sessions SET outcome='CONNECTED' WHERE session_id=:i"),
                             {"i": sid})
                self._audit(conn, tenant, brand, p.actor_id, "youtube.connection.connected", account_id,
                            {"connection_id": str(cid), "channel_id": ch["id"], "scopes": sorted(granted),
                             "purpose": row["purpose"], "synthetic": self.transport.synthetic})
                # Mission 39 lane J: schedules paused by a revocation of THIS channel resume once every guard clears
                from brain_nexus.core.schedule_resume import resume_cleared

                resumed = resume_cleared(
                    conn, tenant, actor=p.actor_id, account_id=account_id,
                    audit_fn=lambda c, b, ev, ref, d: self._audit(c, tenant, b, p.actor_id, ev, ref, d))
                out = conn.execute(text(f"SELECT {CONN_COLS} FROM youtube_connections WHERE connection_id=:i"),
                                   {"i": cid}).mappings().one()
        except _Mismatch:
            self._abandon(api, tokens)
            raise fail("CHANNEL_MISMATCH", 409, "CHANNEL_MISMATCH",
                       "the authorized channel is not the channel this account is bound to") from None
        except IntegrityError:
            self._abandon(api, tokens)
            raise fail("CHANNEL_ALREADY_CONNECTED", 409, "CHANNEL_ALREADY_CONNECTED",
                       "this YouTube channel is already connected (one publisher per physical account)") from None
        if resumed:
            try:
                from brain_nexus.core.schedule_sync import sync_after_cascade

                sync_after_cascade(self.db, self.settings, tenant, resumed)
            except Exception:  # noqa: BLE001 - best effort after commit; reconcile repairs drift
                pass
        return conn_view(out)

    # ---- 3. tokens / health -----------------------------------------------------------------------------
    def access_token(self, tenant: str, account_id: str, *, force_refresh: bool = False) -> tuple[str, dict]:
        """A valid access token for the account's connection (in-process use only; never returned by an API)."""
        vault = self.vault()
        with self.db.scoped(tenant) as conn:
            c = self._live_conn(conn, tenant, account_id)
            if c is None:
                raise YouTubeError(409, "ACCOUNT_NOT_CONNECTED", "no YouTube connection for this account")
            self._own_kind(c)
            if c["status"] != "connected":
                raise YouTubeError(409, "ACCOUNT_NEEDS_REAUTH", "the YouTube authorization must be renewed (reconnect)")
            if not force_refresh and c["access_expires_at"] and c["access_expires_at"] - REFRESH_SKEW > self.clock():
                try:
                    tok, _ = vault.get(conn, tenant_id=tenant, ref=c["access_token_ref"])
                    return tok, c
                except VaultError:
                    pass
            try:
                rt, _ = vault.get(conn, tenant_id=tenant, ref=c["refresh_token_ref"])
            except VaultError as e:
                raise YouTubeError(409, e.code, e.message) from None
        try:
            ts = self.api().refresh(rt)
        except GoogleApiError as e:
            if e.code in ("INVALID_GRANT", "INVALID_CLIENT"):
                self._mark(tenant, c, "needs_reauth", f"REFRESH_{e.code}")
                raise YouTubeError(409, "ACCOUNT_NEEDS_REAUTH", "Google refused the refresh token (revoked or "
                                   "expired): reconnect the channel") from None
            if e.code != "TRANSPORT_DISABLED":  # our own switch is no fault of the connection
                self._mark(tenant, c, "connected", f"REFRESH_{e.code}")  # the watch names it until a renewal works
            raise YouTubeError(502, f"REFRESH_{e.code}", "token refresh failed") from None
        if not REQUIRED_SCOPES <= set(ts.scopes):
            self._mark(tenant, c, "needs_reauth", "SCOPES_REDUCED")
            raise YouTubeError(409, "ACCOUNT_NEEDS_REAUTH", "granted scopes no longer cover publishing")
        exp = self.clock() + timedelta(seconds=max(0, ts.expires_in))
        with self.db.scoped(tenant, c["brand_id"]) as conn:
            vault.put(conn, tenant_id=tenant, brand_id=c["brand_id"], ref=c["access_token_ref"], kind="access_token",
                      secret=ts.access_token, expires_at=exp)
            if ts.refresh_token:  # rotation
                vault.put(conn, tenant_id=tenant, brand_id=c["brand_id"], ref=c["refresh_token_ref"],
                          kind="refresh_token", secret=ts.refresh_token)
            conn.execute(text("UPDATE youtube_connections SET access_expires_at=:e, last_refresh_at=now(),"
                              " granted_scopes=:sc, last_health_code='REFRESHED', version=version+1, updated_at=now()"
                              " WHERE connection_id=:i"), {"e": exp, "sc": sorted(ts.scopes), "i": c["connection_id"]})
            self._audit(conn, tenant, c["brand_id"], "system:youtube-token", "youtube.token.refreshed", account_id,
                        {"connection_id": str(c["connection_id"])})
        return ts.access_token, {**c, "access_expires_at": exp}

    def _mark(self, tenant: str, c: dict, status: str, code: str) -> None:
        with self.db.scoped(tenant, c["brand_id"]) as conn:
            conn.execute(text("UPDATE youtube_connections SET status=:s, last_health_code=:c, version=version+1,"
                              " updated_at=now() WHERE connection_id=:i AND status <> 'revoked'"
                              " AND (:s <> 'connected' OR status = 'connected')"),  # a lost permission stays lost
                         {"s": status, "c": code, "i": c["connection_id"]})
            self._audit(conn, tenant, c["brand_id"], "system:youtube-token", "youtube.connection.unhealthy",
                        c["account_id"], {"connection_id": str(c["connection_id"]), "code": code}, ok=False)

    def connection(self, tenant: str, account_id: str) -> dict[str, Any] | None:
        with self.db.scoped(tenant) as conn:
            r = conn.execute(text(f"SELECT {CONN_COLS} FROM youtube_connections WHERE tenant_id=:t AND account_id=:a"
                                  " ORDER BY connected_at DESC LIMIT 1"), {"t": tenant, "a": account_id}
                             ).mappings().first()
        return conn_view(r) if r else None

    def health(self, p: Principal, account_id: str) -> dict[str, Any]:
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            acct = self._account(conn, tenant, account_id, p)
            killed = conn.execute(text(
                "SELECT 1 FROM kill_switches WHERE enabled=false AND ((level='global' AND key='*') OR"
                " (level='tenant' AND key=:t) OR (level='brand' AND key=:b) OR (level='platform' AND key='youtube'))"),
                {"t": tenant, "b": acct["brand_id"]}).first()
            tk = conn.execute(text("SELECT active FROM brand_takeovers WHERE tenant_id=:t AND brand_id=:b"),
                              {"t": tenant, "b": acct["brand_id"]}).scalar()
            closed = switches.closed(conn, tenant, "youtube")
        c = self.connection(tenant, account_id)
        blockers: list[dict[str, str]] = []
        if c is None:
            blockers.append({"code": "NOT_CONNECTED", "detail": "start the YouTube OAuth connection"})
        elif c["status"] == "revoked":
            blockers.append({"code": "REVOKED", "detail": "authorization revoked: reconnect to publish again"})
        elif c["status"] == "needs_reauth":
            blockers.append({"code": "NEEDS_REAUTH", "detail": c.get("last_health_code") or "reconnect required"})
        if c and c["status"] == "connected" and ANALYTICS_SCOPE not in c["granted_scopes"]:
            blockers.append({"code": "ANALYTICS_SCOPE_NOT_GRANTED", "detail": "analytics ingestion unavailable"})
        if acct["status"] in ("suspended", "disabled", "archived"):
            blockers.append({"code": f"ACCOUNT_{acct['status'].upper()}", "detail": "account is not eligible"})
        if closed:
            blockers.append({"code": CLOSED_CODE, "detail": closed})
        if killed:
            blockers.append({"code": "KILL_SWITCH", "detail": "a kill switch stops YouTube/tenant publishing"})
        if tk:
            blockers.append({"code": "TAKEOVER_ACTIVE", "detail": "a human manual takeover holds automation"})
        if acct["property_id"] is None:
            blockers.append({"code": "PROPERTY_REQUIRED", "detail": "bind the account to a property"})
        uploads = self.transport.name == "publishing"  # Mission 47: what an upload still needs is told by ``publishing.live_upload``
        blockers.append({"code": "RELEASE_NEEDED", "detail": "every upload needs a named GO or a standing permission"} if uploads else
                        {"code": "LIVE_PUBLISHING_OFF", "detail": "T19 -> T47 -> T50 named human GO -> T51"})
        healthy = c is not None and c["status"] == "connected"
        sandbox_ok = healthy and not any(b["code"] in ("KILL_SWITCH", CLOSED_CODE, "TAKEOVER_ACTIVE", "PROPERTY_REQUIRED") or
                                         b["code"].startswith("ACCOUNT_") for b in blockers)
        return {"account_id": account_id, "brand_id": acct["brand_id"], "account_status": acct["status"],
                "connection": c, "healthy": healthy,
                "readiness": ("CONNECTED_RELEASE_NEEDED" if uploads else "CONNECTED_PUBLISHING_OFF") if healthy and not c["synthetic"] else
                "SANDBOX_PUBLISH_READY" if sandbox_ok else ("UNHEALTHY" if c else "NOT_CONNECTED"),
                "live_enabled": False, "blockers": blockers, "config": self.config.readiness()["status"],
                "transport": self.transport.name}

    def list(self, p: Principal, brand_id: str | None) -> list[dict[str, Any]]:
        tenant = p.scope.tenant_id
        b = p.scope.brand_id or brand_id
        q = f"SELECT {CONN_COLS} FROM youtube_connections WHERE tenant_id=:t"
        if b:
            q += " AND brand_id=:b"
        with self.db.scoped(tenant, b) as conn:
            return [conn_view(r) for r in conn.execute(text(q + " ORDER BY connected_at DESC LIMIT 500"),
                                                       {"t": tenant, "b": b}).mappings()
                    if account_in_scope(p, r["account_id"])]  # Mission 39 lane J

    # ---- 4. revoke ------------------------------------------------------------------------------------------
    @staticmethod
    def _end(conn: Connection, vault: TokenVault, c: dict[str, Any], actor: str, code: str) -> None:
        for ref in (c["refresh_token_ref"], c["access_token_ref"]):
            vault.destroy(conn, tenant_id=c["tenant_id"], ref=ref)
        conn.execute(text(
            "UPDATE youtube_connections SET status='revoked', refresh_token_ref=NULL, access_token_ref=NULL,"
            " access_expires_at=NULL, revoked_by=:u, revoked_at=now(), last_health_code=:c, version=version+1,"
            " updated_at=now() WHERE connection_id=:i"), {"u": actor, "c": code, "i": c["connection_id"]})

    def revoke(self, p: Principal, account_id: str, reason: str) -> dict[str, Any]:
        tenant = p.scope.tenant_id
        acct = self.managed(p, account_id)
        vault = self.vault()
        with self.db.scoped(tenant, acct["brand_id"]) as conn:
            c = self._live_conn(conn, tenant, account_id)
            if c is None:
                raise YouTubeError(404, "ACCOUNT_NOT_CONNECTED", "no YouTube connection to revoke")
            try:
                rt, _ = vault.get(conn, tenant_id=tenant, ref=c["refresh_token_ref"])
            except VaultError:
                rt = None
        remote = "NOT_ATTEMPTED"
        if rt and c["synthetic"] == self.transport.synthetic:  # else only the stored grant is destroyed, and the record says so
            try:
                remote = "REVOKED" if self.api().revoke(rt) else "REFUSED_BY_PROVIDER"
            except GoogleApiError as e:
                remote = f"FAILED_{e.code}"
        with self.db.scoped(tenant, acct["brand_id"]) as conn:
            c = self._live_conn(conn, tenant, account_id, lock=True)
            if c is None:
                raise YouTubeError(409, "CONCURRENT_UPDATE", "connection changed; reload")
            self._end(conn, vault, {**c, "tenant_id": tenant}, p.actor_id, f"REVOKED_{remote}"[:64])
            conn.execute(text("UPDATE social_accounts SET authorization_state='revoked', credential_ref=NULL,"
                              " version=version+1, updated_at=now() WHERE tenant_id=:t AND account_id=:a"),
                         {"t": tenant, "a": account_id})
            paused = [str(r[0]) for r in conn.execute(text(
                "UPDATE automation_schedules SET status='paused', status_reason=:cause, version=version+1,"
                " updated_at=now() WHERE tenant_id=:t AND account_id=:a AND status='active' RETURNING schedule_id"),
                {"t": tenant, "a": account_id, "cause": "CASCADE:YOUTUBE_REVOKED"}).all()]  # Mission 39 lane J
            self._audit(conn, tenant, acct["brand_id"], p.actor_id, "youtube.connection.revoked", account_id,
                        {"connection_id": str(c["connection_id"]), "provider_revocation": remote,
                         "reason": reason[:500], "paused_schedules": len(paused)})
            out = conn.execute(text(f"SELECT {CONN_COLS} FROM youtube_connections WHERE connection_id=:i"),
                               {"i": c["connection_id"]}).mappings().one()
        try:
            from brain_nexus.core.schedule_sync import sync_after_cascade

            sync_after_cascade(self.db, self.settings, tenant, paused)
        except Exception:  # noqa: BLE001 - schedule sync is best effort after commit (never blocks a revoke)
            pass
        return conn_view(out) | {"provider_revocation": remote, "paused_schedules": len(paused)}


class _Mismatch(Exception):
    pass


__all__ = ["YouTubeConnectionStore", "YouTubeError", "REQUIRED_SCOPES", "DEFAULT_SCOPES", "conn_view",
           "SANDBOX_MOCK_REDIRECT"]
