"""The account of a person at the sign-in service, kept in step with what the application says about them (Mission 47, PROPOSED ADR-0086;
beyond RC4; sandbox, pre-T00). No table of its own: the application's records say what somebody may do, the sign-in service is asked
what is there, and ``align`` makes the second follow the first. So every step can be repeated.

What the service account can do is limited three times: at Keycloak (people of this realm; no realm settings, clients or keys), at the proxy
(only the addresses used here, ``infra/deploy/proxy/auth.caddy.example``) and here:

* the group of the platform administrators is never given or taken, and an account in it is never changed. A further Super Admin
  keeps the request by one person and the confirmation by another (``core.platform_admins``);
* only groups that stand for exactly one role of ``BN_OIDC_ROLE_MAP`` / ``BN_OIDC_CLIENT_ROLE_MAP`` are given. Others stay as they are;
* no account is ever deleted: the application knows a person by it;
* groups count for the whole installation, so they follow everything the person still is, in every client. An account is switched off only
  when nothing is left. An account that is off but still has groups was switched off on the server: only the platform switches it on again;
* a password never comes in here. With an e-mail service the person gets a link. Without one, only a platform administrator, who says that
  the address was checked with the person, gets a password that works once; it is in that answer and nowhere else;
* an administrator of a client learns nothing about an address in another client, and cannot renew the sign-in of somebody who is there too.

Nothing is given in a program that an AI or test session started. Taking away always works.
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import PLATFORM_ADMIN_ROLE, ClientError, ClientStore, claim, is_platform_admin, operator_tenant
from brain_nexus.core.human_session import is_agent_session

log = logging.getLogger("brain_nexus.sign_in_accounts")

URL_ENV, SECRET_ENV, CLIENT_ENV, MAIL_ENV = ("BN_IDP_PEOPLE_URL", "BN_IDP_PEOPLE_SECRET", "BN_IDP_PEOPLE_CLIENT_ID", "BN_IDP_SMTP_HOST")
LINK_S = 86400
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
_ID = re.compile(r"^[0-9a-fA-F-]{8,64}$")
VIEWER = "client_viewer"

DOWN = "The sign-in service does not answer."
NOT_POSSIBLE = "This e-mail address cannot get this role. Use another address of the person, or ask the platform team."


class ProviderError(Exception):
    """The sign-in service did not do it. ``str`` is for people; no answer of the service is ever repeated."""


@dataclass(frozen=True)
class AccountsConfig:
    url: str
    realm: str
    issuer: str
    client_id: str
    secret: str = field(repr=False)
    mail: bool
    groups: Mapping[str, str]  # role -> its group
    admin_groups: frozenset[str]
    privileged: frozenset[str]

    @classmethod
    def from_sources(cls, src: Any, authenticator: Any) -> AccountsConfig | None:
        from brain_nexus.config.environment import ConfigError

        url = (src.get(URL_ENV) or "").strip().rstrip("/")
        if not url:
            return None
        secret = (src.get(SECRET_ENV) or "").strip()
        if authenticator is None or not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?", url) or len(secret) < 32:
            raise ConfigError(f"{URL_ENV} needs an address without a path, {SECRET_ENV} (32 or more characters) and a configured sign-in")
        c = authenticator.config
        realm = re.search(r"/realms/([A-Za-z0-9_-]+)$", c.issuer)
        if realm is None:
            raise ConfigError(f"{URL_ENV} is for a Keycloak realm: BN_OIDC_ISSUER must end with /realms/<name>")
        both = [*c.role_mapping.internal.items(), *c.role_mapping.client.items()]
        return cls(url=url, realm=realm[1], issuer=c.issuer, client_id=src.get(CLIENT_ENV) or "brain-nexus-people", secret=secret,
                   mail=bool((src.get(MAIL_ENV) or "").strip()),
                   groups={next(iter(r)): g for g, r in both if len(set(r)) == 1 and PLATFORM_ADMIN_ROLE not in r},
                   admin_groups=frozenset(g for g, r in both if PLATFORM_ADMIN_ROLE in r), privileged=frozenset(c.mfa.privileged_roles))


@dataclass
class Account:
    id: str
    email: str
    raw: dict[str, Any] = field(repr=False)
    groups: frozenset[str]
    factors: dict[str, list[str]]  # kind of credential -> its ids

    @property
    def enabled(self) -> bool:
        return self.raw.get("enabled") is True

    @property
    def todo(self) -> set[str]:
        return set(self.raw.get("requiredActions") or [])

    @property
    def waiting(self) -> bool:
        """The person has not chosen a password yet."""
        return "password" not in self.factors or "UPDATE_PASSWORD" in self.todo


class Provider:
    """The few addresses of Keycloak's administration that are used here. ``transport``: tests."""

    def __init__(self, cfg: AccountsConfig, transport: Any = None):
        self.cfg, self.transport = cfg, transport
        self._token: tuple[str, float] | None = None
        self._groups: dict[str, str] = {}

    def _send(self, method: str, path: str, *, ok: tuple[int, ...], **kw: Any) -> Any:
        import httpx

        try:
            with httpx.Client(transport=self.transport, timeout=httpx.Timeout(20.0, connect=5.0), follow_redirects=False, trust_env=False) as c:
                r = c.request(method, self.cfg.url + path, **kw)
        except httpx.HTTPError as e:
            log.warning("sign-in service: %s", type(e).__name__)
            raise ProviderError(DOWN) from None
        if r.status_code not in ok:
            log.warning("sign-in service: HTTP %s for %s", r.status_code, re.sub(r"[0-9a-f-]{36}", "*", path))
            raise ProviderError(DOWN if r.status_code >= 502 else "The sign-in service refused this step.")
        return r

    @staticmethod
    def _json(r: Any, kind: type) -> Any:
        try:
            v = r.json()
        except ValueError:
            v = None
        if not isinstance(v, kind):
            raise ProviderError("The sign-in service gave an answer that cannot be read.")
        return v

    def _bearer(self) -> str:
        if self._token is None or self._token[1] <= time.monotonic():
            r = self._send("POST", f"/realms/{self.cfg.realm}/protocol/openid-connect/token", ok=(200,),
                           data={"grant_type": "client_credentials"}, auth=(self.cfg.client_id, self.cfg.secret))
            b = self._json(r, dict)
            if not isinstance(b.get("access_token"), str):
                raise ProviderError("The sign-in service gave an answer that cannot be read.")
            self._token = (b["access_token"], time.monotonic() + max(0, int(b.get("expires_in") or 0) - 30))
        return self._token[0]

    def call(self, method: str, path: str, *, ok: tuple[int, ...] = (200, 201, 204), **kw: Any) -> Any:
        for again in (True, False):
            r = self._send(method, f"/admin/realms/{self.cfg.realm}{path}", ok=(*ok, 401), headers={"Authorization": f"Bearer {self._bearer()}"}, **kw)
            if r.status_code != 401:
                return r
            self._token = None  # the service was started anew
            if not again:
                raise ProviderError("The sign-in service does not accept the application. The operator repeats the start of the server.")

    # ---- reading ---------------------------------------------------------------------------------------------
    def account(self, user_id: str) -> Account | None:
        if not _ID.match(user_id):
            return None
        r = self.call("GET", f"/users/{user_id}", ok=(200, 404))
        if r.status_code == 404:
            return None
        raw, factors = self._json(r, dict), {}
        for c in self._json(self.call("GET", f"/users/{user_id}/credentials"), list):
            factors.setdefault(str(c.get("type")), []).append(str(c.get("id")))
        groups = frozenset(str(g.get("name")) for g in self._json(self.call("GET", f"/users/{user_id}/groups", params={"max": 100}), list))
        return Account(id=user_id, email=str(raw.get("email") or "").lower(), raw=raw, groups=groups, factors=factors)

    def find(self, email: str) -> Account | None:
        for u in self._json(self.call("GET", "/users", params={"email": email, "exact": "true", "max": 5}), list):
            if str(u.get("email") or "").lower() == email:
                return self.account(str(u.get("id")))
        return None

    def group_id(self, name: str) -> str:
        if name not in self._groups:
            self._groups = {str(g.get("name")): str(g.get("id")) for g in self._json(self.call("GET", "/groups", params={"max": 100}), list)}
        if not _ID.match(self._groups.get(name, "")):
            raise ProviderError("The sign-in service has no group for this role.")
        return self._groups[name]

    # ---- changing --------------------------------------------------------------------------------------------
    def create(self, email: str, *, verified: bool) -> Account:
        self.call("POST", "/users", ok=(201, 409), json={"username": email, "email": email, "enabled": True, "emailVerified": verified,
                                                         "requiredActions": ["UPDATE_PASSWORD"]})
        a = self.find(email)
        if a is None:
            raise ProviderError("The sign-in service did not make the account.")
        return a

    def save(self, a: Account, **change: Any) -> None:
        """The whole record goes back, as Keycloak's own tool does it: a part of it could empty the rest."""
        a.raw.update(change)
        self.call("PUT", f"/users/{a.id}", json={k: v for k, v in a.raw.items() if k not in ("access", "userProfileMetadata")})

    def join(self, a: Account, group: str) -> None:
        self.call("PUT", f"/users/{a.id}/groups/{self.group_id(group)}", json={})

    def leave(self, a: Account, group: str) -> None:
        self.call("DELETE", f"/users/{a.id}/groups/{self.group_id(group)}", ok=(204, 404))

    def sign_out(self, a: Account) -> None:
        self.call("POST", f"/users/{a.id}/logout", json={})

    def forget(self, a: Account, kind: str) -> int:
        ids = a.factors.pop(kind, [])
        for i in ids:
            self.call("DELETE", f"/users/{a.id}/credentials/{i}", ok=(204, 404))
        return len(ids)

    def send_link(self, a: Account, todo: list[str]) -> None:
        self.call("PUT", f"/users/{a.id}/execute-actions-email", params={"lifespan": LINK_S}, json=["VERIFY_EMAIL", *todo])

    def one_time_password(self, a: Account) -> str:
        pw = "".join(secrets.choice(LETTERS) for _ in range(20))
        self.call("PUT", f"/users/{a.id}/reset-password", json={"type": "password", "temporary": True, "value": pw})
        return pw


@dataclass(frozen=True)
class Needs:
    """What the application says about one person, over all its clients."""

    roles: frozenset[str]
    here: bool       # anything in the client this is about
    elsewhere: bool  # anything in another one
    platform: bool   # a platform administrator: their account is not touched


def _result(done: bool, words: str, password: str | None = None) -> dict[str, Any]:
    return {"done": done, "text": words, "one_time_password": password}


class SignInAccounts:
    def __init__(self, db: Any, settings: Any, cfg: AccountsConfig, provider: Provider | None = None, environ: Mapping[str, str] | None = None):
        self.db, self.settings, self.cfg = db, settings, cfg
        self.provider = provider or Provider(cfg)
        self.environ = os.environ if environ is None else environ

    # ---- rules -----------------------------------------------------------------------------------------------
    def may_give(self, p: Principal, *, address_checked: bool = True) -> None:
        """Before anything is given: a person, and somebody who can prove the address."""
        if is_agent_session(self.environ):
            raise ClientError(409, "AGENT_OR_CI_SESSION", "the program was started by an AI or test session, in which nobody gives access")
        if not self.cfg.mail:
            if not is_platform_admin(p):
                raise ClientError(409, "SIGN_IN_BY_PLATFORM", "this server has no e-mail service, so the platform administrator gives a person"
                                  " their sign-in")
            if not address_checked:
                raise ClientError(422, "ADDRESS_NOT_CHECKED", "this server has no e-mail service: check the address with the person and say so")

    def check_roles(self, roles: Any) -> None:
        if gone := sorted(set(roles) - set(self.cfg.groups)):
            raise ClientError(422, "ROLE_WITHOUT_SIGN_IN", "the sign-in service of this server has no group for a chosen role", {"roles": gone})

    def _fits(self, p: Principal, a: Account | None, needs: Needs, roles: frozenset[str]) -> str | None:
        """Why this address cannot get these roles. An administrator of a client is told only that it cannot."""
        why = None
        if needs.platform or (a is not None and a.groups & self.cfg.admin_groups):
            why = "This is the account of a platform administrator. It is not used for another role: use another address."
        elif VIEWER in (every := needs.roles | roles) and len(every) > 1:
            why = "Somebody who only looks at content cannot have another role with the same address. Use another address."
        elif a is not None and self._locked(a) and not is_platform_admin(p):
            why = "locked"
        return why if why is None or is_platform_admin(p) else NOT_POSSIBLE

    def _locked(self, a: Account) -> bool:
        return not a.enabled and bool(a.groups & set(self.cfg.groups.values()))

    # ---- what the application says ---------------------------------------------------------------------------
    def _needs(self, conn: Connection, tid: str, email: str | None, subject: str | None) -> Needs:
        op = operator_tenant()
        claim(conn, op, platform=True)
        tenants = [op, *conn.execute(text("SELECT * FROM platform_client_ids(:op)"), {"op": op}).scalars()]
        roles: set[str] = set()
        here = elsewhere = platform = False
        for t in tenants:
            claim(conn, t)
            found: set[str] = set()
            for r in conn.execute(text(
                    "SELECT m.roles, c.roles AS listed, c.status, s.status AS account FROM tenant_memberships m JOIN users u ON u.user_id ="
                    " m.user_id LEFT JOIN client_team_members c ON c.tenant_id = m.tenant_id AND c.actor_id = m.actor_id LEFT JOIN"
                    " tenant_account_status s ON s.tenant_id = m.tenant_id AND s.user_id = m.user_id WHERE m.tenant_id = :t AND m.active"
                    " AND u.issuer = :i AND u.subject = :s AND u.disabled_at IS NULL"),
                    {"t": t, "i": self.cfg.issuer, "s": subject or ""}).mappings():
                if r["account"] in ("suspended", "disabled") or r["status"] not in (None, "active"):
                    continue
                found |= set(r["roles"]) if r["listed"] is None else set(r["roles"]) & set(r["listed"])
            for r in conn.execute(text("SELECT roles FROM client_invitations WHERE tenant_id = :t AND email_normalized = :e AND status ="
                                       " 'pending' AND expires_at > now()"), {"t": t, "e": email or ""}).scalars():
                found |= set(r)
            platform |= PLATFORM_ADMIN_ROLE in found and t == op
            here |= bool(found) and t == tid
            elsewhere |= bool(found) and t != tid
            roles |= found
        claim(conn, tid)
        return Needs(frozenset(roles) - {PLATFORM_ADMIN_ROLE}, here, elsewhere, platform)

    def who(self, tid: str, actor_id: str) -> tuple[str | None, str | None]:
        """(subject at the sign-in service, invited e-mail address) of a member of ``tid``."""
        with self.db.scoped(tid) as conn:
            sub = conn.execute(text(
                "SELECT u.subject FROM tenant_memberships m JOIN users u ON u.user_id = m.user_id WHERE m.tenant_id = :t AND m.actor_id = :a"
                " AND u.issuer = :i ORDER BY m.active DESC, m.created_at DESC LIMIT 1"), {"t": tid, "a": actor_id, "i": self.cfg.issuer}).scalar()
            email = conn.execute(text(
                "SELECT email_normalized FROM client_invitations WHERE tenant_id = :t AND actor_id = :a AND email_normalized IS NOT NULL"
                " ORDER BY created_at DESC LIMIT 1"), {"t": tid, "a": actor_id}).scalar()
        return sub, email

    def _lookup(self, subject: str | None, email: str | None) -> Account | None:
        return self.provider.account(subject) if subject else self.provider.find(email) if email else None

    @staticmethod
    def _one_at_a_time(conn: Connection, key: str) -> None:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('sign-in-account:' || :k))"), {"k": key})

    def _log(self, conn: Connection, p: Principal, tid: str, actor_id: str, event: str, detail: dict[str, Any]) -> None:
        ClientStore(self.db, self.settings)._audit_both(conn, p, tid, f"identity.{event}", {"member": actor_id, **detail})

    # ---- making the account follow ---------------------------------------------------------------------------
    def _align(self, p: Principal, a: Account, needs: Needs) -> dict[str, Any]:
        """Switches off and ends the sessions there, takes away, then gives. Changes nothing that already fits. Stopped half-way, the same
        call finishes it: the groups go last, so what is left to take away is still seen."""
        managed = set(self.cfg.groups.values())
        want = {self.cfg.groups[r] for r in needs.roles if r in self.cfg.groups}
        drop, add = sorted(a.groups & managed - want), sorted(want - a.groups)
        if want and self._locked(a) and not is_platform_admin(p):
            raise ProviderError("This account was switched off on the server. Only the platform team switches it on again.")
        if VIEWER in needs.roles and len(needs.roles) > 1:
            raise ProviderError("Somebody who only looks at content cannot have another role with the same address.")
        off = not want and a.enabled
        if off:
            self.provider.save(a, enabled=False)
        if off or drop:
            self.provider.sign_out(a)
        for g in drop:
            self.provider.leave(a, g)
        for g in add:
            self.provider.join(a, g)
        change: dict[str, Any] = {}
        if want and not a.enabled:
            change["enabled"] = True
        if needs.roles & self.cfg.privileged and "otp" not in a.factors and "CONFIGURE_TOTP" not in a.todo:
            change["requiredActions"] = [*(a.raw.get("requiredActions") or []), "CONFIGURE_TOTP"]
        if change:
            self.provider.save(a, **change)
        a.groups = (a.groups - set(drop)) | set(add)
        return {"groups_given": add, "groups_taken": drop, "switched": "off" if off else "on" if change.get("enabled") else None}

    def _first_sign_in(self, a: Account, p: Principal) -> tuple[str, str | None]:
        """The link, or the password that works once, for somebody who has not chosen a password yet."""
        todo = [x for x in ("UPDATE_PASSWORD", "CONFIGURE_TOTP") if x == "UPDATE_PASSWORD" or x in a.todo]
        if self.cfg.mail:
            try:
                self.provider.send_link(a, todo)
            except ProviderError:
                raise ProviderError("The account is there, but the e-mail with the link could not be sent.") from None
            return "link", None
        if not is_platform_admin(p):
            raise ProviderError("This server has no e-mail service. The platform administrator gives this person their sign-in.")
        return "password", self.provider.one_time_password(a)

    def _failed(self, p: Principal, tid: str, actor_id: str, step: str, e: ProviderError) -> dict[str, Any]:
        with self.db.scoped(tid) as conn:
            self._log(conn, p, tid, actor_id, "sign_in_account_failed", {"step": step, "why": str(e)})
        return _result(False, str(e))

    def before_inviting(self, p: Principal, tenant_id: str, *, email: str | None, roles: list[str], address_checked: bool) -> None:
        """Everything that can be known before the invitation is written. A service that does not answer stops it here: nothing was done."""
        self.may_give(p, address_checked=address_checked)
        self.check_roles(roles)
        if not email:
            raise ClientError(422, "EMAIL_REQUIRED", "the sign-in service needs the e-mail address of the person")
        try:
            a = self.provider.find(email)
        except ProviderError as e:
            raise ClientError(503, "SIGN_IN_SERVICE_DOWN", f"{e} Nothing was done. Try again in a few minutes.") from None
        with self.db.engine.begin() as conn:
            why = self._fits(p, a, self._needs(conn, tenant_id, email, a.id if a else None), frozenset(roles))
        if why:
            raise ClientError(409, "ADDRESS_NOT_POSSIBLE", why)

    def check_change(self, p: Principal, tenant_id: str, actor_id: str, roles: list[str]) -> None:
        """Before more is given to somebody who is there already: new roles, or a sign-in that is opened again."""
        self.may_give(p)
        self.check_roles(roles)
        sub, email = self.who(tenant_id, actor_id)
        try:
            a = self._lookup(sub, email)
        except ProviderError as e:
            raise ClientError(503, "SIGN_IN_SERVICE_DOWN", f"{e} Nothing was done. Try again in a few minutes.") from None
        with self.db.engine.begin() as conn:
            needs = self._needs(conn, tenant_id, a.email if a else email, sub)
            others = needs.roles if needs.elsewhere else frozenset()  # what is replaced here does not count, when it is all there is
        if why := self._fits(p, a, Needs(others, needs.here, needs.elsewhere, needs.platform), frozenset(roles)):
            raise ClientError(409, "ADDRESS_NOT_POSSIBLE", why)

    def follow(self, p: Principal, tenant_id: str, actor_id: str, *, first: bool = False, address_checked: bool = False) -> dict[str, Any]:
        """After the application has changed: the account gets what the person still needs, and nothing else. ``first``: also the way to a
        first password (an invitation, or "try again")."""
        sub, email = self.who(tenant_id, actor_id)
        step = "read"
        try:
            a = self._lookup(sub, email)
            with self.db.engine.begin() as conn:
                key = a.email if a else email or sub or actor_id
                self._one_at_a_time(conn, key)
                needs = self._needs(conn, tenant_id, key, a.id if a else sub)
                if needs.platform or (a is not None and a.groups & self.cfg.admin_groups):
                    return _result(True, "This is the account of a platform administrator: it stays as it is at the sign-in service.")
                made = False
                if a is None:
                    if not needs.roles or not first or not email or sub:
                        return _result(not needs.roles, "There is no account at the sign-in service." if not needs.roles or not sub
                                       else "The account of this person is gone at the sign-in service. Remove the person and invite them again.")
                    self.may_give(p, address_checked=address_checked)
                    step = "create"
                    a, made = self.provider.create(email, verified=not self.cfg.mail), True
                elif (g := self.provider.account(a.id)) is not None:
                    a = g  # read again: somebody else may have been first
                step = "groups"
                did = self._align(p, a, needs)
                how, password = "none", None
                if needs.roles and first and a.waiting:
                    step = "first sign-in"
                    self.may_give(p, address_checked=address_checked)
                    how, password = self._first_sign_in(a, p)
                if made or how != "none" or did["groups_given"] or did["groups_taken"] or did["switched"]:
                    self._log(conn, p, tenant_id, actor_id, "sign_in_account_changed", {**did, "made": made, "first_sign_in": how})
        except ProviderError as e:
            return self._failed(p, tenant_id, actor_id, step, e)
        return _result(True, self._words(p, needs, how, first), password)

    def _words(self, p: Principal, needs: Needs, how: str, first: bool) -> str:
        if not is_platform_admin(p) and (not first or self.cfg.mail):  # says nothing about the address or about other clients
            return ("The person gets an e-mail with a link to choose a password, valid for 24 hours. Somebody who has an account already uses it as"
                    " before." if first and needs.roles else "The sign-in service follows the change.")
        if not needs.roles:
            return "The person can no longer sign in."
        if how == "link":
            return "The person got an e-mail with a link to choose a password. It is valid for 24 hours."
        if how == "password":
            return "Give this password to the person yourself. It works once; then they choose their own."
        if first:
            return "The person has an account already and signs in as before."
        return "The sign-in service has the same roles now. They count from the next sign-in."

    # ---- looking, and a new sign-in ---------------------------------------------------------------------------
    def state(self, p: Principal, tenant_id: str, actor_id: str, member_status: str) -> dict[str, Any]:
        """What the page shows for one person. For an open invitation an administrator of a client learns nothing about the address."""
        base = {"mail": self.cfg.mail, "account": "unknown", "second_step": None, "fits": False, "may_renew": False, "may_repair": False}
        if member_status == "invited" and not is_platform_admin(p):
            return {**base, "account": "invited", "fits": True, "may_repair": self.cfg.mail, "text": "Invited. The person has not opened the invitation yet."}
        sub, email = self.who(tenant_id, actor_id)
        try:
            a = self._lookup(sub, email)
        except ProviderError as e:
            return {**base, "text": f"{e} Try again in a few minutes."}
        with self.db.engine.begin() as conn:
            needs = self._needs(conn, tenant_id, a.email if a else email, a.id if a else sub)
        if a is None:
            return {**base, "account": "none", "fits": not needs.roles, "may_repair": bool(needs.roles and email and not sub),
                    "text": "This person has no account at the sign-in service."}
        if needs.platform or a.groups & self.cfg.admin_groups:
            return {**base, "account": "administrator", "fits": True, "text": "A platform administrator. The account is not changed from here."}
        want = {self.cfg.groups[r] for r in needs.roles if r in self.cfg.groups}
        fits = a.groups & set(self.cfg.groups.values()) == want and a.enabled == bool(want)
        may = is_platform_admin(p) or (self.cfg.mail and not needs.elsewhere)
        locked = self._locked(a)
        words = ("Switched off on the server." if locked else "Cannot sign in." if not a.enabled else
                 "Has not chosen a password yet." if a.waiting else "Can sign in.")
        return {**base, "account": "off" if not a.enabled else "waiting" if a.waiting else "ready", "second_step": "otp" in a.factors,
                "fits": fits, "may_renew": may and a.enabled and bool(needs.roles), "may_repair": (not fits or a.waiting) and (not locked or is_platform_admin(p)),
                "text": words + ("" if fits else " The roles there are not the ones above: repeat it.")}

    def renew(self, p: Principal, tenant_id: str, actor_id: str, *, spoke_with_person: bool) -> dict[str, Any]:
        """A lost phone or a lost password: both are renewed together, and every session ends. Whoever has only one of them gets nothing."""
        if not spoke_with_person:
            raise ClientError(422, "PERSON_NOT_CHECKED", "first speak with the person, by phone or face to face, and say so")
        self.may_give(p)
        sub, email = self.who(tenant_id, actor_id)
        step = "read"
        try:
            a = self._lookup(sub, email)
            with self.db.engine.begin() as conn:
                needs = self._needs(conn, tenant_id, a.email if a else email, a.id if a else sub)
                if a is None or not needs.here or not a.enabled:
                    raise ClientError(409, "NO_SIGN_IN", "this person has no sign-in that could be renewed")
                if needs.platform or a.groups & self.cfg.admin_groups:
                    raise ClientError(403, "PLATFORM_ADMIN_NOT_IN_TEAM", "the sign-in of a platform administrator is renewed on the server")
                if needs.elsewhere and not is_platform_admin(p):
                    raise ClientError(403, "SIGN_IN_BY_PLATFORM", "only the platform administrator can renew this sign-in")
                ended = self._end_sessions(conn, a.id, p.actor_id)  # here first, and it stays so whatever the service answers
                self._log(conn, p, tenant_id, actor_id, "sign_in_renewal_started", {"ended_sessions": ended})
            with self.db.engine.begin() as conn:
                self._one_at_a_time(conn, a.email)
                step = "renew"
                second = "otp" in a.factors or bool(needs.roles & self.cfg.privileged)
                self.provider.save(a, requiredActions=["UPDATE_PASSWORD", *(["CONFIGURE_TOTP"] if second else [])])
                self.provider.forget(a, "password")
                self.provider.forget(a, "otp")
                self.provider.sign_out(a)
                step = "first sign-in"
                how, password = self._first_sign_in(a, p)
                self._log(conn, p, tenant_id, actor_id, "sign_in_renewed", {"first_sign_in": how})
        except ProviderError as e:
            return self._failed(p, tenant_id, actor_id, step, e)
        return _result(True, "The old password and the old authenticator no longer work. " + (
            "The person got an e-mail with a link, valid for 24 hours." if how == "link" else
            "Give this password to the person yourself. It works once; then they choose their own."), password)

    def _end_sessions(self, conn: Connection, subject: str, by: str) -> int:
        """In the platform's organization and in every client's."""
        from brain_nexus.core.identity_store import revoke_sessions_where

        op, n = operator_tenant(), 0
        claim(conn, op, platform=True)
        for t in [op, *conn.execute(text("SELECT * FROM platform_client_ids(:op)"), {"op": op}).scalars()]:
            claim(conn, t)
            for uid in conn.execute(text("SELECT DISTINCT m.user_id FROM tenant_memberships m JOIN users u ON u.user_id = m.user_id WHERE"
                                         " m.tenant_id = :t AND u.issuer = :i AND u.subject = :s"),
                                    {"t": t, "i": self.cfg.issuer, "s": subject}).scalars().all():
                n += revoke_sessions_where(conn, self.settings, t, user_id=str(uid), by=by, cause="sign-in renewed")
        return n


__all__ = ["AccountsConfig", "Provider", "ProviderError", "SignInAccounts", "URL_ENV", "SECRET_ENV", "MAIL_ENV"]
