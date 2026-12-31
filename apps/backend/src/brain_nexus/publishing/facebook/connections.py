"""Connecting a Facebook Page (Mission 48, T07; PROPOSED). Migration 0137; the shared rules stand in ``platforms.channel_store``.

1. ``start``: the person goes to Facebook with a single-use state, to an address that is on the list of this installation.
2. ``callback``: the same person comes back. Meta says which app the token belongs to and what was granted; the Pages of the person are shown by name.
3. ``choose``: the person picks exactly one Page. Its own token goes into the vault only when Meta confirms that it belongs to exactly this Page and app and
   that the person may post there. The token of the person is kept encrypted between step 2 and 3 and counts here for ten minutes. It is destroyed with
   the choice, and when nobody chose, at the latest by the next check of the Guardian (``end_choices``).

Pages of people who have no role in the app at Meta need Meta's App Review and Business Verification first. Meta offers no request that tells the
application whether it was granted, so the page says it as what a person has to look up.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import format_utc
from brain_nexus.publishing.facebook.api import FacebookApi
from brain_nexus.publishing.platforms import oauth as prepared
from brain_nexus.publishing.platforms.channel_store import (
    NEEDS_REAUTH,
    OTHER_CHANNEL,
    RIGHT_MISSING,
    ChannelError,
    ChannelStore,
    Found,
    make_ref,
)
from brain_nexus.publishing.platforms.channel_transport import ChannelApiError
from brain_nexus.publishing.youtube.vault import TokenVault, VaultError

REQUIRED = ("pages_manage_posts", "pages_read_engagement", "pages_show_list")
INSIGHTS = "read_insights"
TASK = "CREATE_CONTENT"
CHOOSE_FOR = timedelta(minutes=10)
STAND_IN_APP = ("1000000000000001", "0" * 32)
STAND_IN_BACK = "http://127.0.0.1:3000/oauth/facebook"


def end_choices(conn: Connection, tenant: str, now: datetime, account_id: str | None = None) -> int:
    """The access of a person who signed in and chose no Page is destroyed. It needs no key, so the Guardian can do it too."""
    rows = conn.execute(text("SELECT session_id, user_token_ref FROM channel_oauth_sessions WHERE tenant_id=:t AND outcome='CHOOSE_PAGE' AND (account_id=:a OR"
                             " consumed_at < :old) FOR UPDATE"), {"t": tenant, "a": account_id, "old": now - CHOOSE_FOR}).all()
    for sid, ref in rows:
        TokenVault.destroy(conn, tenant_id=tenant, ref=ref)
        conn.execute(text("UPDATE channel_oauth_sessions SET outcome='NOT_CHOSEN', user_token_ref=NULL WHERE session_id=:i"), {"i": sid})
    return len(rows)


def _when(v: Any) -> datetime | None:
    """Meta writes 0 for a token that has no end."""
    return datetime.fromtimestamp(v, UTC) if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None


class FacebookStore(ChannelStore):
    platform, label, unit = "facebook", "Facebook", "Page"
    SAYS: ClassVar[dict[str, str]] = {**ChannelStore.SAYS, "KEY_REFUSED": "Facebook does not accept the access any more: the person who may post on the Page connects it again",
            "NEEDS_REAUTH": "the access to the Page ended: the person who may post on the Page connects it again",
            "RIGHT_MISSING": "the right to post on this Page is missing at Facebook: give it back there, then connect the Page again",
            "CHANNEL_MISMATCH": "the stored access belongs to another Page or another app: connect the right Page again",
            "POLICY_BLOCKED": "Facebook blocked posting for a breach of its rules: a person looks at the Page at Facebook, then connects it again"}
    AT_THE_PLATFORM = ("To end the access at Facebook as well, the person who connected the Page removes this app in the settings of their Facebook account."
                       " That also ends every other Page they connected here.")

    # ---- the app at Meta --------------------------------------------------------------------------------------
    def app(self) -> tuple[str, str] | None:
        if self.transport.synthetic:
            return STAND_IN_APP
        a, s = (self.config.get("META_APP_ID") or "").strip(), (self.config.get("META_APP_SECRET") or "").strip()
        return (a, s) if a and s else None

    def api(self) -> FacebookApi:
        if (a := self.app()) is None:
            raise ChannelError(409, "META_APP_MISSING", "the app at Meta is not set up on this installation: its App ID and App secret are missing")
        return FacebookApi(self.transport, *a)

    def redirects(self) -> tuple[str, ...]:
        return self.config.redirect_uris or ((STAND_IN_BACK,) if self.transport.synthetic else ())

    def held_because(self, c: dict[str, Any] | None) -> list[dict[str, str]]:
        """``HELD_OUTSIDE`` stops the route; the last entry names what only a person can look up at Meta."""
        out = []
        have = bool((self.config.get("META_APP_ID") or "").strip() and (self.config.get("META_APP_SECRET") or "").strip())
        if not have:
            out.append({"code": "META_APP_MISSING" if self.transport.synthetic else "HELD_OUTSIDE",
                        "detail": "an app at Meta is missing: a Super Admin enters its App ID and App secret under Keys"})
        if not self.redirects() or (self.transport.synthetic and not self.config.redirect_uris):
            out.append({"code": "RETURN_ADDRESS_MISSING", "detail": "the address to which Facebook sends people back is not set on this installation"})
        if c is None or c["synthetic"] or c["status"] != "connected":
            out.append({"code": "META_REVIEW_NEEDED", "detail": "Meta must have approved the app (App Review and Business Verification) before people without a role"
                                                                " in the app can connect their Pages. The application cannot read this from Meta: look it up in the App Dashboard"})
        return out

    # ---- 1. to Facebook ---------------------------------------------------------------------------------------
    def start(self, p: Principal, account_id: str, *, redirect_uri: str | None = None, with_figures: bool = False) -> dict[str, Any]:
        acct, now = self.to_connect(p, account_id)
        api, allow, tenant = self.api(), self.redirects(), p.scope.tenant_id
        uri = redirect_uri or (allow[0] if allow else None)
        if uri is None:
            raise ChannelError(409, "REDIRECT_URI_NOT_CONFIGURED", "the address to which Facebook sends people back is not set on this installation")
        if uri not in allow:
            raise ChannelError(422, "REDIRECT_URI_NOT_ALLOWLISTED", "this address is not on the list of this installation")
        try:
            prepared.validate_redirect_uri(uri)
        except prepared.OAuthError as e:
            raise ChannelError(422, e.code, e.message) from None
        scopes, state, sid = [*REQUIRED, *([INSIGHTS] if with_figures else [])], prepared.new_state(), uuid.uuid4()
        expires, purpose = self.clock() + timedelta(seconds=prepared.STATE_TTL_SECONDS), "reconnect" if now else "connect"
        with self.db.scoped(tenant, acct["brand_id"]) as conn:
            self._forget(conn, tenant, account_id)
            conn.execute(text("INSERT INTO channel_oauth_sessions (session_id, tenant_id, brand_id, account_id, platform, purpose, state_sha256, redirect_uri, scopes,"
                              " created_by, expires_at) VALUES (:i, :t, :b, :a, 'facebook', :pu, :h, :ru, :sc, :u, :e)"),
                         {"i": sid, "t": tenant, "b": acct["brand_id"], "a": account_id, "pu": purpose, "h": prepared.state_hash(state), "ru": uri, "sc": scopes,
                          "u": p.actor_id, "e": expires})
            self._audit(conn, tenant, acct["brand_id"], p.actor_id, "facebook.oauth.started", account_id, {"session_id": str(sid), "purpose": purpose, "scopes": scopes})
        return {"session_id": str(sid), "account_id": account_id, "purpose": purpose, "state": state, "scopes": scopes, "redirect_uri": uri,
                "expires_at": format_utc(expires), "authorization_url": api.dialog(redirect_uri=uri, state=state, scopes=scopes, again=now is not None),
                "transport": self.transport.name, "synthetic": self.transport.synthetic}

    def _forget(self, conn: Connection, tenant: str, account_id: str) -> None:
        """Tokens of people between sign-in and choice: those of this account, and every one whose ten minutes are over."""
        end_choices(conn, tenant, self.clock(), account_id)

    def stand_in_consent(self, p: Principal, state: str) -> dict[str, Any]:
        """Only with the stand-in: what a person does at Facebook."""
        if not self.transport.synthetic or not hasattr(self.transport, "authorize"):
            raise ChannelError(409, "MOCK_CONSENT_UNAVAILABLE", "this exists only with the stand-in for Facebook")
        with self.db.scoped(p.scope.tenant_id) as conn:
            r = conn.execute(text("SELECT scopes, account_id, created_by FROM channel_oauth_sessions WHERE state_sha256=:h AND consumed_at IS NULL"),
                             {"h": prepared.state_hash(state)}).first()
        if r is None or r[2] != p.actor_id:
            raise ChannelError(400, "OAUTH_STATE_INVALID", "unknown or used sign-in")
        return {"code": self.transport.authorize(list(r[0]), f"{p.scope.tenant_id}:{r[1]}"), "state": state, "synthetic": True}

    # ---- 2. back from Facebook --------------------------------------------------------------------------------
    def _consume(self, p: Principal, state: str, code: str | None, error: str | None) -> dict[str, Any]:
        tenant = p.scope.tenant_id
        with self.db.scoped(tenant) as conn:
            s = conn.execute(text("SELECT * FROM channel_oauth_sessions WHERE state_sha256=:h FOR UPDATE"), {"h": prepared.state_hash(state)}).mappings().first()
            if s is None or p.scope.brand_id not in (None, s["brand_id"]):
                raise ChannelError(400, "OAUTH_STATE_INVALID", "unknown sign-in: start again")
            if s["consumed_at"] is not None:
                raise ChannelError(409, "OAUTH_STATE_REPLAYED", "this sign-in was used already: start again")
            bad = (("ACTOR_MISMATCH", 403, "OAUTH_ACTOR_MISMATCH", "another person started this sign-in") if s["created_by"] != p.actor_id else
                   ("EXPIRED", 400, "OAUTH_STATE_EXPIRED", "the sign-in took too long: start again") if s["expires_at"] <= self.clock() else
                   ("DENIED_BY_USER", 400, "OAUTH_DENIED", "the access was not given at Facebook") if error is not None or not code else None)
            conn.execute(text("UPDATE channel_oauth_sessions SET consumed_at=:n, outcome=:o WHERE session_id=:i"),
                         {"n": self.clock(), "o": bad[0] if bad else "EXCHANGE_FAILED", "i": s["session_id"]})
            self._audit(conn, tenant, s["brand_id"], p.actor_id, "facebook.oauth.callback", s["account_id"],
                        {"session_id": str(s["session_id"]), "outcome": bad[0] if bad else "TAKEN"}, ok=bad is None)
        if bad:
            raise ChannelError(*bad[1:])
        return dict(s)

    def _end_session(self, s: dict[str, Any], tenant: str, outcome: str) -> None:
        with self.db.scoped(tenant, s["brand_id"]) as conn:
            self.vault().destroy(conn, tenant_id=tenant, ref=s.get("user_token_ref"))
            conn.execute(text("UPDATE channel_oauth_sessions SET outcome=:o, user_token_ref=NULL WHERE session_id=:i"), {"o": outcome, "i": s["session_id"]})

    def _revoked(self, conn: Connection, tenant: str, account_id: str) -> None:
        self._forget(conn, tenant, account_id)

    def _said(self, api: FacebookApi, token: str) -> dict[str, Any]:
        """What Meta says about a token, or the refusal: another app, over, or without a permission that posting needs."""
        d = api.debug(token)
        if str(d.get("app_id")) != api.app_id:
            raise ChannelError(409, OTHER_CHANNEL, "this access belongs to another app at Meta")
        if d.get("is_valid") is not True:
            raise ChannelError(409, NEEDS_REAUTH, "Meta says that this access does not count any more")
        if (lost := [x for x in REQUIRED if x not in (d.get("scopes") or [])]):
            raise ChannelError(409, RIGHT_MISSING, "these permissions were not given at Facebook: " + ", ".join(lost), {"missing": lost})
        return d

    @staticmethod
    def _trouble(e: ChannelApiError) -> ChannelError:
        if e.code == "OFF":
            return ChannelError(409, "CHANNEL_CHECK_OFF", str(e.said), again=True)
        if e.code in ("UNAUTHENTICATED", "REJECTED", "FORBIDDEN"):
            return ChannelError(409, "SIGN_IN_REFUSED", "Facebook did not accept this sign-in: start again")
        return ChannelError(502, f"CHANNEL_CHECK_{e.code}", "Facebook gave no usable answer. Nothing was connected; start again later", again=True, retry_after_s=e.retry_after_s)

    def callback(self, p: Principal, *, state: str, code: str | None = None, error: str | None = None) -> dict[str, Any]:
        s, tenant = self._consume(p, state, code, error), p.scope.tenant_id
        self.to_connect(p, s["account_id"])
        api = self.api()
        try:
            token = api.exchange(str(code), s["redirect_uri"])
            self._said(api, token)
            pages = api.pages(token)
        except ChannelApiError as e:
            raise self._trouble(e) from None
        except ChannelError as e:
            self._end_session(s, tenant, e.code.removeprefix("ACCOUNT_"))
            raise ChannelError(e.status, e.code.removeprefix("ACCOUNT_"), e.message, e.details) from None
        if not pages:
            self._end_session(s, tenant, "NO_PAGE")
            raise ChannelError(409, "NO_PAGE", "Facebook shows no Page of this person to the application. Give the app access to the Page during the sign-in")
        ref = make_ref(tenant, self.platform, "access-token", f"choice-{s['session_id']}")
        with self.db.scoped(tenant, s["brand_id"]) as conn:  # both or neither: no key stays that nothing names
            self.vault().put(conn, tenant_id=tenant, brand_id=s["brand_id"], ref=ref, kind="access_token", secret=token, expires_at=self.clock() + CHOOSE_FOR)
            conn.execute(text("UPDATE channel_oauth_sessions SET outcome='CHOOSE_PAGE', user_token_ref=:r WHERE session_id=:i"), {"r": ref, "i": s["session_id"]})
        return {"session_id": str(s["session_id"]), "account_id": s["account_id"], "choose_until": format_utc(self.clock() + CHOOSE_FOR), "synthetic": self.transport.synthetic,
                "pages": [{"page_id": str(x["id"]), "name": x.get("name"), "may_post": TASK in (x.get("tasks") or [])} for x in pages]}

    # ---- 3. exactly one Page ----------------------------------------------------------------------------------
    def _choice(self, p: Principal, session_id: str) -> dict[str, Any]:
        try:
            sid = uuid.UUID(session_id)
        except ValueError:
            raise ChannelError(404, "OAUTH_STATE_INVALID", "unknown sign-in: start again") from None
        with self.db.scoped(p.scope.tenant_id) as conn:
            s = conn.execute(text("SELECT * FROM channel_oauth_sessions WHERE tenant_id=:t AND session_id=:i"), {"t": p.scope.tenant_id, "i": sid}).mappings().first()
        if s is None or p.scope.brand_id not in (None, s["brand_id"]):
            raise ChannelError(404, "OAUTH_STATE_INVALID", "unknown sign-in: start again")
        if s["created_by"] != p.actor_id:
            raise ChannelError(403, "OAUTH_ACTOR_MISMATCH", "another person started this sign-in")
        if s["outcome"] != "CHOOSE_PAGE":
            raise ChannelError(409, "NOTHING_TO_CHOOSE", "this sign-in is over: start again")
        if s["consumed_at"] <= self.clock() - CHOOSE_FOR:
            self._end_session(dict(s), p.scope.tenant_id, "NOT_CHOSEN")
            raise ChannelError(409, "OAUTH_STATE_EXPIRED", "the choice took too long: start again")
        return dict(s)

    def choose(self, p: Principal, session_id: str, page_id: str) -> dict[str, Any]:
        s, tenant = self._choice(p, session_id), p.scope.tenant_id
        self.to_connect(p, s["account_id"])
        api = self.api()
        with self.db.scoped(tenant) as conn:
            try:
                token = self.vault().get(conn, tenant_id=tenant, ref=s["user_token_ref"])[0]
            except VaultError as e:
                raise ChannelError(409, "OAUTH_STATE_EXPIRED", "the stored access of this sign-in cannot be opened any more: start again") from e
        try:
            page = next((x for x in api.pages(token) if str(x["id"]) == page_id), None)
            if page is None:
                raise ChannelError(409, "CHANNEL_MISMATCH", "this Page is not among the Pages Facebook showed for this person")
            if TASK not in (page.get("tasks") or []) or not isinstance(page.get("access_token"), str):
                raise ChannelError(409, "RIGHT_MISSING", "this person may not make posts on this Page: somebody who runs the Page gives the right at Facebook")
            found = self._found(api, page["access_token"], page_id)
        except ChannelApiError as e:
            raise self._trouble(e) from None
        except ChannelError as e:
            raise ChannelError(e.status, e.code.removeprefix("ACCOUNT_"), e.message, e.details) from None
        out = self.bind(p, s["account_id"], page["access_token"], found, purpose=s["purpose"])
        self._end_session(s, tenant, "CONNECTED")
        return out

    def give_up(self, p: Principal, session_id: str) -> None:
        self._end_session(self._choice(p, session_id), p.scope.tenant_id, "NOT_CHOSEN")

    def expected(self, acct: dict[str, Any], cur: dict[str, Any] | None) -> str | None:
        handle = str(acct["handle"] or "")
        return cur["external_id"] if cur else handle if handle.isdigit() and 5 <= len(handle) <= 20 else None

    # ---- is it still ours -------------------------------------------------------------------------------------
    def _found(self, api: FacebookApi, token: str, page_id: str) -> Found:
        d = self._said(api, token)
        if str(d.get("profile_id")) != page_id:
            raise ChannelError(409, OTHER_CHANNEL, "this access belongs to another Page")
        me = api.me(token)
        if str(me.get("id")) != page_id:
            raise ChannelError(409, OTHER_CHANNEL, "Facebook answers for another Page than the one of this account")
        return Found(page_id, me.get("name"), None, str(d.get("user_id") or "0"), None, tuple(sorted(str(x) for x in d.get("scopes") or [])[:40]),
                     _when(d.get("expires_at")), _when(d.get("data_access_expires_at")))

    def look(self, token: str, c: dict[str, Any]) -> Found:
        return self._found(self.api(), token, c["external_id"])


__all__ = ["INSIGHTS", "REQUIRED", "TASK", "FacebookStore", "end_choices"]
